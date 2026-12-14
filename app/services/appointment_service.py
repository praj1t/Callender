import os
import logging
import threading
from datetime import datetime, timedelta
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CALENDAR_ID = "primary"
TOKEN_ERROR = "Google token expired, delete token.json and log in again"

logger = logging.getLogger(__name__)

cached = threading.local()
booking_lock = threading.Lock()

def get_calendar_service():

    if getattr(cached, "service", None) and cached.credentials.valid:
        return cached.service

    if not os.path.exists("token.json"):
        logger.error("calendar_auth error=%s", TOKEN_ERROR)
        raise RuntimeError(TOKEN_ERROR)

    credentials = Credentials.from_authorized_user_file("token.json",SCOPES)

    if not credentials.valid:
        if credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
            except RefreshError:
                logger.error("calendar_auth error=%s", TOKEN_ERROR)
                raise
        else:
            logger.error("calendar_auth error=%s", TOKEN_ERROR)
            raise RuntimeError(TOKEN_ERROR)
        with open("token.json", "w") as token_file:
            token_file.write(credentials.to_json())
    cached.credentials = credentials
    cached.service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
    return cached.service

def browser_login():
    flow = InstalledAppFlow.from_client_secrets_file("credentials.json",SCOPES)
    credentials = flow.run_local_server(port=0)
    with open("token.json", "w") as token_file:
        token_file.write(credentials.to_json())

def check_availability(start_time, duration_minutes=30, ignore_event_id=None):

    service = get_calendar_service()
    start = datetime.fromisoformat(start_time)

    if start < datetime.now(start.tzinfo):
        return False

    end = start + timedelta(minutes=duration_minutes)

    if ignore_event_id:
        result = service.events().list(calendarId=CALENDAR_ID,timeMin=start.isoformat(),timeMax=end.isoformat(),singleEvents=True).execute()
        for event in result.get("items", []):
            if event["id"] == ignore_event_id:
                continue
            if event.get("status") == "cancelled":
                continue
            if event.get("transparency") == "transparent":
                continue
            return False
        return True

    body = {
        "timeMin": start.isoformat(),
        "timeMax": end.isoformat(),
        "items": [
            {"id": CALENDAR_ID}
        ]
    }

    result = service.freebusy().query(body=body).execute()
    busy_times = result["calendars"][CALENDAR_ID]["busy"]
    return len(busy_times) == 0

def create_appointment(
    caller_name,
    start_time,
    duration_minutes=30
):
    service = get_calendar_service()

    start = datetime.fromisoformat(start_time)
    end = start + timedelta(minutes=duration_minutes)

    event = {
        "summary": f"Appointment - {caller_name}",
        "description": "Booked through Vapi voice appointment agent",
        "start": {
            "dateTime": start.isoformat()
        },
        "end": {
            "dateTime": end.isoformat()
        }
    }

    with booking_lock:
        if not check_availability(start_time, duration_minutes):
            return None

        created_event = service.events().insert(
            calendarId=CALENDAR_ID,
            body=event
        ).execute()

    return {
        "appointment_id": created_event["id"],
        "start_time": created_event["start"]["dateTime"]
    }

def find_appointment(appointment_id):

    service = get_calendar_service()
    try:
        event = service.events().get(calendarId=CALENDAR_ID,eventId=appointment_id).execute()
        if event.get("status") == "cancelled":
            return None
        return event
    except HttpError as error:
        if error.resp.status == 404:
            return None
        raise

def reschedule_appointment(appointment_id,new_start_time,duration_minutes=30):

    event = find_appointment(appointment_id)
    if event is None:
        return {"status": "not_found"}

    service = get_calendar_service()
    new_start = datetime.fromisoformat(new_start_time)
    new_end = new_start + timedelta(minutes=duration_minutes)
    old_start = event["start"]["dateTime"]
    event["start"]["dateTime"] = new_start.isoformat()
    event["end"]["dateTime"] = new_end.isoformat()

    with booking_lock:
        if not check_availability(new_start_time, duration_minutes, ignore_event_id=appointment_id):
            return {"status": "unavailable"}
        updated_event = service.events().update(calendarId=CALENDAR_ID,eventId=appointment_id,body=event).execute()

    return {
        "status": "success",
        "appointment_id": updated_event["id"],
        "old_start_time": old_start,
        "new_start_time": updated_event["start"]["dateTime"]
    }

def cancel_appointment(appointment_id):
    service = get_calendar_service()
    try:
        service.events().delete(calendarId=CALENDAR_ID,eventId=appointment_id).execute()
        return True
    except HttpError as error:
        if error.resp.status in (404, 410):
            return False
        raise