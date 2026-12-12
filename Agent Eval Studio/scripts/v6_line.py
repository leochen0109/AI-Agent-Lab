"""V6 data line, end to end (产品优化方案 S6 + S9 + S10), reproducible from a cleared database.

    python scripts/v6_line.py                       # offline: rule layer + offline annotator, no model call, $0
    python scripts/v6_line.py --models              # real annotation: qwen4-max (text) + qwen3.8-omni-flash (film slices)
    python scripts/v6_line.py --models --relabel    # label again every v6 run the models have not labelled yet, then a NEW version
    python scripts/v6_line.py --exclude 20261212-xxxx-xxxx:原因   # keep a film out of new formal versions (old versions unchanged)
    python scripts/v6_line.py --models --retag      # V6.1: tag everything with the video taxonomy (qwen4-max), compare rubrics,
                                                    # regenerate the conflicting ones and label those films again
    python scripts/v6_line.py --import 20261212-xxxx-xxxx [--import ...]   # add more real films (Video Agent project ids)

Steps: tag the request corpus (tax-v6) -> import the real films as formal tasks (label status: pending) -> add the demo
samples (labelled 演示数据) -> three-layer funnel + AI review -> a new formal dataset version (gate) -> Harbor export and
validation. Versions are only ever added; old ones stay as they are.
Run it while the Studio server is stopped, or use the same steps from the pages (数据标注 / 数据集与交付).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DEFAULT_FILMS = ["20261212-011926-aaf3", "20261212-015212-7502"]     # 大梁年间, 巷子深处 (real native films, 2026-12-12)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", action="store_true", help="call qwen4-max and qwen3.8-omni-flash (needs the DashScope key)")
    ap.add_argument("--relabel", action="store_true", help="label every v6 run again and build a new version")
    ap.add_argument("--import", dest="imports", action="append", default=[], help="Video Agent project id of a finished film")
    ap.add_argument("--no-demo", action="store_true", help="do not add the demo samples")
    ap.add_argument("--exclude", action="append", default=[], help="PROJECT_ID[:原因] kept out of new formal dataset versions")
    ap.add_argument("--force-relabel", action="store_true", help="with --relabel: also label again runs the models already labelled")
    ap.add_argument("--retag", action="store_true", help="tag requests and tasks with tax-video-v1 and compare every rubric with it")
    ap.add_argument("--titles", action="store_true", help="only refresh the film titles of imported runs, then stop")
    a = ap.parse_args(argv)
    if not a.models:
        os.environ["LDPS_OFFLINE"] = "1"
    from sqlalchemy import select
    from backend.core.db import init_db, session
    from backend.models import Execution
    from backend.services import v6harbor, v6line as L
    init_db()
    mode = "auto" if a.models else "off"
    if a.titles:
        init_db()
        with session() as s:
            print("更新片名：", L.refresh_titles(s), "个")
        return
    if a.models and not L.models_on("auto"):
        raise SystemExit("没有可用的 DashScope Key（或处于离线模式）：去掉 --models 走离线，或先配置 Key")
    with session() as s:
        print("打标：", L.tag_all(s, mode if a.retag else "off")["needs_review"], "条待确认")
    with session() as s:
        for pid in (a.imports or DEFAULT_FILMS):
            try:
                r = L.import_project(s, pid)
                print("导入", pid, "→", r["execution_id"], "（已存在）" if r.get("existing") else "")
            except FileNotFoundError:
                print("找不到视频 Agent 项目", pid)
        if not a.no_demo:
            print("演示样本：", len(L.create_demo_samples(s)["created"]), "条新建")
    if a.retag:
        with session() as s:
            r = L.retag_all(s, mode)
            print(f"视频 Taxonomy 打标：需求 {r['requests']} 条（模型 {r['requests_by_model']}），任务 {r['tasks']} 个（模型 {r['tasks_by_model']}），"
                  f"待确认 {r['needs_review']}，更新片名 {r['titles']} 个")
        with session() as s:
            r = L.reconcile(s)
            print(f"评分标准对照：保留 {r['kept']} 个，按新分类重新生成 {len(r['rebuilt'])} 个，需要重新标注 {r['relabel']} 条")
            for x in r["rebuilt"]:
                print(f"  重新生成 {x['task']}：{x['kind']}，{x['reason']}" + (f"（重新标注 {len(x['relabel'])} 条）" if x["relabel"] else ""))
    for item in a.exclude:
        pid, _, why = item.partition(":")
        with session() as s:
            r = L.exclude_project(s, pid.strip(), why.strip() or "人工排除")
            print("排除", r["project_id"], "：", r["reason"], f"（{len(r['executions'])} 条执行）")
    with session() as s:
        # 2026-12-12: --relabel skips runs the models already labelled (a full pass over 17 films takes over an hour)
        ids = [e.id for e in s.scalars(select(Execution).where(Execution.context == L.CONTEXT))
               if L._v6(e).get("label_status") in (None, "pending")
               or (a.relabel and (a.force_relabel or not (a.models and L.model_labelled(s, e))))]
    if (a.exclude or a.retag) and not ids:
        ids = ["-"]                                    # an exclusion alone still makes a new formal version
    for i in [x for x in ids if x != "-"]:
        with session() as s:
            e = s.get(Execution, i)
            r = L.label(s, e, mode)
            fin = (r["review"] or {}).get("final_verdict") or r["annotation"]["verdict"]
            print(f"标注 {L._v6(e).get('title')}: 加权分 {r['annotation']['score']} → {fin}"
                  + (f"（AI 复核：{r['review']['decision']}）" if r["review"] else "") + ("" if r["annotation"]["models"] else "［离线］"))
    if ids:
        with session() as s:
            b = L.build_version(s)
            print("数据集：", f"v{b['version']} 入集 {len(b['included'])} 条，挡住 {len(b['blocked'])} 条" if b.get("created") else b.get("reason"))
    with session() as s:
        st = v6harbor.four_steps(s)
        if st.get("ready"):
            v = st["steps"][1]["validation"]
            print("Harbor：", "校验通过" if v["ok"] else "校验未通过", f"{v['tasks']} 个任务包，隐藏样本 {v['hidden_excluded']} 条不导出")
        print(json.dumps({k: L.overview(s)[k] for k in ("tasks", "runs", "labels")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
