"""Studio hook: a finished film, a QA stop or a failed run is reported to Agent Eval Studio (best effort, never breaks a run)."""
import pytest

from app import studio_report
from app.agents import orchestrator


@pytest.fixture()
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(studio_report, "enabled", lambda: True)
    monkeypatch.setattr(studio_report, "_post", lambda url, body: got.append((url, body)))
    return got


def _runner():
    cls = next(v for k, v in vars(orchestrator).items() if isinstance(v, type) and hasattr(v, "_reported"))
    return cls("20261208-120000-aaaa")


def _drain():
    import threading
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon:
            t.join(1)


def test_notify_posts_id_and_trigger_only(sent):
    studio_report.notify("20261208-120000-aaaa", "film_done", "ok", wait=True)
    url, body = sent[0]
    assert url.endswith("/api/local-creations/report") and body == {"project_id": "20261208-120000-aaaa", "trigger": "film_done", "reason": "ok"}


def test_film_done_qa_blocked_and_failure_are_reported(sent):
    r = _runner()
    assert r._reported(lambda: {"film": {"video": "x"}}, "film_done") == {"film": {"video": "x"}}
    r._reported(lambda: {"needs_user": True, "problems": ["S01: x"]}, "film_done")
    with pytest.raises(RuntimeError):
        r._reported(lambda: (_ for _ in ()).throw(RuntimeError("对白镜头 S02 没有配音")), "film_done")
    _drain()
    assert [b["trigger"] for _, b in sent] == ["film_done", "qa_blocked", "failed"]
    assert "没有配音" in sent[2][1]["reason"]


def test_studio_being_off_never_breaks_anything(monkeypatch):
    monkeypatch.setattr(studio_report, "enabled", lambda: True)
    monkeypatch.setattr(studio_report.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("refused")))
    studio_report.notify("20261208-120000-aaaa", "failed", wait=True)


def test_switch_off_and_offline_demo_send_nothing(monkeypatch):
    from app import llm, settings
    monkeypatch.setattr(settings, "load", lambda: {"studio_report": False})
    assert studio_report.notify("x", "film_done") is None
    monkeypatch.setattr(settings, "load", lambda: {"studio_report": True})
    monkeypatch.setattr(llm, "_override", object())
    assert studio_report.notify("x", "film_done") is None
