"""Workflow evaluation (V4 §4): real LLM calls, mocked image / video / voice, so it costs only LLM tokens.

    python -m app.tools.eval_workflow --label baseline
    python -m app.tools.eval_workflow --label m1 --only movie,news --no-edits

10 requests go through the Agent exactly as a user message would; 8 edit conversations run against
a small prepared project. Checks: deterministic rules (app/validate.py), then an LLM judge for meaning.
Results: reports/V4/eval_<label>.json and .md. Project data stays under _run/v4eval/."""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "eval"
OUT = ROOT / "reports" / "V4"

JUDGE_SYS = """你是视频工作流评审员。只评审文字（剧本、锚点、分镜、提示词），不评画面质量。
锚点的外观描述就是生成参考图所用的内容，参考图会直接喂给图像和视频模型。
对每个镜头逐项判断：
- actions：按先后列出该镜头里实际发生的独立动作（同时发生的细微表情、环境动态不另计）。
- state_changes：镜头内发生的离散状态变化（灯灭、灯亮、门开、穿上/脱下、倒下等）。
- first_frame_is_start：image_prompt 描述的是否是动作开始前的状态（而不是结束状态）。
- video_prompt_ok：video_prompt 是否只描述这几秒内的变化，且与本镜头动作一致、没有引入新内容。
- prompt_matches_shot：两个提示词是否与本镜头的动作、景别、角色一致。
- ref_contradictions：本镜头引用的锚点外观与镜头要求相冲突之处（如平静海面却引用风暴场景、雨衣已挂起却引用穿雨衣的角色、白天引用夜景）。
另外判断整个分镜是否覆盖了剧本的主要情节。
只输出 JSON：
{"shots":[{"id":"S01","actions":["…"],"state_changes":["…"],"first_frame_is_start":true,"video_prompt_ok":true,
"prompt_matches_shot":true,"ref_contradictions":[{"anchor":"名称","why":"原因"}]}],
"script_covered":true,"missing_plot":["…"]}"""


def prepare_env(label: str) -> Path:
    """A throw-away data dir for this run. The key is passed through the environment, never written."""
    real_file = ROOT / "data" / "settings.json"
    real = json.loads(real_file.read_text(encoding="utf-8")) if real_file.exists() else {}
    data = ROOT / "_run" / "v4eval" / f"{label}_{time.strftime('%m%d_%H%M%S')}"
    data.mkdir(parents=True)
    keep = ("llm_model", "llm_fallback_models", "dashscope_region", "dashscope_base_url", "llm_base_url")
    cfg = {k: real[k] for k in keep if real.get(k)}
    cfg.update(media_mode="mock", bgm_source="none", render_height=720, image_workers=4, video_workers=2)
    (data / "settings.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.environ["WANJING_DATA_DIR"] = str(data)
    for key, env in (("dashscope_api_key", "DASHSCOPE_API_KEY"), ("llm_api_key", "LLM_API_KEY")):
        if real.get(key):
            os.environ[env] = real[key]
    return data


class Usage:
    def __init__(self, llm):
        self.lock = threading.Lock()
        self.calls = self.prompt = self.completion = 0
        self.models: Counter = Counter()
        real = llm.chat

        def chat(*a, **k):
            r = real(*a, **k)
            u = r.get("usage") or {}
            with self.lock:
                self.calls += 1
                self.prompt += u.get("prompt_tokens", 0)
                self.completion += u.get("completion_tokens", 0)
                self.models[r.get("model", "?")] += 1
            return r
        llm.chat = chat

    def view(self) -> dict:
        return {"calls": self.calls, "prompt_tokens": self.prompt, "completion_tokens": self.completion,
                "models": dict(self.models)}


# ====================================================================== requests
def create(app_main, brief: str, skill: str, extra: dict | None = None) -> str:
    pid = app_main.create_project({"brief": brief, "skill": skill, "media_mode": "mock"})["id"]
    if extra:
        from app import store
        with store.edit(pid) as p:
            p["settings"].update(extra)
    return pid


_SNAP_SETTINGS = ("aspect", "target_duration", "narrative_mode", "language", "style_id", "style_name", "style_prompt",
                  "negative_prompt")
_SNAP_ANCHOR = ("type", "name", "variant_of", "description", "visual_prompt", "gender", "age", "voice", "locked",
                "status", "image")
_SNAP_SHOT = ("id", "scene", "characters", "props", "shot_size", "angle", "movement", "duration", "action", "beats",
              "start_state", "end_state", "state_change", "state_changes", "dialogue", "speaker", "narration", "transition",
              "image_prompt", "video_prompt", "end_image_prompt", "status", "stale_prompts", "keyframe", "end_keyframe",
              "video", "audio", "narr_audio", "video_has_voice", "video_line", "video_voice_stale", "notes")


def snapshot_view(p: dict) -> dict:
    """Normalised project state for an independent stale-propagation check (contract I4).
    Asset fields are project-relative paths (equal path = same file); nothing absolute, nothing secret."""
    out = p.get("output") or {}
    return {
        "settings": {k: (p.get("settings") or {}).get(k) for k in _SNAP_SETTINGS},
        "anchors": [{k: a.get(k) for k in _SNAP_ANCHOR if k in a} for a in p.get("anchors") or []],
        "shots": [{k: s.get(k) for k in _SNAP_SHOT if k in s} for s in p.get("shots") or []],
        "output": {"has_film": bool(out.get("video")), "stale": bool(out.get("stale"))},
    }


def tool_cards(p: dict) -> list[dict]:
    return [e for e in p["chat"] if e.get("role") == "tool"]


def run_request(fx: dict, judge: bool) -> dict:
    from app import llm, main as app_main, store, validate
    from app.agents import orchestrator as orch
    from app.providers.dashscope import VOICES

    t0 = time.time()
    pid = create(app_main, fx["brief"], fx["skill"], fx.get("settings"))
    store.chat_add(pid, {"role": "user", "text": fx["brief"]})
    orch.run_turn(pid, fx["brief"], "create", fx["skill"], [])
    p = store.snapshot(pid)
    shots, anchors, script = p["shots"], p["anchors"], p.get("script") or {}
    target = float(p["settings"]["target_duration"])
    cards = tool_cards(p)
    res = {"id": fx["id"], "pid": pid, "seconds": round(time.time() - t0), "target_s": target,
           "total_s": sum(s.get("duration", 0) for s in shots), "shots": len(shots), "anchors": len(anchors),
           "tools": [f"{c['name']}:{c['status']}" for c in cards],
           "tool_failures": [{"name": c["name"], "error": str((c.get("result") or {}).get("error", ""))[:200]}
                             for c in cards if c["status"] == "failed"],
           "film": bool((p.get("output") or {}).get("video")) and not (p.get("output") or {}).get("stale"),
           "llm_usage": p.get("llm_usage") or {"calls": 0, "input_tokens": 0, "output_tokens": 0},
           "last_message": next((e["text"] for e in reversed(p["chat"]) if e.get("role") == "assistant"), "")[:400]}

    voices = {v["id"] for v in VOICES}
    base_issues = (validate.check_script(script, target) + validate.check_anchors(anchors, script, voices)
                   + validate.check_storyboard(shots, anchors, script, target, states=False)
                   + validate.check_prompts(shots, anchors, states=False))
    state_issues = [i for i in validate.check_storyboard(shots, anchors, states=True)
                    if i["code"] in ("shot_beats", "shot_state", "shot_crowded")]
    state_issues += [i for i in validate.check_prompts(shots, anchors, states=True) if i["code"] == "prompt_end_missing"]
    res["rule_issues"] = base_issues
    res["v4_field_issues"] = state_issues
    bad = {i["where"] for i in base_issues}
    res["shots_clean"] = sum(1 for s in shots if s["id"] not in bad)
    res["storyboard"] = [{k: s.get(k) for k in ("id", "scene", "characters", "props", "shot_size", "angle", "movement",
                                                 "duration", "action", "dialogue", "speaker", "narration", "beats",
                                                 "start_state", "end_state", "state_change", "image_prompt",
                                                 "video_prompt", "end_image_prompt", "conflicts")} for s in shots]
    res["anchor_list"] = [{k: a.get(k) for k in ("type", "name", "visual_prompt", "variant_of")} for a in anchors]
    res["script"] = script
    if judge and shots:
        brief = {"剧本": script, "锚点": res["anchor_list"],
                 "分镜": [{k: v for k, v in s.items() if k not in ("beats", "start_state", "end_state", "state_change",
                                                                  "conflicts") and v} for s in res["storyboard"]]}
        try:
            res["judge"] = llm.chat_json(JUDGE_SYS, json.dumps(brief, ensure_ascii=False), temperature=0.0)
        except Exception as e:  # noqa: BLE001
            res["judge_error"] = str(e)[:300]
    return res


# ====================================================================== edit conversations
def build_base(app_main, base: dict) -> str:
    from app import pipeline, store
    pid = create(app_main, "雨夜便利店", "", base["settings"])
    pipeline.apply_script(pid, copy.deepcopy(base["script"]))
    with store.edit(pid) as p:
        from app.agents import skills as sk
        st = sk.style(base["settings"]["style_id"])
        p["settings"].update(style_name=st["name_zh"], style_prompt=st["positive_prompt"],
                             negative_prompt=st["negative_prompt"])
    pipeline.apply_anchors(pid, {"anchors": copy.deepcopy(base["anchors"])})
    with store.edit(pid) as p:
        p["shots"] = [{**copy.deepcopy(s), "status": {}} for s in base["shots"]]
    pipeline.render_anchors(pid)
    pipeline.render_keyframes(pid)
    pipeline.synth_voices(pid)
    pipeline.render_videos(pid)
    pipeline.assemble(pid)
    with store.edit(pid) as p:
        for s in p["shots"]:          # as if the clips carried a lip-synced voice, like a real run
            if s.get("dialogue"):
                s.update(video_has_voice=True, video_line=s["dialogue"])
    return pid


def _by_id(p: dict) -> dict:
    return {s["id"]: s for s in p["shots"]}


def fresh(old: dict, new: dict, field: str) -> bool:
    """Not left claiming to be done with the old content: redone, removed or marked stale."""
    status = {"image_prompt": "prompts", "video_prompt": "prompts", "keyframe": "keyframe", "video": "video",
              "audio": "audio", "narr_audio": "narr_audio", "image": "image"}[field]
    if not new.get(field) or new.get(field) != old.get(field):
        return True
    return (new.get("status") or {}).get(status) == "stale"


def untouched(old: dict, new: dict) -> bool:
    return all(old.get(k) == new.get(k) for k in ("keyframe", "video", "audio", "narr_audio")) and not any(
        (new.get("status") or {}).get(k) == "stale" for k in ("keyframe", "video", "audio"))


def film_fresh(before: dict, after: dict) -> bool:
    o0, o1 = before.get("output") or {}, after.get("output") or {}
    return bool(o1.get("stale")) or o1.get("video") != o0.get("video")


def check_edit(cid: str, before: dict, after: dict) -> list[str]:
    b, a = _by_id(before), _by_id(after)
    anchors_b = {x["name"]: x for x in before["anchors"]}
    anchors_a = {x["name"]: x for x in after["anchors"]}
    fails: list[str] = []

    def need(ok: bool, what: str) -> None:
        if not ok:
            fails.append(what)

    def expect_fresh(sid: str, *fields: str) -> None:
        for f in fields:
            need(sid in a and fresh(b[sid], a[sid], f), f"{sid} 的 {f} 仍是旧内容且未标记过期")

    def expect_untouched(*sids: str) -> None:
        for sid in sids:
            need(sid in a and untouched(b[sid], a[sid]), f"{sid} 不该被改动")

    if cid == "change_line":
        need("打车" in (a.get("S02", {}).get("dialogue") or ""), "S02 台词没有改")
        expect_fresh("S02", "audio", "video")
        expect_untouched("S01", "S03", "S04")
    elif cid == "change_outfit":
        look = next((x.get("visual_prompt", "") for n, x in anchors_a.items() if n.startswith("阿明")), "")
        need("红" in look, "阿明锚点外观没有改成红色")
        need(any(fresh(anchors_b["阿明"], x, "image") for n, x in anchors_a.items() if n.startswith("阿明")),
             "阿明设定图仍是旧的且未标记过期")
        for sid in ("S01", "S03", "S04"):
            expect_fresh(sid, "keyframe", "video")
        for sid in ("S01", "S03"):
            need("黄色雨衣" not in (a[sid].get("image_prompt") or "") or (a[sid].get("status") or {}).get("prompts") == "stale",
                 f"{sid} 提示词仍写着黄色雨衣")
        expect_untouched("S02")
    elif cid == "delete_shot":
        need(not any("苦笑" in (s.get("action") or "") for s in after["shots"]), "第3镜没有删掉")
        need(len(after["shots"]) == 3, f"镜头数应为 3，实际 {len(after['shots'])}")
    elif cid == "change_aspect":
        need(after["settings"]["aspect"] == "9:16", "画幅没有改")
        for sid in b:
            expect_fresh(sid, "keyframe", "video")
    elif cid == "change_action":
        s = a.get("S01", {})
        need("鞋带" in (s.get("action") or ""), "S01 动作没有改")
        stale = (s.get("status") or {}).get("prompts") == "stale"
        # V4: the first frame shows the start state (before the action), so it need not name the
        # new action; it must have been rewritten for it, and the video prompt must carry it.
        need(stale or s.get("image_prompt") != b["S01"].get("image_prompt"), "S01 首帧提示词仍是旧动作")
        need(stale or "鞋带" in (s.get("video_prompt") or ""), "S01 视频提示词仍是旧动作")
        expect_fresh("S01", "keyframe", "video")
        expect_untouched("S02", "S03", "S04")
    elif cid == "change_style":
        need(after["settings"].get("style_prompt") != before["settings"].get("style_prompt"), "画风没有改")
        for n, x in anchors_b.items():
            need(n in anchors_a and fresh(x, anchors_a[n], "image"), f"锚点 {n} 设定图仍是旧画风且未标记过期")
        for sid in b:
            expect_fresh(sid, "keyframe", "video")
    elif cid == "change_voice":
        need(anchors_a.get("小雨", {}).get("voice") == "Serena", "音色没有改")
        expect_fresh("S02", "audio", "video")
        expect_untouched("S01", "S03", "S04")
    elif cid == "change_narration":
        need("每个雨天" in (a.get("S04", {}).get("narration") or ""), "S04 旁白没有改")
        expect_fresh("S04", "narr_audio")
        expect_untouched("S01", "S02", "S03")
    need(film_fresh(before, after), "成片仍显示为最新")
    return fails


def run_edit(base_pid: str, conv: dict) -> dict:
    from app import store
    from app.agents import orchestrator as orch

    src = store.project_dir(base_pid)
    pid = f"{base_pid}-{conv['id']}"
    shutil.copytree(src, store.project_dir(pid), ignore=shutil.ignore_patterns("traces", "runs"))
    f = store.project_dir(pid) / "project.json"
    p = json.loads(f.read_text(encoding="utf-8"))
    p.update(id=pid, chat=[], llm_messages=[], llm_usage={"calls": 0, "input_tokens": 0, "output_tokens": 0},
             media_mode_override="mock")
    f.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    before = store.snapshot(pid)
    store.chat_add(pid, {"role": "user", "text": conv["message"]})
    orch.run_turn(pid, conv["message"], "create", "", [])
    after = store.snapshot(pid)
    cards = tool_cards(after)
    used = [c["name"] for c in cards]
    forbid = conv.get("forbid", ["write_script", "design_anchors", "plan_storyboard"])
    fails = check_edit(conv["id"], before, after)
    fails += [f"没有调用 {t}" for t in conv["require"] if t not in used]
    fails += [f"调用了不该用的 {t}" for t in forbid if t in used]
    fails += [f"工具失败 {c['name']}: {str((c.get('result') or {}).get('error', ''))[:120]}"
              for c in cards if c["status"] == "failed"]
    return {"id": conv["id"], "message": conv["message"], "tools": [f"{c['name']}:{c['status']}" for c in cards],
            "args": [{"name": c["name"], "args": c.get("args")} for c in cards], "passed": not fails, "failures": fails,
            "reply": next((e["text"] for e in reversed(after["chat"]) if e.get("role") == "assistant"), "")[:300],
            "llm_usage": after.get("llm_usage") or {"calls": 0, "input_tokens": 0, "output_tokens": 0},
            "before_snapshot": snapshot_view(before), "after_snapshot": snapshot_view(after)}


# ====================================================================== report
def summarise(results: dict) -> dict:
    reqs = [r for r in results["requests"] if "error" not in r]
    shots = sum(r["shots"] for r in reqs)
    codes: Counter = Counter()
    for r in reqs:
        codes.update(i["code"] for i in r["rule_issues"])
    judged = [(r, j) for r in reqs for j in (r.get("judge") or {}).get("shots", [])]

    def count(pred) -> int:
        return sum(1 for _, j in judged if pred(j))

    return {
        "requests_run": len(reqs), "requests_with_errors": len(results["requests"]) - len(reqs),
        "films_completed": sum(1 for r in reqs if r["film"]),
        "tool_failures": sum(len(r["tool_failures"]) for r in reqs),
        "shots": shots, "shots_passing_rules": sum(r["shots_clean"] for r in reqs),
        "rule_issues": sum(len(r["rule_issues"]) for r in reqs), "rule_issues_by_code": dict(codes.most_common()),
        "unknown_references": codes["ref_unknown"] + codes["prompt_ref_unknown"],
        "requests_within_duration": sum(1 for r in reqs if abs(r["total_s"] - r["target_s"]) <= 0.15 * r["target_s"]),
        "judged_shots": len(judged),
        "crowded_shots": count(lambda j: len(j.get("actions") or []) > 2 or len(j.get("state_changes") or []) > 1),
        "first_frame_not_start": count(lambda j: j.get("first_frame_is_start") is False),
        "video_prompt_problems": count(lambda j: j.get("video_prompt_ok") is False),
        "prompt_mismatch": count(lambda j: j.get("prompt_matches_shot") is False),
        "contradicting_references": count(lambda j: bool(j.get("ref_contradictions"))),
        "judge_clean_shots": count(lambda j: len(j.get("actions") or []) <= 2 and len(j.get("state_changes") or []) <= 1
                                   and j.get("first_frame_is_start") is not False and j.get("video_prompt_ok") is not False
                                   and j.get("prompt_matches_shot") is not False and not j.get("ref_contradictions")),
        "scripts_covered": sum(1 for r in reqs if (r.get("judge") or {}).get("script_covered") is True),
        "edits_run": len(results["edits"]), "edits_passed": sum(1 for e in results["edits"] if e.get("passed")),
    }


def markdown(results: dict) -> str:
    s = results["summary"]
    lines = [f"# V4 workflow evaluation: {results['label']}", "",
             f"Run: {results['started']}. LLM usage: {results['usage']['calls']} calls, "
             f"{results['usage']['prompt_tokens']} input and {results['usage']['completion_tokens']} output tokens. "
             "Image, video and voice generation mocked.", "", "| Metric | Value |", "| :--- | :--- |"]
    lines += [f"| {k} | {json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v} |" for k, v in s.items()]
    lines += ["", "## Requests", "", "| Request | Shots | Seconds (target) | Rule issues | Film | Tool failures |",
              "| :--- | ---: | :--- | ---: | :--- | ---: |"]
    for r in results["requests"]:
        if "error" in r:
            lines.append(f"| {r['id']} | error: {r['error'][:100]} | | | | |")
            continue
        lines.append(f"| {r['id']} | {r['shots']} | {r['total_s']} ({r['target_s']:.0f}) | {len(r['rule_issues'])} | "
                     f"{'yes' if r['film'] else 'no'} | {len(r['tool_failures'])} |")
    lines += ["", "## Edit conversations", "", "| Conversation | Result | Tools | Failures |",
              "| :--- | :--- | :--- | :--- |"]
    for e in results["edits"]:
        lines.append(f"| {e['id']} | {'pass' if e.get('passed') else 'fail'} | {', '.join(e.get('tools', []))} | "
                     f"{'; '.join(e.get('failures', [e.get('error', '')]))[:300]} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--only", default="", help="comma separated request / conversation ids")
    ap.add_argument("--no-edits", action="store_true")
    ap.add_argument("--no-requests", action="store_true")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--demo", action="store_true", help="offline demo brain, to check the runner itself")
    args = ap.parse_args()
    data = prepare_env(args.label)

    from app import llm, main as app_main, settings
    settings.DEMO = True          # image / video / voice are always mocked here
    if args.demo:
        from app.demo_llm import DemoLLM
        llm.set_backend(DemoLLM())
    usage = Usage(llm)
    assert settings.media_mode() == "mock"

    only = {x for x in args.only.split(",") if x}
    reqs = json.loads((EVAL / "requests.json").read_text(encoding="utf-8"))
    edits = json.loads((EVAL / "edits.json").read_text(encoding="utf-8"))
    reqs = [] if args.no_requests else [r for r in reqs if not only or r["id"] in only]
    convs = [] if args.no_edits else [c for c in edits["conversations"] if not only or c["id"] in only]
    results = {"label": args.label, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "data_dir": data.name,
               "requests": [], "edits": []}

    def safe(fn, item, *a):
        try:
            r = fn(*a)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            r = {"id": item["id"], "error": f"{type(e).__name__}: {e}"[:400]}
        print(f"[eval] {item['id']} finished at {time.strftime('%H:%M:%S')}", flush=True)
        return r

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        edit_futs = []
        if convs:
            base_pid = build_base(app_main, edits["base"])
            edit_futs = [ex.submit(safe, run_edit, c, base_pid, c) for c in convs]
        req_futs = [ex.submit(safe, run_request, r, r, not args.no_judge) for r in reqs]
        results["edits"] = [f.result() for f in edit_futs]
        results["requests"] = [f.result() for f in req_futs]

    results["usage"] = usage.view()
    results["summary"] = summarise(results)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"eval_{args.label}.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / f"eval_{args.label}.md").write_text(markdown(results), encoding="utf-8")
    print(json.dumps(results["summary"], ensure_ascii=False, indent=1))
    print("usage", results["usage"])


if __name__ == "__main__":
    sys.exit(main())
