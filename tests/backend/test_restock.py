"""
Tests for restocking API endpoints: budget-based recommendations and
submitted restocking orders.
"""
from datetime import date, timedelta

import pytest

import main


@pytest.fixture(autouse=True)
def clear_restock_orders():
    """Restock orders live in memory; reset them so each test is independent."""
    main.restock_orders.clear()
    yield
    main.restock_orders.clear()


@pytest.fixture
def full_cost(client):
    """Cost of covering every shortfall in the forecast."""
    return client.get("/api/restock/recommendations?budget=0").json()["full_cost"]


@pytest.fixture
def order_payload():
    """A small valid restocking order."""
    return {
        "budget": 10000,
        "items": [
            {"sku": "FLT-405", "quantity": 100},
            {"sku": "CTL-330", "quantity": 5},
        ],
    }


class TestRestockRecommendations:
    """Test suite for GET /api/restock/recommendations."""

    def test_get_recommendations_structure(self, client):
        """Test the response carries totals and fully described items."""
        response = client.get("/api/restock/recommendations?budget=5000")
        assert response.status_code == 200

        data = response.json()
        for field in ("budget", "items", "total_cost", "remaining_budget", "full_cost"):
            assert field in data
        assert len(data["items"]) > 0

        for item in data["items"]:
            for field in ("sku", "name", "category", "trend", "forecasted_demand",
                          "quantity_on_hand", "quantity_on_order", "shortfall", "unit_cost",
                          "recommended_quantity", "line_total", "lead_time_days", "partial"):
                assert field in item

    def test_only_items_with_shortfall_are_listed(self, client):
        """Test items already covered by stock are not recommended."""
        data = client.get("/api/restock/recommendations?budget=5000").json()
        for item in data["items"]:
            assert item["shortfall"] > 0
            assert item["quantity_on_order"] == 0  # no orders submitted in this test
            assert item["shortfall"] == item["forecasted_demand"] - item["quantity_on_hand"]

        skus = [item["sku"] for item in data["items"]]
        assert "PSU-501" not in skus  # 420 on hand vs 252 forecast

    def test_ranking_increasing_trend_first_then_shortfall(self, client):
        """Test ranking: increasing-trend items first, each group by shortfall descending."""
        items = client.get("/api/restock/recommendations?budget=0").json()["items"]

        groups = [item["trend"].lower() == "increasing" for item in items]
        assert groups == sorted(groups, reverse=True), "increasing items must come first"

        for is_increasing in (True, False):
            shortfalls = [i["shortfall"] for i in items
                          if (i["trend"].lower() == "increasing") == is_increasing]
            assert shortfalls == sorted(shortfalls, reverse=True)

    @pytest.mark.parametrize("budget", [0, 100, 2500, 9999.99, 15000, 30000])
    def test_total_never_exceeds_budget(self, client, budget):
        """Test the recommended total stays within the budget."""
        data = client.get(f"/api/restock/recommendations?budget={budget}").json()

        assert data["total_cost"] <= budget + 0.001
        assert abs(data["total_cost"] + data["remaining_budget"] - budget) < 0.01

        line_sum = sum(item["line_total"] for item in data["items"])
        assert abs(line_sum - data["total_cost"]) < 0.01

    def test_line_totals_match_quantity_times_cost(self, client):
        """Test each line total equals quantity times unit cost."""
        items = client.get("/api/restock/recommendations?budget=20000").json()["items"]
        for item in items:
            expected = item["recommended_quantity"] * item["unit_cost"]
            assert abs(item["line_total"] - expected) < 0.01

    def test_zero_budget_funds_nothing(self, client):
        """Test a zero budget returns the candidates with nothing funded."""
        data = client.get("/api/restock/recommendations?budget=0").json()
        assert len(data["items"]) > 0
        assert data["total_cost"] == 0
        for item in data["items"]:
            assert item["recommended_quantity"] == 0
            assert item["partial"] is False

    def test_full_budget_funds_every_shortfall(self, client, full_cost):
        """Test a budget equal to full_cost funds every line in full."""
        data = client.get(f"/api/restock/recommendations?budget={full_cost}").json()
        for item in data["items"]:
            assert item["recommended_quantity"] == item["shortfall"]
            assert item["partial"] is False
        assert abs(data["total_cost"] - full_cost) < 0.01

    def test_partial_line_is_flagged(self, client):
        """Test a line funded below its shortfall is flagged partial."""
        data = client.get("/api/restock/recommendations?budget=15000").json()
        partial = [i for i in data["items"] if i["partial"]]
        assert len(partial) >= 1
        for item in partial:
            assert 0 < item["recommended_quantity"] < item["shortfall"]

    def test_lead_time_follows_category(self, client):
        """Test each line's lead time is its category's standard lead time."""
        items = client.get("/api/restock/recommendations?budget=0").json()["items"]
        for item in items:
            expected = main.CATEGORY_LEAD_DAYS.get(item["category"], main.DEFAULT_LEAD_DAYS)
            assert item["lead_time_days"] == expected

    def test_negative_budget_rejected(self, client):
        """Test a negative budget is a validation error."""
        response = client.get("/api/restock/recommendations?budget=-1")
        assert response.status_code == 422


class TestRestockOrders:
    """Test suite for /api/restock-orders."""

    def test_get_restock_orders_empty(self, client):
        """Test the list starts empty."""
        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restock_order(self, client, order_payload):
        """Test a valid order is created with server-computed totals."""
        response = client.post("/api/restock-orders", json=order_payload)
        assert response.status_code == 201

        order = response.json()
        assert order["id"].startswith("restock-")
        assert order["order_number"].startswith("RST-")
        assert order["status"] == "Submitted"
        assert order["budget"] == order_payload["budget"]
        assert len(order["lines"]) == 2

        # FLT-405 at 8.25 x 100 + CTL-330 at 189.00 x 5
        assert abs(order["total_cost"] - (825.00 + 945.00)) < 0.01
        for line in order["lines"]:
            assert abs(line["line_total"] - line["quantity"] * line["unit_cost"]) < 0.01

    def test_client_price_is_ignored(self, client):
        """Test a unit_cost sent by the client cannot change the price."""
        payload = {"budget": 1000, "items": [{"sku": "FLT-405", "quantity": 10, "unit_cost": 0.01}]}
        order = client.post("/api/restock-orders", json=payload).json()
        assert order["lines"][0]["unit_cost"] == 8.25
        assert abs(order["total_cost"] - 82.50) < 0.01

    def test_lead_time_is_slowest_line(self, client, order_payload):
        """Test the order lead time is the maximum of its lines' lead times."""
        order = client.post("/api/restock-orders", json=order_payload).json()
        assert order["lead_time_days"] == max(line["lead_time_days"] for line in order["lines"])
        assert order["lead_time_days"] == main.CATEGORY_LEAD_DAYS["Controllers"]

    def test_expected_delivery_is_created_plus_lead_time(self, client, order_payload):
        """Test expected delivery is the created date plus the lead time."""
        order = client.post("/api/restock-orders", json=order_payload).json()
        created = date.fromisoformat(order["created_date"])
        expected = date.fromisoformat(order["expected_delivery"])
        assert expected - created == timedelta(days=order["lead_time_days"])

    def test_orders_listed_newest_first(self, client, order_payload):
        """Test new orders appear at the front of the list with increasing numbers."""
        first = client.post("/api/restock-orders", json=order_payload).json()
        second = client.post("/api/restock-orders", json=order_payload).json()

        data = client.get("/api/restock-orders").json()
        assert [o["id"] for o in data] == [second["id"], first["id"]]
        assert first["order_number"] != second["order_number"]

    def test_recommended_order_round_trip(self, client):
        """Test submitting exactly the recommended lines is accepted."""
        budget = 12000
        recs = client.get(f"/api/restock/recommendations?budget={budget}").json()
        items = [{"sku": i["sku"], "quantity": i["recommended_quantity"]}
                 for i in recs["items"] if i["recommended_quantity"] > 0]

        response = client.post("/api/restock-orders", json={"budget": budget, "items": items})
        assert response.status_code == 201
        assert abs(response.json()["total_cost"] - recs["total_cost"]) < 0.01

    def test_unknown_sku_rejected(self, client):
        """Test an unknown SKU is a 400 naming the SKU."""
        payload = {"budget": 1000, "items": [{"sku": "NOPE-999", "quantity": 1}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "NOPE-999" in response.json()["detail"]

    def test_over_budget_rejected(self, client):
        """Test an order costing more than its budget is a 400 and is not stored."""
        payload = {"budget": 100, "items": [{"sku": "MTR-304", "quantity": 1}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "exceeds budget" in response.json()["detail"]
        assert client.get("/api/restock-orders").json() == []

    @pytest.mark.parametrize("payload", [
        {"budget": 1000, "items": []},
        {"budget": 1000, "items": [{"sku": "FLT-405", "quantity": 1}, {"sku": "FLT-405", "quantity": 2}]},
        {"budget": 1000, "items": [{"sku": "FLT-405", "quantity": 0}]},
        {"budget": -5, "items": [{"sku": "FLT-405", "quantity": 1}]},
        {"budget": 0, "items": [{"sku": "FLT-405", "quantity": 1}]},
        {"items": [{"sku": "FLT-405", "quantity": 1}]},
    ], ids=["empty-items", "duplicate-sku", "zero-quantity", "negative-budget", "zero-budget", "missing-budget"])
    def test_invalid_payload_rejected(self, client, payload):
        """Test malformed orders are validation errors."""
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 422


class TestRestockOnOrder:
    """Submitted orders count toward the shortfall so they are not re-recommended."""

    def test_submitted_order_reduces_shortfall(self, client):
        """Test a partial order on one SKU lowers that SKU's shortfall by the ordered units."""
        before = {i["sku"]: i for i in client.get("/api/restock/recommendations?budget=0").json()["items"]}
        assert before["FLT-405"]["shortfall"] > 100

        client.post("/api/restock-orders", json={"budget": 10000, "items": [{"sku": "FLT-405", "quantity": 100}]})

        after = {i["sku"]: i for i in client.get("/api/restock/recommendations?budget=0").json()["items"]}
        assert after["FLT-405"]["quantity_on_order"] == 100
        assert after["FLT-405"]["shortfall"] == before["FLT-405"]["shortfall"] - 100

    def test_fully_ordered_sku_drops_out(self, client):
        """Test a SKU whose whole shortfall is on order is no longer recommended."""
        before = {i["sku"]: i for i in client.get("/api/restock/recommendations?budget=0").json()["items"]}
        shortfall = before["GSK-203"]["shortfall"]

        client.post("/api/restock-orders", json={"budget": 100000, "items": [{"sku": "GSK-203", "quantity": shortfall}]})

        skus = [i["sku"] for i in client.get("/api/restock/recommendations?budget=0").json()["items"]]
        assert "GSK-203" not in skus

    def test_repeat_order_not_recommended_again(self, client, full_cost):
        """Test placing the recommended order leaves nothing to recommend for those lines."""
        recs = client.get(f"/api/restock/recommendations?budget={full_cost}").json()
        items = [{"sku": i["sku"], "quantity": i["recommended_quantity"]}
                 for i in recs["items"] if i["recommended_quantity"] > 0]
        assert client.post("/api/restock-orders", json={"budget": full_cost, "items": items}).status_code == 201

        again = client.get(f"/api/restock/recommendations?budget={full_cost}").json()
        assert again["items"] == []
        assert again["full_cost"] == 0


class TestRestockNonFiniteInput:
    """Infinite or NaN money values are validation errors, not server errors."""

    @pytest.mark.parametrize("budget", ["inf", "-inf", "nan", "1e400"])
    def test_recommendations_reject_non_finite_budget(self, client, budget):
        """Test a non-finite budget query returns 422."""
        response = client.get(f"/api/restock/recommendations?budget={budget}")
        assert response.status_code == 422

    def test_order_rejects_infinite_budget(self, client):
        """Test 1e400 in JSON (parsed as Infinity) is rejected and nothing is stored."""
        body = '{"budget": 1e400, "items": [{"sku": "FLT-405", "quantity": 1}]}'
        response = client.post("/api/restock-orders", content=body,
                               headers={"Content-Type": "application/json"})
        assert response.status_code == 422
        assert main.restock_orders == []
