"""The dashboard reads logs and serves them read-only on the loopback address."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from jev_core.localserver import GuardedServer
from jev_dash import data
from jev_dash.server import make_handler


def write(path, recs):
    path.write_text("".join(json.dumps(r) + "\n" for r in recs) + "{broken\n", encoding="utf-8")


@pytest.fixture
def var(tmp_path):
    write(
        tmp_path / "judge-log.jsonl",
        [
            {
                "ts": "2026-11-16T08:00:00+0100",
                "tag": "router",
                "questions": {"a": {}},
                "cost_usd": 0.001,
                "latency_ms": 900,
                "input_tokens": 10,
            },
            {
                "ts": "2026-11-16T08:01:00+0100",
                "tag": "shared",
                "questions": {"router.a": {}, "context.b": {}},
                "cached": True,
            },
            {"ts": "2026-11-16T08:02:00+0100", "tag": "shared", "questions": {"a": {}}, "error": "boom"},
        ],
    )
    write(tmp_path / "scan-log.jsonl", [{"ts": "2026-11-16T08:00:00+0100", "action": "strip"}])
    return tmp_path


def test_tools_of_reads_prefixes_of_joint_calls():
    assert data.tools_of({"tag": "shared", "questions": {"router.a": 1, "context.b": 2}}) == ["context", "router"]
    assert data.tools_of({"tag": "shared", "questions": {"complexity": 1, "deep": 2}}) == ["router"]
    assert data.tools_of({"tag": "shared", "questions": {"continue": 1}}) == ["context"]
    assert data.tools_of({"tag": "monitor", "questions": {"x": 1}}) == ["monitor"]


def test_judge_requests_newest_first_and_broken_line_skipped(var):
    recs = data.judge_requests(var)
    assert [r["ts"][11:16] for r in recs] == ["08:02", "08:01", "08:00"]
    assert recs[1]["_joint"] and not recs[0]["_joint"]
    stats = data.judge_stats(recs)
    assert stats["calls"] == 3 and stats["errors"] == 1 and stats["joint"] == 1 and stats["cached"] == 1


def test_missing_logs_are_empty_not_errors(tmp_path):
    assert data.log_records(tmp_path, "router") == []
    assert data.log_records(tmp_path, "nonsense") == []


def serve(var):
    httpd = GuardedServer(("127.0.0.1", 0), make_handler(var))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def get(port, path, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": host} if host else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_server_serves_page_and_api_read_only(var, monkeypatch):
    monkeypatch.setattr(data, "probe", lambda port, header: {"up": False, "health": {}})
    httpd, port = serve(var)
    try:
        code, body = get(port, "/")
        assert code == 200 and "Jev dashboard" in body
        code, body = get(port, "/api/log/judge")
        assert code == 200 and len(json.loads(body)["records"]) == 3
        code, body = get(port, "/api/log/scanner")
        assert json.loads(body)["records"][0]["action"] == "strip"
        code, body = get(port, "/api/overview")
        assert code == 200 and json.loads(body)["judge"]["calls"] == 3
        assert get(port, "/api/log/../../etc/passwd")[0] == 404
        assert get(port, "/api/log/passwd")[0] == 404
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/overview", data=b"{}", method="POST")
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=5)
        assert err.value.code == 405
    finally:
        httpd.shutdown()


def test_wrong_host_header_is_refused(var):
    httpd, port = serve(var)
    try:
        assert get(port, "/api/overview", host="evil.example")[0] == 403
        assert get(port, "/", host="evil.example")[0] == 403
    finally:
        httpd.shutdown()


def test_state_is_cut_when_logged(tmp_path):
    from jev_core import FakeJudge, LoggingJudge, YesNo
    from jev_core.log import MAX_STATE_CHARS

    path = tmp_path / "j.jsonl"
    LoggingJudge(FakeJudge(), path, log_state=True, tag="t").ask("x" * (MAX_STATE_CHARS + 50), {"q": YesNo("?")})
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert len(rec["state"]) == MAX_STATE_CHARS and rec["state_truncated"] is True
    path2 = tmp_path / "k.jsonl"
    LoggingJudge(FakeJudge(), path2, tag="t").ask("secret", {"q": YesNo("?")})
    assert "state" not in json.loads(path2.read_text(encoding="utf-8"))
