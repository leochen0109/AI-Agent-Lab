"""V6.2: a locked project.json on Windows ([WinError 5] project.tmp -> project.json) no longer stops a save."""
import json
import os

from app import fsutil, store


def _locked(times):
    real = os.replace
    calls = {"n": 0}

    def fake(src, dst):
        calls["n"] += 1
        if calls["n"] <= times:
            raise PermissionError(5, "拒绝访问。", str(src))
        return real(src, dst)
    return fake, calls


def test_replace_retries_while_the_target_is_locked(tmp_path, monkeypatch):
    fake, calls = _locked(3)
    monkeypatch.setattr(fsutil.os, "replace", fake)
    monkeypatch.setattr(fsutil.time, "sleep", lambda s: None)
    (tmp_path / "a.tmp").write_text("new", encoding="utf-8")
    (tmp_path / "a.json").write_text("old", encoding="utf-8")
    fsutil.replace(tmp_path / "a.tmp", tmp_path / "a.json")
    assert calls["n"] == 4 and (tmp_path / "a.json").read_text(encoding="utf-8") == "new"


def test_write_text_overwrites_in_place_when_the_lock_never_clears(tmp_path, monkeypatch):
    fake, calls = _locked(10 ** 6)
    monkeypatch.setattr(fsutil.os, "replace", fake)
    monkeypatch.setattr(fsutil.time, "sleep", lambda s: None)
    f = tmp_path / "project.json"
    f.write_text('{"v": 1}', encoding="utf-8")
    fsutil.write_text(f, '{"v": 2}')
    assert json.loads(f.read_text(encoding="utf-8")) == {"v": 2}
    assert not (tmp_path / "project.tmp").exists()
    assert calls["n"] == len(fsutil.WAITS) + 1


def test_store_save_survives_a_locked_project_json(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    fake, _ = _locked(10 ** 6)
    monkeypatch.setattr(fsutil.os, "replace", fake)
    monkeypatch.setattr(fsutil.time, "sleep", lambda s: None)
    (tmp_path / "p1").mkdir()
    store.save({"id": "p1", "title": "测试"})
    assert json.loads((tmp_path / "p1" / "project.json").read_text(encoding="utf-8"))["title"] == "测试"
