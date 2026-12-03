"""
Tests for report endpoints: quarterly performance and monthly trends,
including the global filters the Reports page now sends.
"""
import pytest

import main


FILTER_CASES = [
    {},
    {"warehouse": "Tokyo"},
    {"category": "Sensors"},
    {"status": "Delivered"},
    {"month": "2025-03"},
    {"month": "Q2-2025"},
    {"warehouse": "London", "category": "Circuit Boards", "month": "Q4-2025"},
]


def query(filters):
    return "&".join(f"{k}={v}" for k, v in filters.items())


class TestQuarterlyReports:
    """Test suite for GET /api/reports/quarterly."""

    def test_get_quarterly_reports(self, client):
        """Test the unfiltered report covers the four 2025 quarters in order."""
        response = client.get("/api/reports/quarterly")
        assert response.status_code == 200

        data = response.json()
        assert [q["quarter"] for q in data] == ["Q1-2025", "Q2-2025", "Q3-2025", "Q4-2025"]
        for q in data:
            for field in ("quarter", "total_orders", "total_revenue", "delivered_orders",
                          "avg_order_value", "fulfillment_rate"):
                assert field in q

    def test_quarterly_values_consistent(self, client):
        """Test averages, rates, and rounding are derived correctly."""
        for q in client.get("/api/reports/quarterly").json():
            assert q["total_orders"] > 0
            assert abs(q["avg_order_value"] - q["total_revenue"] / q["total_orders"]) < 0.01
            assert abs(q["fulfillment_rate"] - q["delivered_orders"] / q["total_orders"] * 100) < 0.06
            assert round(q["total_revenue"], 2) == q["total_revenue"]

    @pytest.mark.parametrize("filters", FILTER_CASES)
    def test_quarterly_matches_filtered_orders(self, client, filters):
        """Test totals equal the orders the same filters return from /api/orders."""
        orders = client.get(f"/api/orders?{query(filters)}").json()
        report = client.get(f"/api/reports/quarterly?{query(filters)}").json()

        assert sum(q["total_orders"] for q in report) == len(orders)
        expected_revenue = sum(o["total_value"] for o in orders)
        assert abs(sum(q["total_revenue"] for q in report) - expected_revenue) < 0.05

    def test_quarterly_month_filter_narrows_to_one_quarter(self, client):
        """Test a single-month filter yields only that month's quarter."""
        data = client.get("/api/reports/quarterly?month=2025-05").json()
        assert [q["quarter"] for q in data] == ["Q2-2025"]

    def test_quarterly_unknown_warehouse_is_empty(self, client):
        """Test a filter matching nothing returns an empty list, not an error."""
        response = client.get("/api/reports/quarterly?warehouse=Nowhere")
        assert response.status_code == 200
        assert response.json() == []


class TestMonthlyTrends:
    """Test suite for GET /api/reports/monthly-trends."""

    def test_get_monthly_trends(self, client):
        """Test twelve 2025 months come back sorted, with rounded revenue."""
        data = client.get("/api/reports/monthly-trends").json()
        months = [m["month"] for m in data]
        assert months == [f"2025-{n:02d}" for n in range(1, 13)]
        for m in data:
            for field in ("month", "order_count", "revenue", "delivered_count"):
                assert field in m
            assert round(m["revenue"], 2) == m["revenue"]
            assert 0 <= m["delivered_count"] <= m["order_count"]

    @pytest.mark.parametrize("filters", FILTER_CASES)
    def test_monthly_matches_filtered_orders(self, client, filters):
        """Test monthly totals equal the orders the same filters return."""
        orders = client.get(f"/api/orders?{query(filters)}").json()
        trends = client.get(f"/api/reports/monthly-trends?{query(filters)}").json()

        assert sum(m["order_count"] for m in trends) == len(orders)
        expected_revenue = sum(o["total_value"] for o in orders)
        assert abs(sum(m["revenue"] for m in trends) - expected_revenue) < 0.05

    def test_monthly_quarter_filter(self, client):
        """Test a quarter filter yields exactly that quarter's three months."""
        data = client.get("/api/reports/monthly-trends?month=Q3-2025").json()
        assert [m["month"] for m in data] == ["2025-07", "2025-08", "2025-09"]

    def test_reports_agree(self, client):
        """Test quarterly and monthly reports add up to the same totals."""
        quarterly = client.get("/api/reports/quarterly").json()
        monthly = client.get("/api/reports/monthly-trends").json()
        assert sum(q["total_orders"] for q in quarterly) == sum(m["order_count"] for m in monthly)
        assert abs(sum(q["total_revenue"] for q in quarterly) - sum(m["revenue"] for m in monthly)) < 0.05


class TestReportsAcrossYears:
    """Orders outside 2025 used to be dropped; quarters must sort chronologically."""

    @pytest.fixture
    def extra_orders(self):
        added = [
            {"id": "x1", "order_number": "ORD-X1", "customer": "Test", "items": [],
             "status": "Delivered", "warehouse": "Tokyo", "category": "Sensors",
             "order_date": "2026-01-15T10:00:00", "expected_delivery": "2026-01-25T10:00:00",
             "total_value": 100.0},
            {"id": "x2", "order_number": "ORD-X2", "customer": "Test", "items": [],
             "status": "Shipped", "warehouse": "Tokyo", "category": "Sensors",
             "order_date": "", "expected_delivery": "", "total_value": 50.0},
        ]
        main.orders.extend(added)
        yield added
        for order in added:
            main.orders.remove(order)

    def test_new_year_order_counted_and_sorted(self, client, extra_orders):
        """Test a 2026 order lands in Q1-2026 after Q4-2025, and a dateless order is skipped."""
        quarters = [q["quarter"] for q in client.get("/api/reports/quarterly").json()]
        assert quarters == ["Q1-2025", "Q2-2025", "Q3-2025", "Q4-2025", "Q1-2026"]

        months = [m["month"] for m in client.get("/api/reports/monthly-trends").json()]
        assert months[-1] == "2026-01"
        assert "" not in months
