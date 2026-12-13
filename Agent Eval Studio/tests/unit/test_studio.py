from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.services import studio

PROMPT = "60 秒竖屏商品推广，展示 12 公斤折叠滑板车续航 30 公里，旁白讲解"


@pytest.fixture
def studio_client(tmp_path, monkeypatch):
    monkeypatch.setattr(studio.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(studio.line, "video_tasks", lambda *args: [])
    monkeypatch.setattr(studio.line.llm, "chat_json", lambda *a, **kw: pytest.fail("unexpected model call"))
    return TestClient(app, base_url="http://testserver/api/line/studio/")


def test_portable_gates_and_sandbox(studio_client, tmp_path):
    c = studio_client
    state = c.get("state").json()
    assert len(state["tasks"]) == 16
    assert sum(len(d["leaves"]) for d in state["domains"]) == 56
    row = c.post("analyze-query", json={"prompt": PROMPT}).json()
    assert row["passed"] and row["category"]["form"] == "promo"
    assert studio.tx.sub(row["category"]["main_sub"])["name"] == "道路交通"
    assert not c.post("analyze-query",json={"prompt": PROMPT[4:]}).json()["gates"][1][1]
    assert not c.post("analyze-query",json={"prompt": PROMPT, "target": "D01L01"}).json()["gates"][2][1]
    duplicate = c.post("analyze-query",json={"prompt":state["tasks"][0]["prompt"]}).json()
    assert not duplicate["passed"] and duplicate["collision"]
    for text in (PROMPT, PROMPT.replace("12 公斤","")):
        r = c.post("preview-rubric", json={"prompt":text}).json()
        assert len(r["blocks"]) == 6 and sum(r["blocks"].values()) == pytest.approx(100)
        assert sum(x["weight"] for x in r["rows"]) == pytest.approx(100)
        checks = " ".join(x["description"] for x in r["rows"] if x["block"]=="原文约束")
        assert ("12 公斤" in checks) == ("12 公斤" in text)
        assert "旁白" in checks and "30 公里" in checks
    assert not (tmp_path/"studio-demo.sqlite3").exists()
    neg = c.post("preview-rubric", json={"prompt": "50 秒横屏剧情短片，暴风雨夜老灯塔守塔人点亮灯塔，不需要中途确认，旁白讲述。"}).json()
    neg_checks = " ".join(x["description"] for x in neg["rows"] if x["block"] == "原文约束")
    assert "需要中途确认" not in neg_checks and "旁白" in neg_checks


def test_isolated_decisions_and_version_history(studio_client):
    c = studio_client
    draft = {"action":"publish","prompt":PROMPT}
    tid = c.post("decision",json=draft).json()["id"]
    assert c.post("decision",json=draft).status_code == 400
    assert c.post("decision",json={**draft,"action":"reject","reason":"偏题"}).is_success
    state = c.get("state").json()
    assert state["rejects"]["偏题"]==1 and len(state["tasks"])==17
    task = {"id":tid}
    row = c.post("review",json=task).json()["rubric"]["rows"][0]
    action = {**task,"action":"edit","version":1,"description":"检查成片能播放","code":row["code"]}
    assert c.post("review",json=action).status_code==400
    action.update(reviewer="test")
    assert c.post("review",json=action).is_success
    assert c.post("review",json=action).status_code==400
    assert c.post("review",json={**action,"action":"approve","version":2}).is_success
    saved = c.post("review",json=task).json()
    assert saved["version"]==2 and saved["history"][-1]["kind"]=="approve"
    assert saved["history"][0]["rubric"]["rows"][0]==row
    assert saved["rubric"]["rows"][0]["description"]==action["description"]


def test_offline_batch(studio_client):
    c = studio_client
    ids = [s["id"] for s in studio.tx.subs()]
    rows = c.post("derive",json={"targets":ids}).json()["rows"]
    assert len(rows)==len(ids) and all(len(x["gates"])==4 for x in rows)
    assert c.post("derive",json={"targets":ids[:1],"confirm_online":True}).status_code==400


def test_scaling_funnel_10_to_tasks(studio_client):
    c = studio_client
    for q in (studio.SEEDS[0], PROMPT):
        res = c.post("scale", json={"prompt": q}).json()
        assert res["total"] == 10
        assert 2 <= res["passed_count"] <= 3
        assert res["rejected_count"] == 10 - res["passed_count"]
        assert len(res["tasks"]) == res["passed_count"]
        for t in res["tasks"]:
            assert t["passed"] and t["rubric"] is not None
            assert t["rubric"]["total"] == pytest.approx(100)
            assert len(t["rubric"]["rows"]) >= 8

