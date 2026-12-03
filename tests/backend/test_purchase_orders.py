"""
Tests for purchase order endpoints: creating a PO for a backlog (shortage)
item from the dashboard, and looking it up again by backlog item.
"""
from datetime import date, timedelta

import pytest

import main


@pytest.fixture(autouse=True)
def clear_purchase_orders():
    """Purchase orders live in memory; reset them so each test is independent."""
    main.purchase_orders.clear()
    yield
    main.purchase_orders.clear()


@pytest.fixture
def po_payload():
    """A valid PO for backlog item 1 (FLT-405, 350 units short)."""
    return {
        "backlog_item_id": "1",
        "supplier_name": "Acme Filtration",
        "quantity": 350,
        "unit_cost": 8.25,
        "expected_delivery_date": (date.today() + timedelta(days=9)).isoformat(),
        "notes": "Rush order",
    }


class TestCreatePurchaseOrder:
    """Test suite for POST /api/purchase-orders."""

    def test_create_purchase_order(self, client, po_payload):
        """Test a valid PO is created with server-set id, status, and date."""
        response = client.post("/api/purchase-orders", json=po_payload)
        assert response.status_code == 201

        po = response.json()
        assert po["id"] == "po-1"
        assert po["backlog_item_id"] == "1"
        assert po["supplier_name"] == "Acme Filtration"
        assert po["quantity"] == 350
        assert abs(po["unit_cost"] - 8.25) < 0.01
        assert po["expected_delivery_date"] == po_payload["expected_delivery_date"]
        assert po["status"] == "Pending"
        assert po["created_date"] == date.today().isoformat()
        assert po["notes"] == "Rush order"

    def test_purchase_order_ids_increment(self, client, po_payload):
        """Test each new PO gets the next id."""
        first = client.post("/api/purchase-orders", json=po_payload).json()
        second = client.post("/api/purchase-orders", json={**po_payload, "backlog_item_id": "2"}).json()
        assert first["id"] == "po-1"
        assert second["id"] == "po-2"

    def test_supplier_name_and_notes_trimmed(self, client, po_payload):
        """Test whitespace is trimmed and blank notes become null."""
        payload = {**po_payload, "supplier_name": "  Acme  ", "notes": "   "}
        po = client.post("/api/purchase-orders", json=payload).json()
        assert po["supplier_name"] == "Acme"
        assert po["notes"] is None

    def test_notes_optional(self, client, po_payload):
        """Test a PO can be created without notes."""
        payload = {k: v for k, v in po_payload.items() if k != "notes"}
        response = client.post("/api/purchase-orders", json=payload)
        assert response.status_code == 201
        assert response.json()["notes"] is None

    def test_delivery_today_allowed(self, client, po_payload):
        """Test today is an acceptable delivery date."""
        payload = {**po_payload, "expected_delivery_date": date.today().isoformat()}
        assert client.post("/api/purchase-orders", json=payload).status_code == 201

    def test_unknown_backlog_item(self, client, po_payload):
        """Test a PO for a backlog item that doesn't exist returns 404."""
        response = client.post("/api/purchase-orders", json={**po_payload, "backlog_item_id": "999"})
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
        assert main.purchase_orders == []

    def test_duplicate_purchase_order_rejected(self, client, po_payload):
        """Test a second PO for the same backlog item returns 409 and stores nothing."""
        client.post("/api/purchase-orders", json=po_payload)
        response = client.post("/api/purchase-orders", json=po_payload)
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]
        assert len(main.purchase_orders) == 1

    @pytest.mark.parametrize("field,value", [
        ("quantity", 0),
        ("quantity", -5),
        ("unit_cost", 0),
        ("unit_cost", -1.5),
        ("supplier_name", ""),
        ("supplier_name", "   "),
        ("expected_delivery_date", "not-a-date"),
        ("expected_delivery_date", "2026/12/20"),
        ("expected_delivery_date", (date.today() - timedelta(days=1)).isoformat()),
    ])
    def test_invalid_payload_rejected(self, client, po_payload, field, value):
        """Test invalid field values return 422 and store nothing."""
        response = client.post("/api/purchase-orders", json={**po_payload, field: value})
        assert response.status_code == 422
        assert main.purchase_orders == []

    def test_infinite_unit_cost_rejected(self, client, po_payload):
        """Test 1e400 in JSON (parsed as Infinity) is rejected and nothing is stored."""
        body = (
            '{"backlog_item_id": "1", "supplier_name": "Acme", "quantity": 1, '
            f'"unit_cost": 1e400, "expected_delivery_date": "{po_payload['expected_delivery_date']}"}}'
        )
        response = client.post("/api/purchase-orders", content=body,
                               headers={"Content-Type": "application/json"})
        assert response.status_code == 422
        assert main.purchase_orders == []

    @pytest.mark.parametrize("field", ["backlog_item_id", "supplier_name", "quantity",
                                       "unit_cost", "expected_delivery_date"])
    def test_missing_required_field(self, client, po_payload, field):
        """Test each required field is enforced."""
        payload = {k: v for k, v in po_payload.items() if k != field}
        assert client.post("/api/purchase-orders", json=payload).status_code == 422


class TestGetPurchaseOrder:
    """Test suite for GET /api/purchase-orders/{backlog_item_id}."""

    def test_get_purchase_order_by_backlog_item(self, client, po_payload):
        """Test a created PO can be fetched by its backlog item id."""
        created = client.post("/api/purchase-orders", json=po_payload).json()

        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_nonexistent_purchase_order(self, client):
        """Test a backlog item without a PO returns 404."""
        response = client.get("/api/purchase-orders/1")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()


class TestBacklogPurchaseOrderLink:
    """Test the backlog list reflects which items have a PO."""

    def test_backlog_without_purchase_orders(self, client):
        """Test no backlog item has a PO by default."""
        for item in client.get("/api/backlog").json():
            assert item["has_purchase_order"] is False
            assert item["purchase_order_id"] is None

    def test_backlog_shows_purchase_order_id(self, client, po_payload):
        """Test only the item with a PO carries its id after creation."""
        po = client.post("/api/purchase-orders", json=po_payload).json()

        for item in client.get("/api/backlog").json():
            if item["id"] == "1":
                assert item["has_purchase_order"] is True
                assert item["purchase_order_id"] == po["id"]
            else:
                assert item["has_purchase_order"] is False
                assert item["purchase_order_id"] is None
