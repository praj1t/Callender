import os
from app.services.appointment_service import (
    create_appointment,
    cancel_appointment,
    browser_login,
)

if not os.path.exists("token.json"):
    browser_login()


start_time = "2026-09-17T15:00:00-04:00"

appointment = create_appointment(
    caller_name="Test User",
    start_time=start_time,
)

print("Created:", appointment)

if appointment:
    input("Check Google Calendar, then press Enter to delete it...")

    deleted = cancel_appointment(
        appointment["appointment_id"]
    )

    print("Deleted:", deleted)