"""spec v5.2 E52-3: a benchmark comparison as a stakeholder report (Markdown or self-contained HTML).

Built only from aggregates: run metrics, the stage matrix, failure counts and the judge calibration summary. No task
title, prompt or output is ever written, so hidden samples cannot leak through the report."""
from __future__ import annotations

import html
import time

from sqlalchemy.orm import Session

from ..core.versions import PLATFORM_VERSION
from ..models import Dataset, DatasetVersion
from . import analysis
from .benchmark import compare

FORMATS = ("md", "html")

TEXT = {
    "en": {
        "title": "Agent Evaluation Report", "generated": "Generated", "platform": "Platform version",
        "datasets": "Datasets", "summary": "Executive summary", "version": "Version", "run": "Run", "source": "Source",
        "success": "Success rate", "quality": "Avg quality", "clean": "Clean shots", "unknown": "Unknown refs",
        "edits": "Edit consistency", "failed": "Tasks with errors", "stages": "Stage-by-stage pass rate",
        "stage": "Stage", "stage_note": "Hard-rule pass rate per workflow stage; oldest release on the left. "
                                         "First-failure counts in brackets.",
        "failures": "Top failure categories", "first": "First failing stage", "none": "none",
        "calibration": "AI vs human judge calibration", "reviews": "Human-verified real reviews",
        "agreement": "Verdict agreement", "fp": "False positives (AI too lenient)", "fn": "False negatives (AI too strict)",
        "target": "Target", "status": "Status", "meets": "meets the target", "below": "below the target",
        "inconclusive": "not conclusive yet (needs {n} reviews)", "disagree": "Stages people overrode most",
        "tier": {"release": "release", "regression": "regression"}, "frozen": "frozen", "published": "published",
        "draft": "draft", "samples": "samples", "masked": "Hidden test samples are counted, never shown.",
        "boundary": "Scores cover the agent's workflow (script, anchors, storyboard, prompts, tool calls, edits), "
                    "not the aesthetics of the video model.",
    },
    "zh": {
        "title": "Agent 评测报告", "generated": "生成时间", "platform": "平台版本", "datasets": "数据集",
        "summary": "核心结论", "version": "版本", "run": "运行", "source": "来源", "success": "成功率",
        "quality": "平均质量", "clean": "干净镜头", "unknown": "未知引用", "edits": "修改一致性", "failed": "出错任务",
        "stages": "分阶段通过率", "stage": "阶段", "stage_note": "各工作流阶段硬规则通过率，最早的版本在左；括号内为最早失败次数。",
        "failures": "主要失败类别", "first": "首个失败阶段", "none": "无",
        "calibration": "AI 与人工评审校准", "reviews": "人工复核的真实样本数", "agreement": "结论一致率",
        "fp": "误判通过（AI 偏宽）", "fn": "误判失败（AI 偏严）", "target": "目标", "status": "状态",
        "meets": "达到目标", "below": "低于目标", "inconclusive": "样本不足，暂无结论（需要 {n} 条）",
        "disagree": "人工最常推翻的阶段", "tier": {"release": "发布级", "regression": "回归集"}, "frozen": "已冻结",
        "published": "已发布", "draft": "草稿", "samples": "样本", "masked": "隐藏测试样本只计数，从不展示内容。",
        "boundary": "分数评价的是 Agent 的工作流（剧本、锚点、分镜、提示词、工具调用、修改），不评价视频模型的画面美感。",
    },
}
STAGE_ZH = {"Intake": "需求理解", "Script": "剧本", "Anchors": "锚点", "Storyboard": "分镜", "Prompts": "提示词",
            "Tool Calls": "工具调用", "Edit Consistency": "修改一致性", "Assembly": "成片装配", "Semantic": "语义",
            "Tool Usage": "工具执行", "Unclassified": "未分类", "Needs review": "待复核", "Intent Understanding": "意图理解",
            "Planning": "任务规划", "Execution": "执行", "Quality": "质量", "Constraint Violation": "约束违反",
            "Delivery": "交付"}                                # same words as the UI (frontend/src/lib/zh.ts)


def _pct(v, digits: int = 0) -> str:
    return "–" if v is None else f"{v * 100:.{digits}f}%"


def build(s: Session, ids: list[str], lang: str = "en") -> dict:
    """The report's content as plain values, shared by both renderers."""
    lang = lang if lang in TEXT else "en"
    c = compare(s, ids)                               # chronological columns, hidden titles already masked
    if not c["runs"]:
        raise ValueError("none of these benchmark runs exist")
    name = (lambda x: STAGE_ZH.get(x, x)) if lang == "zh" else (lambda x: x)
    dsets = []
    for dvid in dict.fromkeys(r["dataset_version_id"] for r in c["runs"]):
        dv = s.get(DatasetVersion, dvid)
        ds = s.get(Dataset, dv.dataset_id) if dv else None
        if dv:
            dsets.append({"name": ds.name if ds else "?", "version": dv.version, "tier": (ds.dataset_tier if ds else "") or "release",
                          "status": dv.status, "samples": dv.sample_count})
    runs = []
    for r, label in zip(c["runs"], c["labels"]):
        m, wf = r.get("metrics") or {}, (r.get("metrics") or {}).get("workflow") or {}
        srcs = sorted((r.get("execution_source_summary") or {}).get("sources") or {})
        runs.append({"label": label, "name": r["name"], "source": "+".join(srcs) or "–",
                     "success": _pct(m.get("success_rate"), 1), "quality": "–" if m.get("avg_quality") is None else f"{m['avg_quality']:.3f}",
                     "clean": f"{wf['shots_clean']}/{wf['shots']} ({_pct(wf.get('shots_clean_rate'))})" if wf.get("shots") else "–",
                     "unknown": str(wf["unknown_refs"]) if "unknown_refs" in wf else "–",
                     "edits": f"{wf.get('edits_passed', 0)}/{wf['edits']}" if wf.get("edits") else "–",
                     "failed": str(len(m.get("failed_tasks") or [])),
                     "failures": sorted((m.get("failure_categories") or {}).items(), key=lambda kv: -kv[1])[:5],
                     "first": sorted((wf.get("first_failing_stage") or {}).items(), key=lambda kv: -kv[1])[:3]})
    matrix = [{"stage": name(row["name"] or row["stage"]),
               "cells": [(_pct(row["rates"].get(l)) + (f" ({row['first_fail'][l]})" if row["first_fail"].get(l) else ""),
                          row["rates"].get(l)) for l in c["labels"]]} for row in c["stage_matrix"]]
    ag = analysis.agreement(s)
    from .. import domains
    pack = domains.get(None)
    disp = lambda sid: name(pack.stage_name(sid)) if sid in pack.stage_ids() else sid
    return {"lang": lang, "t": TEXT[lang], "name": name, "generated": time.strftime("%Y-%m-%d %H:%M"),
            "platform": PLATFORM_VERSION, "datasets": dsets, "labels": c["labels"], "runs": runs, "matrix": matrix,
            "calibration": ag["summary"], "target": ag["target"], "min_samples": ag["min_samples"],
            "stage_disagreements": [{"stage": disp(x["stage"]), "count": x["count"]} for x in ag["stage_disagreements"]]}


def _calibration_rows(d: dict) -> list[tuple[str, str]]:
    t, cal = d["t"], d["calibration"]
    status = (t["meets"] if cal["meets_target"] else t["below"]) if cal["conclusive"] \
        else t["inconclusive"].format(n=d["min_samples"])
    return [(t["reviews"], str(cal["real_n"])), (t["agreement"], _pct(cal["real_agreement"], 1)),
            (t["fp"], str(cal["real_fp"])), (t["fn"], str(cal["real_fn"])),
            (t["target"], f"≥ {_pct(d['target'])} · n ≥ {d['min_samples']}"), (t["status"], status)]


def _dataset_line(d: dict, x: dict) -> str:
    t = d["t"]
    return (f"{x['name']} v{x['version']} · {t['tier'].get(x['tier'], x['tier'])} · {t.get(x['status'], x['status'])} · "
            f"{x['samples']} {t['samples']}")


def markdown(d: dict) -> str:
    t, out = d["t"], []
    cell = lambda v: str(v).replace("|", "\\|")
    out += [f"# {t['title']}", "", f"- {t['generated']}: {d['generated']}", f"- {t['platform']}: {d['platform']}"]
    out += [f"- {t['datasets']}: " + "; ".join(_dataset_line(d, x) for x in d["datasets"]), f"- {t['masked']}", "",
            f"> {t['boundary']}", "", f"## {t['summary']}", ""]
    cols = ["version", "source", "success", "quality", "clean", "unknown", "edits", "failed"]
    out += ["| " + " | ".join(t[k] for k in cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(cell(r["label"] if k == "version" else r[k]) for k in cols) + " |" for r in d["runs"]]
    if d["matrix"]:
        out += ["", f"## {t['stages']}", "", t["stage_note"], "",
                "| " + t["stage"] + " | " + " | ".join(cell(l) for l in d["labels"]) + " |", "|---|" + "---:|" * len(d["labels"])]
        out += ["| " + cell(row["stage"]) + " | " + " | ".join(v for v, _ in row["cells"]) + " |" for row in d["matrix"]]
    out += ["", f"## {t['failures']}", ""]
    for r in d["runs"]:
        fails = ", ".join(f"{d['name'](k)} {v}" for k, v in r["failures"]) or t["none"]
        first = ", ".join(f"{d['name'](k)} {v}" for k, v in r["first"]) or t["none"]
        out.append(f"- {r['label']}: {fails} · {t['first']}: {first}")
    out += ["", f"## {t['calibration']}", "", f"| | |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in _calibration_rows(d)]
    if d["stage_disagreements"]:
        out += ["", f"{t['disagree']}: " + ", ".join(f"{x['stage']} {x['count']}" for x in d["stage_disagreements"])]
    return "\n".join(out) + "\n"


def _tone(v) -> str:
    return "na" if v is None else "good" if v >= 0.9999 else "warn" if v >= 0.7 else "bad"


CSS = """
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;color:#1d2330;
margin:32px auto;max-width:1080px;padding:0 20px}h1{font-size:24px;margin:0 0 6px}h2{font-size:16px;margin:28px 0 8px;
border-bottom:1px solid #e3e6eb;padding-bottom:4px}.meta{color:#5b6472;font-size:12.5px}.note{background:#f4f6fa;
border-left:3px solid #3d6bff;padding:8px 12px;font-size:12.5px;color:#3b4350}table{border-collapse:collapse;width:100%;
font-size:13px}th,td{border:1px solid #e3e6eb;padding:6px 9px;text-align:left}th{background:#f7f8fa;font-weight:600}
td.n{text-align:right;font-variant-numeric:tabular-nums}td.stage{white-space:nowrap}.good{background:#e7f6ea;color:#0a7d1f;
font-weight:600}.warn{background:#fff4dc;color:#9a6400;font-weight:600}.bad{background:#fdeceb;color:#c62f30;font-weight:600}
.na{color:#8a93a0}ul{padding-left:18px}@media print{body{margin:0;max-width:none}h2{break-after:avoid}table{break-inside:avoid}}
"""


def html_page(d: dict) -> str:
    t, e = d["t"], html.escape
    p = [f'<!DOCTYPE html><html lang="{"zh-CN" if d["lang"] == "zh" else "en"}"><head><meta charset="utf-8">',
         f"<title>{e(t['title'])}</title><style>{CSS}</style></head><body>", f"<h1>{e(t['title'])}</h1>",
         f'<div class="meta">{e(t["generated"])}: {e(d["generated"])} · {e(t["platform"])}: {e(d["platform"])}</div>',
         f'<div class="meta">{e(t["datasets"])}: {e("; ".join(_dataset_line(d, x) for x in d["datasets"]))}</div>',
         f'<div class="meta">{e(t["masked"])}</div>', f'<p class="note">{e(t["boundary"])}</p>',
         f"<h2>{e(t['summary'])}</h2><table><tr>"]
    cols = ["version", "source", "success", "quality", "clean", "unknown", "edits", "failed"]
    p.append("".join(f"<th>{e(t[k])}</th>" for k in cols) + "</tr>")
    for r in d["runs"]:
        cls = lambda k: "" if k in ("version", "source") else ' class="n"'
        p.append("<tr>" + "".join(f"<td{cls(k)}>{e(r['label'] if k == 'version' else r[k])}</td>" for k in cols) + "</tr>")
    p.append("</table>")
    if d["matrix"]:
        p += [f"<h2>{e(t['stages'])}</h2>", f'<div class="meta">{e(t["stage_note"])}</div>',
              f"<table><tr><th>{e(t['stage'])}</th>" + "".join(f"<th>{e(l)}</th>" for l in d["labels"]) + "</tr>"]
        for row in d["matrix"]:
            p.append(f'<tr><td class="stage">{e(row["stage"])}</td>'
                     + "".join(f'<td class="n {_tone(v)}">{e(txt)}</td>' for txt, v in row["cells"]) + "</tr>")
        p.append("</table>")
    p.append(f"<h2>{e(t['failures'])}</h2><ul>")
    for r in d["runs"]:
        fails = ", ".join(f"{d['name'](k)} {v}" for k, v in r["failures"]) or t["none"]
        first = ", ".join(f"{d['name'](k)} {v}" for k, v in r["first"]) or t["none"]
        p.append(f"<li><b>{e(r['label'])}</b>: {e(fails)} · {e(t['first'])}: {e(first)}</li>")
    p.append(f"</ul><h2>{e(t['calibration'])}</h2><table>")
    p += [f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in _calibration_rows(d)]
    p.append("</table>")
    if d["stage_disagreements"]:
        p.append(f'<p class="meta">{e(t["disagree"])}: '
                 + e(", ".join(f"{x['stage']} {x['count']}" for x in d["stage_disagreements"])) + "</p>")
    p.append("</body></html>")
    return "\n".join(p)


def render(s: Session, ids: list[str], fmt: str = "md", lang: str = "en") -> tuple[str, str, str]:
    """(body, media type, file name). Raises ValueError for a bad request."""
    if not ids:
        raise ValueError("ids is required: one or more benchmark run ids")
    if fmt not in FORMATS:
        raise ValueError("format must be md or html")
    d = build(s, ids, lang)
    stamp = time.strftime("%Y%m%d")
    if fmt == "html":
        return html_page(d), "text/html; charset=utf-8", f"eval_report_{stamp}.html"
    return markdown(d), "text/markdown; charset=utf-8", f"eval_report_{stamp}.md"
