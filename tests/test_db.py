"""Integration test; runs only when TEST_DATABASE_URL points at a scratch Postgres."""
import json
import os

import httpx
import pytest

from mcp_analyzer import db, runner
from mcp_analyzer.client import ShopMcpClient

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(DSN)
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    db.init_db(c)
    f = tmp_path / "needs.json"
    f.write_text(json.dumps([{"code": "quiet", "text": "quiet keyboard for an open office", "source": "llm-persona",
                              "phrasings": [{"agent": "test", "query": "silent keyboard office"}]}]))
    runner.load_needs(c, str(f))
    return c


def client(status=200):
    body = {"products": [{"id": f"p{i}", "title": "Silent keyboard"} for i in range(12)], "pagination": {"total_count": 99}}

    def h(req):
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": body, "content": []}})
    return ShopMcpClient(http=httpx.Client(transport=httpx.MockTransport(h)), min_interval_s=0)


def test_run_stores_derived_and_purges(conn):
    rid = runner.run(conn, client())
    assert conn.execute("SELECT status FROM run WHERE id=%s", (rid,)).fetchone()["status"] == "ok"
    assert conn.execute("SELECT count(*) c FROM result").fetchone()["c"] == 12
    r = conn.execute("SELECT title_terms FROM result WHERE rank=1").fetchone()
    assert r["title_terms"] == ["silent", "keyboard"]
    conn.execute("UPDATE raw_response SET fetched_at = now() - interval '25 hours'")
    assert db.purge_raw(conn) == 1
    assert conn.execute("SELECT count(*) c FROM result").fetchone()["c"] == 12


def test_blocked_marks_run(conn):
    rid = runner.run(conn, client(403))
    assert conn.execute("SELECT status FROM run WHERE id=%s", (rid,)).fetchone()["status"] == "blocked"


def test_daily_cap(conn):
    rid = runner.run(conn, client(), cap=0)
    assert conn.execute("SELECT count(*) c FROM probe WHERE run_id=%s", (rid,)).fetchone()["c"] == 0


def test_pages_render(conn, monkeypatch):
    from fastapi.testclient import TestClient
    from mcp_analyzer import web
    runner.run(conn, client())
    conn.execute("INSERT INTO tracked VALUES ('p3', 'mine: test board')")
    conn.execute("INSERT INTO suggestion(group_key, text) VALUES ('p3', 'add \"silent\" to title')")
    monkeypatch.setenv("DATABASE_URL", DSN)
    tc = TestClient(web.app)
    pid = conn.execute("SELECT id FROM phrasing").fetchone()["id"]
    for path in ["/", "/grid", f"/query/{pid}", "/experiments"]:
        r = tc.get(path)
        assert r.status_code == 200, path
    assert "mine: test board" in tc.get("/grid").text
    assert "hypothesis, untested" in tc.get("/experiments").text
