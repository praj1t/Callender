# Callender

### [ AI Voice Appointment Agent ] 
A real-time voice scheduling agent that can **check availability, book, reschedule and cancel appointments directly in Google Calendar**.

I first built a simple version of this with n8n. I later rebuilt the orchestration in Python using FastAPI and LangGraph so I could control the workflow myself, keep the scheduling logic separate from the voice layer and actually measure what was happening inside the backend.

```text
Voice → Vapi → FastAPI → LangGraph → Google Calendar
```

**Tech Stack:** Python · FastAPI · LangGraph · Vapi · Google Calendar API · Pytest

---

## What the Agent Does

The agent is meant to feel like talking to a receptionist instead of using a form or menu.

You can say things like:

> “Can you check if Friday at 3 PM is available?”

> “Book that for me. My name is Jane.”

> “Actually, move it to 4 PM.”

> “Cancel that appointment.”

The assistant keeps the appointment context during the conversation, calls the right backend tool and only confirms an action after the backend says it actually succeeded.

### Main features

- checks real Google Calendar availability
- books 30-minute appointments
- reschedules existing appointments
- cancels appointments
- keeps appointment context during the same Vapi call
- rejects invalid or past scheduling requests
- keeps internal appointment IDs hidden from the caller
- records node-level and total backend latency
- includes 18 automated pytest tests

**4 scheduling workflows · 18 automated tests · real Google Calendar integration · latency tracking**

---

## Voice Stack

One thing I cared about with this project was making the voice interaction feel natural.

I did not want the agent to sound like a text chatbot with speech added on top. Vapi handles the real-time voice loop so the user can speak normally, get short responses and continue the same conversation while tools are being called in the background.

```text
Caller speech
    ↓
Speech-to-text
    ↓
LLM + tool selection
    ↓
Backend action
    ↓
Text-to-speech
```

My current Vapi setup is:

| Layer | Provider / Model | Dashboard Latency | Dashboard Cost | Quality Metric |
|---|---|---:|---:|---:|
| Speech-to-Text | Soniox STT RT v5 | ~410 ms | $0.004/min | 1.8% WER |
| LLM | Gemini 3.1 Flash Lite | ~800 ms | $0.01/min | Intelligence 26 |
| Text-to-Speech | Vapi Elliot v2 | ~430 ms | $0.02/min | Humanness 92 |
| **Configured voice stack** | **Vapi runtime** | **~1,640 ms** | **~$0.08/min** | — |

The full Vapi estimate is higher than the individual STT, LLM and TTS costs combined because the platform-level runtime can add its own cost.

### Rough call cost

Using the current Vapi estimate of **~$0.08/min**:

| Call Length | Estimated Cost |
|---:|---:|
| 1 minute | ~$0.08 |
| 3 minutes | ~$0.24 |
| 5 minutes | ~$0.40 |
| 10 minutes | ~$0.80 |

These are just estimates for my current configuration and can change if the Vapi model setup or pricing changes.

### Vapi Runtime Profile

![Vapi runtime profile](docs/images/vapi-runtime-profile.png)

*Current Vapi setup showing the selected STT, LLM, voice, latency and cost.*

---

## Architecture

![System architecture](docs/images/system-architecture.png)

Each part has a pretty specific job:

| Layer | What it does |
|---|---|
| **Vapi** | handles the live conversation, transcription, model response, tool selection and voice output |
| **FastAPI** | receives Vapi tool calls and passes clean data into LangGraph |
| **LangGraph** | validates each tool call, holds the state for that one request and decides which node runs next |
| **Appointment Service** | contains the Google Calendar operations |
| **Google Calendar** | stores the actual appointments and availability |

The important part is that Vapi handles the conversation while LangGraph handles the scheduling workflow.

I do not send the full transcript into LangGraph. Vapi already gives the backend structured tool arguments, so the graph can focus on deterministic scheduling logic.

---

## LangGraph Workflow

The backend supports four actions:

```text
check_availability
book_appointment
reschedule_appointment
cancel_appointment
```

The graph routes them like this:

![LangGraph workflow](docs/images/langgraph-workflow.png)

In text:

```text
check_availability      validate → check_availability → finalize
book_appointment        validate → book → finalize
reschedule_appointment  validate → reschedule → finalize
cancel_appointment      validate → cancel → finalize
invalid request         validate → handle_error → finalize
```

Each action goes straight to one node after validation. The book, reschedule and cancel nodes don't need a separate availability or lookup step first, because the appointment service already does those checks inside the same call. That way no action asks Google Calendar the same thing twice.

### Shared state

The graph uses a small `AppointmentState` object:

```python
class AppointmentState(TypedDict, total=False):
    action: str
    caller_name: str
    appointment_id: str
    requested_start: str

    status: str
    result_message: str
    error: str | None

    node_timings_ms: dict[str, float]
```

For example, a booking can enter the graph as:

```json
{
  "action": "book_appointment",
  "caller_name": "Jane",
  "requested_start": "2026-09-18T15:00:00-04:00"
}
```

and finish with:

```json
{
  "action": "book_appointment",
  "caller_name": "Jane",
  "requested_start": "2026-09-18T15:00:00-04:00",
  "status": "success",
  "appointment_id": "google-event-id",
  "result_message": "Appointment booked successfully..."
}
```

### Call memory

LangGraph does not remember anything between tool calls. Every tool call starts the graph with fresh state, so `node_timings_ms` only has the nodes from that one request.

The appointment ID is remembered by the Vapi conversation itself. After booking, the Google Calendar event ID is returned in the tool result, the LLM sees it there, and it passes the same ID back in later `reschedule_appointment` or `cancel_appointment` calls. The caller never has to say it out loud.

Vapi's `call.id` is still passed as the LangGraph `thread_id`, but only so every log line from the same call has the same `call_id`.

---

## Example Request Flow

If the user says:

> “Book September 18th at 3 PM. My name is Jane.”

the full path is:

```text
1. Caller speaks
2. Soniox transcribes the speech
3. Gemini decides that book_appointment should be called
4. Vapi sends the tool call to FastAPI
5. FastAPI converts the tool arguments into AppointmentState
6. LangGraph validates the request
7. The graph routes to the booking node
8. The booking node checks Google Calendar availability and creates the event
9. LangGraph returns the final result
10. FastAPI sends the tool result back to Vapi
11. Elliot v2 speaks the confirmation
```

The Vapi prompt also tells the assistant not to claim that something was booked, moved or cancelled until the backend reports success.

---

## Google Calendar Integration

The appointment service talks directly to Google Calendar.

| Scheduling Action | Google Calendar Operation |
|---|---|
| Check availability | FreeBusy API |
| Check availability when rescheduling | `events.list` (so the appointment being moved doesn't block itself) |
| Create appointment | `events.insert` |
| Find appointment | `events.get` |
| Reschedule appointment | `events.update` |
| Cancel appointment | `events.delete` |

The Google Calendar event ID is also used as the internal appointment ID, so I did not need a second database just to track appointments.

Before creating or moving a booking, the service checks availability right before writing to the calendar. The check and the write happen inside a `threading.Lock`, so two callers booking the same slot at the same moment can't both get it. That lock only works inside one server process. It doesn't protect against several workers or servers, or against someone editing the calendar by hand at the same moment.

Deleted events are treated as not found. `events.get` returns a deleted event with `status: "cancelled"`, and deleting an already deleted event returns `410`, so both of those count as "appointment not found".

Reschedule availability uses `events.list` instead of FreeBusy and skips the appointment being moved, cancelled events and events marked as "free". Without that, moving a 3:00 appointment to 3:15 would fail because it overlaps with itself.

---

## Latency Tracking

I added timing around every LangGraph node and around the full FastAPI request.

A booking log looks like:

```text
call_id=... action=book_appointment node=validate status=validated latency_ms=0.01
call_id=... action=book_appointment node=book status=success latency_ms=335.72
call_id=... action=book_appointment node=finalize status=success latency_ms=0.00
call_id=... action=book_appointment status=success total_backend_ms=337.98
```

*(Numbers from run 1 of `experiments/after_latency.txt`. The total there was measured around `appointment_graph.invoke` in the script, not around the FastAPI request.)*

### Measured backend latency

These numbers came from real local runs against Google Calendar using `experiments/trying_latency.py`. Each action ran 5 times. The table uses the **warm average of runs 2-5**, because run 1 includes one-time setup (and in the baseline, my Google sign-in).

- Before: `experiments/baseline_latency.txt`
- After: `experiments/after_latency.txt`

| Action | Before (ms) | After (ms) | Saved (ms) | Change |
|---|---:|---:|---:|---:|
| check_availability | 352.81 | 126.23 | 226.58 | −64.2% |
| book_appointment | 1175.31 | 385.17 | 790.14 | −67.2% |
| reschedule_appointment | 1944.77 | 626.87 | 1317.90 | −67.7% |
| cancel_appointment | 841.25 | 277.46 | 563.79 | −67.0% |

Percentages are rounded down.

Node breakdown (warm averages, ms):

| Action | Before | After |
|---|---|---|
| check_availability | check_availability 349.54 | check_availability 124.57 |
| book_appointment | check_availability 361.75 + book 810.11 | book 383.39 |
| reschedule_appointment | find_existing 414.30 + check_availability 319.68 + reschedule 1205.43 | reschedule 625.37 |
| cancel_appointment | find_existing 361.26 + cancel 474.38 | cancel 276.07 |

Two changes happened between these runs:

1. The Google Calendar client is now built once and reused, instead of being rebuilt (and `token.json` re-read) on every call.
2. The graph no longer runs a separate availability or lookup node before book, reschedule and cancel, so duplicate Google Calendar calls are gone.

`check_availability` makes the same single FreeBusy call before and after, so its drop comes from reusing the client. For the other actions both changes are mixed together and these runs can't separate them.

These are only 4 warm runs each, on my own machine and network, so treat them as rough numbers.

The LangGraph routing itself (validate and finalize) stays at about 0.01 ms or less, so almost all the time is spent waiting on Google Calendar.

This is separate from Vapi's ~1,640 ms voice stack estimate, which is for the STT, model and TTS side of the conversation.

---

## Validation

Before anything touches Google Calendar, the backend checks the request.

It handles:

- missing booking name
- missing appointment time
- missing appointment ID
- malformed datetime values
- datetimes without a timezone
- appointment times in the past
- unknown tool names
- occupied time slots
- missing calendar events
- events that were already deleted
- repeated cancellation attempts
- two bookings for the same slot at the same time (within one server process)
- webhook requests without the right Vapi secret

The Vapi assistant also gets the current date and time in its system prompt so dates like “Friday” or “September 18” are resolved against the current year instead of the model guessing.

---

## Security

- `credentials.json`, `token.json` and `.env` stay local and are excluded from Git.
- The webhook checks the `x-vapi-secret` header against `VAPI_SECRET` from `.env` and returns `401` if it doesn't match. If `VAPI_SECRET` isn't set, the server logs a warning at startup and lets every request through, which is only meant for local testing.
- Appointment IDs are only passed between the backend and the LLM in tool results. The caller never hears them.
- The server never starts the Google browser login. Only the login command and the experiment scripts do that.
- If anything fails inside the graph (for example an expired Google token), the real error is logged and Vapi gets `{"status": "error", "message": "Calendar is unavailable right now."}` instead of a 500.

---

## Run It Yourself

### Requirements

- Python 3.10+
- Git
- a Google account
- a Google Cloud project
- a Vapi account
- ngrok

### 1. Clone the repository

```bash
git clone https://github.com/praj1t/Callender.git
cd Callender
```

### 2. Create a virtual environment

#### Windows PowerShell

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

#### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 4. Set up Google Calendar

1. Open Google Cloud Console.
2. Create or select a project.
3. Enable the **Google Calendar API**.
4. Open **Google Auth Platform**.
5. Create an OAuth client for a **Desktop app**.
6. Download the credentials file.
7. Rename it to:

```text
credentials.json
```

8. Put it in the project root.
9. If the OAuth app is still in testing mode, add your Google account under **Test users**.

Then log in once from the project root:

```bash
python -c "from app.services.appointment_service import browser_login; browser_login()"
```

That opens the browser and creates:

```text
token.json
```

The server itself never opens the browser login. If `token.json` is missing or can't be refreshed, it logs `Google token expired, delete token.json and log in again`, and Vapi gets `Calendar is unavailable right now.` for that tool call. Delete `token.json` and run the login command again.

Both files should stay local and are excluded from Git.

### 5. Set the Vapi secret

Copy `.env.example` to `.env` and pick a long random value:

```text
VAPI_SECRET=some-long-random-string
```

In Vapi, send the same value in the `x-vapi-secret` header on all four tools. If `VAPI_SECRET` is empty, the server still runs but doesn't check the header.

### 6. Start FastAPI

```bash
uvicorn app.main:app --reload --port 8000
```

Health check:

```text
http://127.0.0.1:8000/health
```

Expected response:

```json
{
  "status": "ok"
}
```

### 7. Start ngrok

In another terminal:

```bash
ngrok http 8000
```

Copy the HTTPS URL:

```text
https://example.ngrok-free.app
```

Your Vapi webhook becomes:

```text
https://example.ngrok-free.app/vapi/webhook
```

### 8. Create the Vapi tools

Create these four function tools.

#### `check_availability`

```text
requested_start: string
```

#### `book_appointment`

```text
caller_name: string
requested_start: string
```

#### `reschedule_appointment`

```text
appointment_id: string
requested_start: string
```

#### `cancel_appointment`

```text
appointment_id: string
```

Point all four tools to:

```text
https://YOUR-NGROK-URL/vapi/webhook
```

and add the `x-vapi-secret` header with your `VAPI_SECRET` value.

All appointment times should be sent as ISO 8601 values with a timezone offset.

Example:

```text
2026-09-18T15:00:00-04:00
```

### 9. Configure the Vapi assistant

The assistant should:

- help with availability, booking, rescheduling and cancellation
- collect the caller's name before booking
- assume 30-minute appointments
- send timezone-aware ISO 8601 times to tools
- use the current date when a year is not provided
- reuse the appointment ID returned by a previous tool result
- never ask the caller to read an appointment ID
- only confirm an action after the backend reports success
- keep spoken responses short and natural

My current setup uses:

```text
STT:   Soniox STT RT v5
LLM:   Gemini 3.1 Flash Lite
Voice: Elliot v2
```

### 10. Start talking

Open the assistant in Vapi and press **Talk**.

Try:

> “Is tomorrow at 3 PM available?”

Then:

> “Book it for me. My name is Jane.”

Then:

> “Actually, move that to 4 PM.”

Then:

> “Cancel it.”

The same conversation should go through all four workflow types while keeping the internal appointment ID hidden.

---

## Testing

The project currently has **18 passing pytest tests**.

The tests cover:

- valid booking validation
- missing booking information
- unknown actions
- available slots
- unavailable slots
- successful booking
- successful cancellation
- LangGraph booking routing
- Vapi webhook handling
- wrong and correct Vapi secret
- graph errors returned to Vapi instead of a 500
- latency data produced by graph execution
- node timings only containing the current request
- rescheduling by 15 minutes over the same appointment
- rescheduling into a different appointment
- rescheduling an appointment that was deleted
- cancelling the same appointment twice
- two bookings for the same slot at the same time

Google Calendar calls are replaced with predictable fake results during automated tests using pytest's `monkeypatch` and `unittest.mock`. That means the tests do not create or delete real calendar events.

Run the test suite with:

```bash
pytest -v
```

Example result:

```text
18 passed
```

### Test Result

<details>
<summary>View pytest result</summary>

![Pytest results](docs/images/pytest-results.png)

*Automated test suite passing.*

</details>

---

## Repository Structure

```text
.
├── app/
│   ├── main.py
│   │
│   ├── graph/
│   │   ├── state.py
│   │   ├── nodes.py
│   │   └── workflow.py
│   │
│   └── services/
│       └── appointment_service.py
│
├── tests/
│   ├── test_nodes.py
│   ├── test_graph.py
│   ├── test_service.py
│   └── test_webhook.py
│
├── experiments/
│   ├── trying_gcalendar.py
│   ├── trying_booking_flow.py
│   ├── trying_langgraph.py
│   ├── trying_latency.py
│   └── baseline_latency.txt
│
├── docs/
│   └── images/
│
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

The `experiments/` folder contains the small manual scripts I used while checking the Google Calendar and LangGraph pieces separately during development.

---

## Build Order

I built the project in layers so I could test one part at a time instead of debugging the full voice stack all at once.

```text
FastAPI connectivity
        ↓
Google Calendar operations
        ↓
LangGraph state + routing
        ↓
Vapi tool calling
        ↓
End-to-end voice workflow
        ↓
Latency tracking
        ↓
Automated tests
```

That made it easier to tell whether a problem was coming from Vapi, FastAPI, LangGraph or Google Calendar.

The final setup keeps those responsibilities separate: Vapi handles the live conversation, LangGraph controls the workflow and Google Calendar stays as the source of truth for appointments.
