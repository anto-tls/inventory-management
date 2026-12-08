"""
Tests for the restocking endpoints (recommendations and in-memory orders).
"""

import pytest

import mock_data


@pytest.fixture(autouse=True)
def clear_restock_orders():
    """Restock orders live in a module-level list; isolate each test."""
    mock_data.restock_orders.clear()
    yield
    mock_data.restock_orders.clear()


class TestRestockRecommendations:
    def test_default_budget_is_midpoint(self, client):
        data = client.get("/api/restocking/recommendations").json()
        assert data["min_budget"] <= data["budget"] <= data["max_budget"]
        assert data["budget"] == pytest.approx(
            (data["min_budget"] + data["max_budget"]) / 2, abs=0.01
        )

    def test_decreasing_trend_excluded(self, client):
        data = client.get("/api/restocking/recommendations").json()
        assert all(item["trend"] != "decreasing" for item in data["items"])
        assert "MTR-304" not in {item["item_sku"] for item in data["items"]}

    def test_selected_lines_fit_budget(self, client):
        for budget in (0, 500, 3000, 100000):
            data = client.get(f"/api/restocking/recommendations?budget={budget}").json()
            selected_cost = sum(i["line_cost"] for i in data["items"] if i["selected"])
            assert selected_cost <= budget + 0.01
            assert data["total_cost"] == pytest.approx(selected_cost, abs=0.01)
            assert data["remaining_budget"] == pytest.approx(
                budget - selected_cost, abs=0.01
            )

    def test_max_budget_selects_everything(self, client):
        max_budget = client.get("/api/restocking/recommendations").json()["max_budget"]
        data = client.get(f"/api/restocking/recommendations?budget={max_budget}").json()
        assert all(item["selected"] for item in data["items"])

    def test_increasing_trend_ranked_first(self, client):
        trends = [
            i["trend"]
            for i in client.get("/api/restocking/recommendations").json()["items"]
        ]
        assert trends == sorted(trends, key=lambda t: 0 if t == "increasing" else 1)

    def test_negative_budget_rejected(self, client):
        assert (
            client.get("/api/restocking/recommendations?budget=-1").status_code == 422
        )


class TestRestockOrders:
    def test_create_and_list_order(self, client):
        response = client.post(
            "/api/restocking/orders",
            json={
                "items": [
                    {"item_sku": "WDG-001", "quantity": 10},
                    {"item_sku": "BRG-102", "quantity": 2},
                ]
            },
        )
        assert response.status_code == 201
        order = response.json()
        assert order["id"] == "RST-0001"
        assert order["status"] == "Submitted"
        # Lead time is that of the slowest item (BRG-102: 10 days vs WDG-001: 7 days).
        assert order["lead_time_days"] == 10
        assert order["total_cost"] == pytest.approx(10 * 12.50 + 2 * 34.00)
        assert order["expected_delivery"] > order["created_date"]

        listed = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in listed] == ["RST-0001"]

    def test_unknown_sku_rejected(self, client):
        response = client.post(
            "/api/restocking/orders",
            json={"items": [{"item_sku": "NOPE-1", "quantity": 1}]},
        )
        assert response.status_code == 400

    def test_empty_or_invalid_order_rejected(self, client):
        assert (
            client.post("/api/restocking/orders", json={"items": []}).status_code == 422
        )
        assert (
            client.post(
                "/api/restocking/orders",
                json={"items": [{"item_sku": "WDG-001", "quantity": 0}]},
            ).status_code
            == 422
        )
