"""Integration test for FastAPI server case endpoints and console serving."""

import pytest
from fastapi.testclient import TestClient
from src.api.server import app


@pytest.fixture
def client():
    return TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))


def test_console_html_serving(client):
    """Verify /console serves the updated Case Operations Console."""
    resp = client.get("/console")
    assert resp.status_code == 200
    assert "CASE OPERATIONS CONSOLE" in resp.text
    assert "btn-approve-action" in resp.text
    assert "btn-reject-action" in resp.text
    assert "approval-card" in resp.text
    assert "customer-select" in resp.text


def test_case_lifecycle_api_flow(client):
    """Full API verification: create case -> pause at BINDING gate -> approve -> resolved."""
    # 1. Create billing case
    resp = client.post(
        "/cases",
        json={
            "customer_id": "C4521",
            "utterance": "I was charged $149.99 for order A81 but payment is pending. Please refund.",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    case_id = data["case_id"]
    assert data["status"] == "action_required"
    assert data["pending_approval"] is not None
    assert data["pending_approval"]["tool_name"] == "request_refund"
    assert len(data["timeline"]) >= 3

    # 2. Get case timeline
    tl_resp = client.get(f"/cases/{case_id}/timeline")
    assert tl_resp.status_code == 200
    tl_data = tl_resp.json()
    assert tl_data["case_id"] == case_id
    assert tl_data["count"] >= 3

    # 3. Approve action
    appr_resp = client.post(
        f"/cases/{case_id}/approve",
        json={"approved_by": "operator_console"},
    )
    assert appr_resp.status_code == 200
    appr_data = appr_resp.json()
    assert appr_data["status"] == "resolved"
    assert appr_data["result"]["success"] is True
    assert appr_data["result"]["refund_id"].startswith("REF-")

    # 4. Verify case record reflects resolved state
    case_get = client.get(f"/cases/{case_id}")
    assert case_get.status_code == 200
    assert case_get.json()["case"]["status"] == "resolved"
