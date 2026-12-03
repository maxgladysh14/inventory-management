"""
Tests for tasks API endpoints.

Tasks are stored in memory for the lifetime of the server process, so every
test that creates a task cleans it up to stay independent of the others.
"""
import pytest


@pytest.fixture
def task_payload():
    """A valid task creation payload, matching what the client sends."""
    return {
        "title": "Review Q4 inventory levels",
        "priority": "high",
        "dueDate": "2025-10-08",
    }


@pytest.fixture
def created_task(client, task_payload):
    """Create a task for a test and delete it afterwards."""
    response = client.post("/api/tasks", json=task_payload)
    assert response.status_code == 201
    task = response.json()
    yield task
    client.delete(f"/api/tasks/{task['id']}")


class TestTasksEndpoints:
    """Test suite for task-related endpoints."""

    def test_get_all_tasks(self, client):
        """Test getting all tasks returns a list."""
        response = client.get("/api/tasks")
        assert response.status_code == 200

        data = response.json()
        assert isinstance(data, list)

    def test_task_structure(self, client, created_task):
        """Test that tasks expose the fields the client renders."""
        response = client.get("/api/tasks")
        data = response.json()

        task = next(t for t in data if t["id"] == created_task["id"])
        for field in ("id", "title", "priority", "dueDate", "status"):
            assert field in task

    def test_task_field_values(self, client, created_task):
        """Test that priority and status are constrained to valid values."""
        response = client.get("/api/tasks")
        data = response.json()

        valid_priorities = ["high", "medium", "low"]
        valid_statuses = ["pending", "completed"]

        for task in data:
            assert task["priority"] in valid_priorities
            assert task["status"] in valid_statuses
            assert isinstance(task["id"], str)

    def test_create_task(self, client, task_payload):
        """Test creating a task returns it with a generated id and pending status."""
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 201

        task = response.json()
        try:
            assert task["title"] == task_payload["title"]
            assert task["priority"] == task_payload["priority"]
            assert task["dueDate"] == task_payload["dueDate"]
            assert task["status"] == "pending"
            assert isinstance(task["id"], str)
            assert task["id"].startswith("task-")
        finally:
            client.delete(f"/api/tasks/{task['id']}")

    def test_created_task_appears_first(self, client, created_task):
        """Test that the newest task is first in the list."""
        response = client.get("/api/tasks")
        data = response.json()

        assert len(data) > 0
        assert data[0]["id"] == created_task["id"]

    def test_create_task_trims_title(self, client, task_payload):
        """Test that surrounding whitespace is stripped from the title."""
        task_payload["title"] = "   Approve Tokyo warehouse orders   "
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 201

        task = response.json()
        try:
            assert task["title"] == "Approve Tokyo warehouse orders"
        finally:
            client.delete(f"/api/tasks/{task['id']}")

    def test_create_task_defaults_priority(self, client, task_payload):
        """Test that priority defaults to medium when omitted."""
        del task_payload["priority"]
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 201

        task = response.json()
        try:
            assert task["priority"] == "medium"
        finally:
            client.delete(f"/api/tasks/{task['id']}")

    def test_create_task_ids_are_unique(self, client, task_payload):
        """Test that consecutive creates get distinct ids."""
        first = client.post("/api/tasks", json=task_payload).json()
        second = client.post("/api/tasks", json=task_payload).json()
        try:
            assert first["id"] != second["id"]
        finally:
            client.delete(f"/api/tasks/{first['id']}")
            client.delete(f"/api/tasks/{second['id']}")

    def test_create_task_rejects_blank_title(self, client, task_payload):
        """Test that a blank title is rejected with a validation error."""
        task_payload["title"] = "   "
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 422

    def test_create_task_rejects_missing_title(self, client, task_payload):
        """Test that a missing title is rejected with a validation error."""
        del task_payload["title"]
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 422

    def test_create_task_rejects_invalid_priority(self, client, task_payload):
        """Test that an unknown priority is rejected with a validation error."""
        task_payload["priority"] = "urgent"
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 422

    def test_create_task_rejects_invalid_due_date(self, client, task_payload):
        """Test that a non-ISO due date is rejected with a validation error."""
        task_payload["dueDate"] = "10/08/2025"
        response = client.post("/api/tasks", json=task_payload)
        assert response.status_code == 422

    def test_toggle_task(self, client, created_task):
        """Test that PATCH flips status between pending and completed."""
        task_id = created_task["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "pending"

    def test_toggle_task_persists_in_list(self, client, created_task):
        """Test that a toggled status is reflected when listing tasks."""
        task_id = created_task["id"]
        client.patch(f"/api/tasks/{task_id}")

        response = client.get("/api/tasks")
        task = next(t for t in response.json() if t["id"] == task_id)
        assert task["status"] == "completed"

    def test_toggle_nonexistent_task(self, client):
        """Test toggling a task that doesn't exist."""
        response = client.patch("/api/tasks/task-999999")
        assert response.status_code == 404

        data = response.json()
        assert "detail" in data
        assert "not found" in data["detail"].lower()

    def test_delete_task(self, client, task_payload):
        """Test deleting a task removes it from the list."""
        task = client.post("/api/tasks", json=task_payload).json()
        task_id = task["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert "message" in response.json()

        remaining_ids = [t["id"] for t in client.get("/api/tasks").json()]
        assert task_id not in remaining_ids

    def test_delete_nonexistent_task(self, client):
        """Test deleting a task that doesn't exist."""
        response = client.delete("/api/tasks/task-999999")
        assert response.status_code == 404

        data = response.json()
        assert "detail" in data
        assert "not found" in data["detail"].lower()

    def test_delete_task_twice(self, client, task_payload):
        """Test that deleting an already-deleted task returns 404."""
        task = client.post("/api/tasks", json=task_payload).json()
        task_id = task["id"]

        assert client.delete(f"/api/tasks/{task_id}").status_code == 200
        assert client.delete(f"/api/tasks/{task_id}").status_code == 404
