"""V6 S2 text-stage evaluation: script -> anchors -> storyboard -> segment prompts, no pictures, no video.

    python -m app.tools.eval_text_stage                 # real LLM (qwen4-max) on Leo's machine, costs only tokens
    python -m app.tools.eval_text_stage --offline       # demo LLM, for the offline test suite
    python -m app.tools.eval_text_stage --only dl,xz    # a subset of the fixed briefs

What it checks for every brief (deterministic, no judge model):
- hard storyboard / prompt issues left after the director's repair pass (app/native.py check_board, check_prompt)
- A2 invariant: share of shots with start_state, end_state and action_count == 1
- anti-slop: filler words in storyboard text (app/agents/craft.py SLOP_WORDS) and in our composed prompts
- shots per segment and segment length against the settings range (5-45 s)
- HappyWan prompt structure: overview, reference binding, global setting, shot lines, negatives

Human spot review is still required (Spec 3.2): the report lists three random shots and one full segment prompt per
brief to read. Results: reports/V6/text_stage_<label>.json and .md; projects under _run/v6_text_eval/ (not shown in
the app's project list).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# the eval keeps its projects in its own data dir; the key comes from the app's own settings (env vars fill empty keys)
try:
    _key = json.loads((ROOT / "data" / "settings.json").read_text(encoding="utf-8")).get("dashscope_api_key") or ""
    if _key:
        os.environ.setdefault("DASHSCOPE_API_KEY", _key)
except (OSError, ValueError):
    pass
os.environ.setdefault("WANJING_DATA_DIR", str(ROOT / "_run" / "v6_text_eval"))
sys.path.insert(0, str(ROOT))

from app import llm, settings, store  # noqa: E402
from app import native, pipeline  # noqa: E402
from app.agents import craft, crew  # noqa: E402

OUT = ROOT / "reports" / "V6"

# fixed briefs: different main categories (plot, character, object/product, scene, information) and one unseen brief
BRIEFS = [
    {"id": "dl", "skill": "short_drama", "seconds": 60, "brief":
        "大梁年间，一位精通奇门遁甲的半仙在街头摆摊算命。微服私访的皇子来问姻缘，半仙拿出一叠命盘推演图（其实是数据报表），"
        "用严谨的命理算法给他分析，皇子被折服，最后发现半仙是前朝钦天监逃出来的数据天才。"},
    {"id": "xz", "skill": "short_drama", "seconds": 60, "brief":
        "传承三代的手工面馆，老板老张坚持酒香不怕巷子深，拒绝营销；儿子小张偷偷用 AI 做网红运营。老张从暴怒反对到被排队的人群打动，"
        "最后亲自出镜拉面。"},
    {"id": "cup", "skill": "product", "seconds": 30, "brief": "一款便携保温咖啡杯，保温 12 小时、单手开盖，通勤族早高峰的种草短视频。"},
    {"id": "radio", "skill": "warm_story", "seconds": 45, "brief": "外婆的旧收音机：孙女修好了它，第一次听到外婆年轻时点播的那首歌。"},
    {"id": "news", "skill": "news", "seconds": 40, "brief": "用 40 秒讲清楚什么是大模型 Agent，主播出镜，三个关键点。"},
    {"id": "unseen", "skill": "", "seconds": 50, "brief":
        "50 秒竖屏：一只橘猫偷偷把主人的拖鞋一只只藏进纸箱，主人回家后的反应要有反转，轻快配乐，有旁白。"},
]


def _shots_per_seg(p: dict) -> list[int]:
    return [len(g.get("shot_ids") or []) for g in p.get("segments") or []]


def run_one(b: dict, offline: bool) -> dict:
    t0 = time.time()
    settings.save({"pipeline_default": "native", "media_mode": "mock"})
    p = store.new_project(b["brief"], skill=b.get("skill") or "")
    pid = p["id"]
    with store.edit(pid) as px:
        px["settings"]["target_duration"] = b["seconds"]
        if b["id"] == "unseen":
            px["settings"]["aspect"] = "9:16"
    rec: dict = {"id": b["id"], "pid": pid, "brief": b["brief"][:60]}
    try:
        data = crew.write_script(store.get(pid), b["brief"])
        rec["script_issues"] = [i["code"] for i in data.get("_issues") or []]
        pipeline.apply_script(pid, data)
        native.ensure_style(pid)
        anchors = crew.design_anchors(store.get(pid))
        pipeline.apply_anchors(pid, anchors)
        board = native.plan_segments(store.get(pid))
        issues = list(board.get("_issues") or [])
        native.apply_board(pid, board)
    except llm.LLMError as e:
        rec.update(error=str(e)[:300], seconds=round(time.time() - t0, 1))
        return rec
    p = store.get(pid)
    shots = p.get("shots") or []
    hard = [i for i in issues if not str(i.get("code", "")).startswith("review_")]
    a2 = [s for s in shots if s.get("start_state") and s.get("end_state") and int(s.get("action_count") or 0) == 1]
    board_text = " ".join(str(s.get(k) or "") for s in shots for k in ("action", "intent", "start_state", "end_state"))
    # This evaluation stops before image generation. Validate planned anchor bindings with all images available.
    prompts, prompt_issues = [], []
    for seg in p.get("segments") or []:
        prompt, sent = native.compose_prompt(p, seg)
        prompts.append(prompt)
        prompt_issues.extend(native.check_prompt(p, seg, prompt, sent))
    structure = all(pr.split("\n")[0].count("片段") and "第1个镜头[" in pr and pr.rstrip().endswith("。")
                    and "不要：无字幕" in pr for pr in prompts)
    lo, _t, hi = native.seg_limits(p)
    seg_len_ok = all(lo <= int(g.get("duration") or 0) <= hi for g in p.get("segments") or []) or len(p.get("segments") or []) == 1
    rnd = random.Random(b["id"])
    rec.update(
        seconds=round(time.time() - t0, 1),
        segments=len(p.get("segments") or []), shots=len(shots), shots_per_segment=_shots_per_seg(p),
        film_seconds=sum(int(g.get("duration") or 0) for g in p.get("segments") or []),
        hard_issues=[f"{i['code']}@{i['where']}" for i in hard],
        review_issues=sorted({i["code"] for i in issues if str(i.get("code", "")).startswith("review_")}),
        prompt_issues=[f"{i['code']}@{i['where']}" for i in prompt_issues],
        a2_complete=round(len(a2) / max(1, len(shots)), 3),
        slop_in_board=craft.slop_hits(board_text),
        slop_in_prompts=craft.slop_hits(" ".join(prompts)),
        prompt_structure_ok=structure, segment_length_ok=seg_len_ok,
        repaired="storyboard" in (p.get("repaired_stages") or []),
        spot_shots=[{k: s.get(k) for k in ("id", "segment", "duration", "shot_size", "movement", "action", "start_state",
                                           "end_state", "intent", "dialogue")} for s in rnd.sample(shots, min(3, len(shots)))],
        spot_prompt=prompts[0] if prompts else "",
    )
    rec["pass"] = (not rec["hard_issues"] and not rec["prompt_issues"] and rec["a2_complete"] == 1.0
                   and not rec["slop_in_prompts"] and structure and seg_len_ok)
    return rec


def render_md(res: dict) -> str:
    out = [f"# V6 文本阶段评测（{res['label']}）", "",
           f"- 时间：{res['at']}；模式：{'离线演示 LLM' if res['offline'] else '真实 LLM ' + res['llm_model']}；规则版本 {res['craft']}",
           f"- 通过 {res['passed']}/{len(res['items'])}", "",
           "| 需求 | 通过 | 片段 | 镜头 | 每段镜头数 | 起止状态完整 | 硬性问题 | 提示词问题 | 分镜空泛词 | 用时 |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["items"]:
        if r.get("error"):
            out.append(f"| {r['id']} | 出错 | | | | | {r['error'][:60]} | | | {r.get('seconds')}s |")
            continue
        out.append(f"| {r['id']} | {'是' if r['pass'] else '否'} | {r['segments']} | {r['shots']} | {r['shots_per_segment']} | "
                   f"{r['a2_complete']:.0%} | {'、'.join(r['hard_issues']) or '无'} | {'、'.join(r['prompt_issues']) or '无'} | "
                   f"{'、'.join(r['slop_in_board']) or '无'} | {r['seconds']}s |")
    out += ["", "## 人工抽查（每条需求 3 个镜头 + 第一个片段的完整提示词）", ""]
    for r in res["items"]:
        if r.get("error"):
            continue
        out += [f"### {r['id']}：{r['brief']}", ""]
        for s in r["spot_shots"]:
            out.append(f"- {s['id']}（{s['segment']}，{s['duration']}s，{s['shot_size']}/{s['movement']}）{s['action']}"
                       f"；起：{s.get('start_state')}；止：{s.get('end_state')}；意图：{s.get('intent') or '—'}")
        out += ["", "```", r["spot_prompt"], "```", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="use the demo LLM (no key, no cost)")
    ap.add_argument("--only", default="", help="comma separated brief ids")
    ap.add_argument("--label", default="")
    a = ap.parse_args(argv)
    if a.offline:
        from app.demo_llm import DemoLLM
        llm.set_backend(DemoLLM())
    elif not settings.llm_key(settings.load()):
        raise SystemExit("没有配置 DashScope / LLM Key：真实评测请在本机运行，或加 --offline")
    pick = [b for b in BRIEFS if not a.only or b["id"] in a.only.split(",")]
    items = [run_one(b, a.offline) for b in pick]
    s = settings.load()
    res = {"label": a.label or ("offline" if a.offline else time.strftime("%Y%m%d-%H%M")), "at": time.strftime("%Y-%m-%d %H:%M"),
           "offline": a.offline, "llm_model": s.get("llm_model"), "craft": craft.CRAFT_VERSION,
           "prompt_rules": craft.PROMPT_RULES_VERSION, "items": items, "passed": sum(1 for r in items if r.get("pass"))}
    OUT.mkdir(parents=True, exist_ok=True)
    base = OUT / f"text_stage_{res['label']}"
    base.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    base.with_suffix(".md").write_text(render_md(res), encoding="utf-8")
    print(f"通过 {res['passed']}/{len(items)}，报告：{base.with_suffix('.md')}")
    return res


if __name__ == "__main__":
    main()
