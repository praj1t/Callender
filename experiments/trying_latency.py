import os
import time
import uuid
from datetime import datetime, timedelta
from app.graph.workflow import appointment_graph
from app.services.appointment_service import cancel_appointment, browser_login

RUNS = 5

if not os.path.exists("token.json"):
    browser_login()

timings = {
    "check_availability": [],
    "book_appointment": [],
    "reschedule_appointment": [],
    "cancel_appointment": [],
}


def run_graph(request, run):
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    start = time.perf_counter()
    result = appointment_graph.invoke(request,config=config)
    total_ms = round((time.perf_counter() - start) * 1000,2)
    timings[request["action"]].append({
        "run": run,
        "total": total_ms,
        "nodes": result.get("node_timings_ms", {})
    })
    print(f"{request['action']} status={result.get('status')} total_ms={total_ms}")
    return result


def print_line(name, values):
    if not values:
        print(f"  {name:<20} no data")
        return
    average = sum(values) / len(values)
    print(f"  {name:<20} avg={average:>9.2f}  min={min(values):>9.2f}  max={max(values):>9.2f}")


def print_runs(runs):
    print_line("total", [r["total"] for r in runs])
    node_names = []
    for r in runs:
        for node in r["nodes"]:
            if node not in node_names:
                node_names.append(node)
    for node in node_names:
        print_line(node, [r["nodes"][node] for r in runs if node in r["nodes"]])


now = datetime.now().astimezone()

for run in range(1, RUNS + 1):
    day = (now + timedelta(days=1 + run)).replace(hour=6,minute=0,second=0,microsecond=0)
    slot = day.isoformat()
    new_slot = (day + timedelta(hours=1)).isoformat()
    print(f"\nRUN {run}  slot={slot}")

    run_graph({"action": "check_availability","requested_start": slot}, run)

    booked = run_graph({"action": "book_appointment","caller_name": "Latency Test","requested_start": slot}, run)
    appointment_id = booked.get("appointment_id")
    if not appointment_id:
        print("booking failed, skipping reschedule and cancel for this run")
        continue

    cancel_status = None
    try:
        run_graph({"action": "reschedule_appointment","appointment_id": appointment_id,"requested_start": new_slot}, run)
        cancelled = run_graph({"action": "cancel_appointment","appointment_id": appointment_id}, run)
        cancel_status = cancelled.get("status")
    finally:
        if cancel_status != "success":
            print("cleanup:", cancel_appointment(appointment_id))


print("\nRESULTS (ms)")
for action, runs in timings.items():
    cold = [r for r in runs if r["run"] == 1]
    warm = [r for r in runs if r["run"] != 1]
    print(f"\n{action}")
    print("  cold (run 1)")
    print_runs(cold)
    print(f"  warm (runs 2-{RUNS}, {len(warm)} runs)")
    print_runs(warm)
