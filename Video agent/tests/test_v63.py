import json
from pathlib import Path
import pytest
from app import media, native, segment_qc, validate, qa, settings, store
from app.agents import craft, crew


@pytest.mark.parametrize("field", ["start_state","end_state","prop_states"])
def test_state_refs(field):
    sh = {"id":"S01", field:{"拖鞋":"胖橘在旁"} if field=="prop_states" else "胖橘靠近拖鞋"}
    anchors = [{"type":"prop","id":"a","name":"拖鞋"},{"type":"character","id":"b","name":"胖橘"}]
    assert [x["id"] for x in native.segment_refs({"shots":[sh],"anchors":anchors},{"shot_ids":["S01"]})]==["b","a"]


def test_duration_and_constraints():
    brief = "60 秒，12 公斤可单手拎，续航 30 公里，必须出现电池"
    lines = [{"type":"action","text":"电池续航30公里"}]
    assert len(validate.requirement_issues(brief,lines))==1
    assert not validate.requirement_issues(brief, lines+[{"text":"12公斤"}])
    groups = [{"shots":[{"duration":4,"action":"跑","intent":"关键"} for _ in range(3)]} for _ in range(7)]
    native.fit_duration(groups,60,(5,10,45))
    assert 51 <= sum(s["duration"] for g in groups for s in g["shots"]) <= 69
    assert crew._fill_script_meta({"scenes":[{}]},"60 秒竖屏：《拖鞋失踪案》")["title"]=="拖鞋失踪案"


def test_vocab():
    vocab = Path(__file__).resolve().parents[2]/"Shared/slop.json"
    assert tuple(json.loads(vocab.read_text("utf8")))==craft.SLOP_WORDS


def test_black_retry(tmp_path):
    path=tmp_path/"black.mp4"
    media.run(["-f","lavfi","-i","color=black:s=160x90:d=3",path])
    take, checks=segment_qc.generate_checked(lambda i:(path,i),lambda p:segment_qc.check("",p,[],[],{},False))
    assert take[1]==1 and len(checks)==2 and "黑屏" in checks[-1]["issues"]


def test_budget_reserves_concurrent_calls(monkeypatch):
    monkeypatch.setattr(store,"get",lambda pid:{"settings":{"pipeline":"native"}})
    with qa.reserve("p",80,settings.DEFAULTS):
        with pytest.raises(qa.BudgetExceededError):
            qa.check_budget("p",50,settings.DEFAULTS)
        qa.check_budget("p",50,{**settings.DEFAULTS,"film_cap_cny":150})


def test_preflight_stops_before_generation(monkeypatch):
    from app.agents.orchestrator import Runner
    p={"settings":{"pipeline":"native","target_duration":90},"anchors":[]}
    monkeypatch.setattr(settings,"project_media_mode",lambda *args:"real")
    monkeypatch.setattr(settings,"load",lambda:{**settings.DEFAULTS,"video_resolution":"1080P"})
    monkeypatch.setattr(store,"get",lambda pid:p)
    assert Runner("p")._run_native()["needs_confirm"]


def test_shared_rate_limit(monkeypatch):
    from app.providers import limiter
    from types import SimpleNamespace
    clock=[0.]
    monkeypatch.setattr(limiter,"time",SimpleNamespace(monotonic=lambda:clock[0],sleep=lambda n:clock.__setitem__(0,clock[0]+n)))
    monkeypatch.setattr(limiter,"_next",{})
    cfg={"model_rpm":{"image":12}}
    limiter.acquire("image",cfg)
    limiter.feedback("image",SimpleNamespace(status_code=429,headers={"Retry-After":"20"}))
    limiter.acquire("image",cfg)
    assert clock[0]==20
    limiter.acquire("image",cfg)
    assert clock[0]==25


def test_model_qc_receives_references_and_obeys_settings(tmp_path, monkeypatch):
    from PIL import Image
    path = tmp_path/"sample.mp4"
    ref = tmp_path/"a.png"
    Image.new("RGB",(64,64)).save(ref)
    media.run(["-f","lavfi","-i","testsrc=size=160x90:duration=1","-pix_fmt","yuv420p",path])
    monkeypatch.setattr(store,"get",lambda pid:{"settings":{"pipeline":"native"}})
    monkeypatch.setattr(qa,"record_cost_and_call",lambda *args:None)
    calls=[]
    def inspect(*args):
        calls.append(args)
        return {"ok":False,"reason":"道具变色"}
    monkeypatch.setattr(qa,"_omni_video_json",inspect)
    for enabled in (False,True):
        result=segment_qc.check("test",path,[ref],["拖鞋"],{**settings.DEFAULTS,"segment_review":enabled},True)
        assert len(calls)==int(enabled)
    assert "拖鞋" in calls[0][-2] and len(calls[0][-1])==1 and "道具变色" in result["issues"]


def test_legacy_settings_cannot_reenable_auto_sync(monkeypatch):
    from app import studio_report
    monkeypatch.setattr(settings,"load",lambda:{"studio_report":True})
    assert not studio_report.enabled()


def test_unit_examples():
    from pathlib import Path
    examples = next(d/"Shared/claim_examples.json" for d in Path(__file__).resolve().parents if (d/"Shared/claim_examples.json").exists())
    for brief, expected in json.loads(examples.read_text("utf8")):
        assert validate.requirements(brief)==expected
