import pytest
from fastapi.testclient import TestClient

from astral_agents.bridge_api import create_app

TOKEN = "test-token-with-at-least-24-characters"


def test_bridge_auth_ingest_and_export(tmp_path):
    client = TestClient(create_app(tmp_path / "bridge.sqlite", TOKEN))
    assert client.get("/v1/nodes").status_code == 401
    assert client.get("/v1/nodes", headers={"Authorization": "Bearer wrong"}).status_code == 401
    client.headers["Authorization"] = "Bearer " + TOKEN
    assert client.get("/v1/health").json()["status"] == "ready"
    event = {"source": "ocr", "timeline": "t1", "event_id": "e1",
             "text": "你好", "cast": "三月七"}
    response = client.post("/v1/ingest", json=event)
    assert response.status_code == 200
    assert response.json()["created"]
    node_id = response.json()["id"]
    assert client.post("/v1/ingest", json=event).json() == {"id": node_id, "created": False}
    assert client.post("/v1/ingest", json=event | {"text": "改过"}).status_code == 409
    archive = client.get("/v1/branches/" + node_id).json()
    assert len(archive["nodes"]) == 1
    assert client.post("/v1/import", json=archive).status_code == 201
    assert client.get("/v1/nodes?q=你好&limit=1").json()["total"] == 2
    assert len(client.get("/v1/nodes?limit=1").json()["items"]) == 1
    assert client.get("/v1/branches/missing").status_code == 404


def test_bridge_rejects_invalid_requests(tmp_path):
    client = TestClient(create_app(tmp_path / "invalid.sqlite", TOKEN),
                        headers={"Authorization": "Bearer " + TOKEN})
    assert client.post("/v1/nodes", json={"title": "x", "content": "x", "cast": "，"}).status_code == 422
    assert client.post("/v1/nodes", json={"title": "x", "content": "x", "cast": "丹恒", "parent": "missing"}).status_code == 400
    assert client.post("/v1/ingest", content=b"x" * (8 * 1024 * 1024 + 1)).status_code == 413
    assert client.get("/v1/nodes").json()["total"] == 0


def test_bridge_rejects_short_token_unauthenticated_large_body_and_bad_import(tmp_path):
    with pytest.raises(ValueError, match="24"):
        create_app(tmp_path / "short.sqlite", "too-short")

    client = TestClient(create_app(tmp_path / "guard.sqlite", TOKEN))
    # Unauthenticated oversized POST is rejected with 401 before buffering up to 8 MB.
    assert client.post("/v1/ingest", content=b"x" * (8 * 1024 * 1024 + 1)).status_code == 401

    client.headers["Authorization"] = "Bearer " + TOKEN
    # Invalid archive graphs fail validation with 422.
    bad_archives = [
        {"version": 99, "nodes": [], "chats": []},
        {"version": 1, "nodes": [
            {"id": "n1", "parent": "missing", "title": "a", "content": "b", "cast": "三月七", "created": "2026-01-01"}
        ], "chats": []},
        {"version": 1, "nodes": [
            {"id": "n1", "parent": None, "title": "a", "content": "b", "cast": "三月七", "created": "2026-01-01"}
        ], "chats": [{"node": "missing", "actor": "三月七", "question": "q", "answer": "a"}]},
    ]
    for bad in bad_archives:
        assert client.post("/v1/import", json=bad).status_code == 422

    # SQL pagination boundaries and literal LIKE escaping for '%' and '_'.
    for i, text in enumerate(("100%确认", "under_score", "普通句子"), start=1):
        assert client.post("/v1/nodes", json={"title": f"t{i}", "content": text, "cast": "丹恒"}).status_code == 201
    page = client.get("/v1/nodes?offset=1&limit=1").json()
    assert page["total"] == 3 and len(page["items"]) == 1 and page["items"][0]["title"] == "t2"
    assert client.get("/v1/nodes?offset=99&limit=10").json() == {"total": 3, "items": []}
    assert client.get("/v1/nodes?q=100%25").json()["total"] == 1
    assert client.get("/v1/nodes?q=_score").json()["total"] == 1
