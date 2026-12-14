from unittest.mock import MagicMock
import app.services.appointment_service as service


def fake_calendar_with(existing_events):
    calendar = MagicMock()
    events = calendar.events.return_value
    events.get.return_value.execute.return_value = {
        "id": "event-being-moved",
        "status": "confirmed",
        "start": {"dateTime": "2030-09-20T15:00:00-04:00"},
        "end": {"dateTime": "2030-09-20T15:30:00-04:00"}
    }
    events.list.return_value.execute.return_value = {"items": existing_events}
    events.update.return_value.execute.return_value = {
        "id": "event-being-moved",
        "start": {"dateTime": "2030-09-20T15:15:00-04:00"}
    }
    return calendar


def test_reschedule_by_15_minutes(monkeypatch):
    calendar = fake_calendar_with([
        {"id": "event-being-moved", "status": "confirmed"}
    ])
    monkeypatch.setattr(service,"get_calendar_service",lambda: calendar)

    result = service.reschedule_appointment("event-being-moved","2030-09-20T15:15:00-04:00")
    assert result["status"] == "success"
    assert result["new_start_time"] == "2030-09-20T15:15:00-04:00"


def test_reschedule_into_other_event(monkeypatch):
    calendar = fake_calendar_with([
        {"id": "event-being-moved", "status": "confirmed"},
        {"id": "someone-else", "status": "confirmed"}
    ])
    monkeypatch.setattr(service,"get_calendar_service",lambda: calendar)

    result = service.reschedule_appointment("event-being-moved","2030-09-20T15:15:00-04:00")
    assert result["status"] == "unavailable"
    calendar.events.return_value.update.assert_not_called()
