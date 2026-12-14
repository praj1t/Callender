import json
from fastapi.testclient import TestClient
import app.main as main

client = TestClient(main.app)

def test_vapi_webhook(monkeypatch):
    monkeypatch.setattr(main,"VAPI_SECRET",None)
    def fake_graph_invoke(state, config):
        return {
            "status": "success",
            "result_message": "Appointment booked.",
            "appointment_id": "fake-event-123"
        }

    monkeypatch.setattr(main.appointment_graph,"invoke",fake_graph_invoke)

    payload = {
        "message": {
            "type": "tool-calls",
            "call": {
                "id": "fake-call-123"
            },
            "toolCallList": [
                {
                    "id": "tool-call-123",
                    "type": "function",
                    "function": {
                        "name": "book_appointment",
                        "arguments": {
                            "caller_name": "Test User",
                            "requested_start": "2026-09-20T14:00:00-04:00"
                        }
                    }
                }
            ]
        }
    }

    response = client.post("/vapi/webhook",json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["results"][0]["toolCallId"] == "tool-call-123"

def fake_tool_call_payload():
    return {
        "message": {
            "type": "tool-calls",
            "call": {"id": "fake-call-123"},
            "toolCallList": [
                {
                    "id": "tool-call-123",
                    "type": "function",
                    "function": {
                        "name": "check_availability",
                        "arguments": {"requested_start": "2026-09-20T14:00:00-04:00"}
                    }
                }
            ]
        }
    }

def test_webhook_wrong_secret(monkeypatch):
    monkeypatch.setattr(main,"VAPI_SECRET","real-secret")
    response = client.post("/vapi/webhook",json=fake_tool_call_payload(),headers={"x-vapi-secret": "wrong-secret"})
    assert response.status_code == 401

def test_webhook_correct_secret(monkeypatch):
    monkeypatch.setattr(main,"VAPI_SECRET","real-secret")
    monkeypatch.setattr(main.appointment_graph,"invoke",lambda state, config: {"status": "available","result_message": "That appointment time is available."})
    response = client.post("/vapi/webhook",json=fake_tool_call_payload(),headers={"x-vapi-secret": "real-secret"})
    assert response.status_code == 200

def test_webhook_graph_crash(monkeypatch):
    monkeypatch.setattr(main,"VAPI_SECRET",None)
    def broken_graph_invoke(state, config):
        raise RuntimeError("Google token expired, delete token.json and log in again")

    monkeypatch.setattr(main.appointment_graph,"invoke",broken_graph_invoke)
    response = client.post("/vapi/webhook",json=fake_tool_call_payload())
    assert response.status_code == 200
    result = json.loads(response.json()["results"][0]["result"])
    assert result == {"status": "error","message": "Calendar is unavailable right now."}
