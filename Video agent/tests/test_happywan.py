"""HappyWan video models (verified live 2026-12-08): input.media payloads, SOTA defaults, catalogue, probe. Offline."""
import pytest

from app import models_catalog, settings
from app.providers import dashscope as ds
from app.tools import probe_models
from tests.test_dashscope_payloads import client  # noqa: F401  (the offline DashScope fixture)


def _body(calls):
    return next(x[4] for x in calls if x[0] == "POST" and "video-synthesis" in x[1])


@pytest.mark.parametrize("model", ["happywan-prime", "happywan"])
def test_i2v_uses_the_media_protocol(client, model):  # noqa: F811
    c, calls, img, tmp = client
    c.video("动作", tmp / "o.mp4", mode="i2v", image=img, last_image=img, duration=6, ratio="16:9", model=model)
    b = _body(calls)
    assert b["model"] == model and "img_url" not in b["input"]
    assert [x["type"] for x in b["input"]["media"]] == ["first_frame", "last_frame"]
    assert all(x["url"].startswith("oss://") for x in b["input"]["media"])
    assert b["parameters"]["duration"] == 6 and "size" not in b["parameters"] and "ratio" not in b["parameters"]
    url = next(x[1] for x in calls if x[0] == "POST" and "video-synthesis" in x[1])
    assert url.endswith("/api/v1/services/aigc/video-generation/video-synthesis")


@pytest.mark.parametrize("model", ["happywan-prime", "happywan"])
def test_t2v_and_r2v_use_the_media_protocol(client, model):  # noqa: F811
    c, calls, img, tmp = client
    c.video("动作", tmp / "t.mp4", mode="t2v", duration=5, ratio="9:16", model=model)
    t = _body(calls)
    assert t["model"] == model and "media" not in t["input"] and t["parameters"]["ratio"] == "9:16" and "size" not in t["parameters"]
    calls.clear()
    c.video("动作", tmp / "r.mp4", mode="r2v", refs=[img, img], duration=5, ratio="16:9", model=model)
    r = _body(calls)
    assert r["model"] == model and [x["type"] for x in r["input"]["media"]] == ["reference_image", "reference_image"]
    assert "reference_video_urls" not in r["input"]


def test_sota_defaults_are_happywan_and_wan3_stays_selectable():
    assert settings.DEFAULTS["video_model"] == "happywan-prime" and settings.DEFAULTS["video_fallback_model"] == "happywan"
    assert models_catalog.sota_defaults()["video_model"] == "happywan-prime"
    assert models_catalog.sota_defaults()["video_fallback_model"] == "happywan"
    vids = {m["id"]: m for m in models_catalog.domains()["video"]["models"]}
    assert vids["happywan-prime"]["sota"] and vids["happywan"]["sota"]
    assert {"wan3.0-video-prime", "wan3.0-video"} <= set(vids) and not vids["wan3.0-video-prime"]["sota"]
    assert settings.DEFAULTS["allow_model_fallback"] is False


def test_probe_recommends_happywan_when_the_key_has_it():
    ok = {m: {"available": True} for m in ("happywan-prime", "happywan", "wan3.0-video-prime", "wan3.0-video", "wan2.7-i2v")}
    rec = probe_models.recommend(ok)
    assert rec["video_model"] == "happywan-prime" and rec["video_fallback_model"] == "happywan"
    rec = probe_models.recommend({**ok, "happywan": {"available": False}})
    assert rec["video_model"] == "happywan-prime" and rec["video_fallback_model"] == "wan3.0-video"
    assert [m for m, _ in probe_models.VIDEO_CANDIDATES][:2] == ["happywan-prime", "happywan"]
