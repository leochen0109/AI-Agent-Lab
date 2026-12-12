"""review_arbiter Skill (B3): AI review of the samples the funnel could not settle (Demo stage; a data team later)."""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_VERSION = "review-arbiter-skill-v6.3"
REVIEWER = "AI 复核 · review_arbiter"


def skill_text() -> str:
    return (HERE / "SKILL.md").read_text(encoding="utf-8")


def messages(task_text: str, rows: list[dict], results: dict, summary: dict) -> tuple[str, str]:
    system = "你是后训练数据团队的复核仲裁员。严格按下面的 Skill 复核一条标注。\n\n" + skill_text()
    lines = []
    for r in rows:
        x = results.get(r["code"]) or {}
        lines.append(f"- {r['code']}（{r['type']}，权重 {r['weight']}，{r['verification']}）{r['description']}："
                     f"{x.get('verdict')}，置信度 {x.get('confidence')}，来源 {x.get('source')}，理由：{x.get('reason')}，证据：{x.get('evidence')}")
    user = (f"任务：{task_text[:300]}\n\n标注结果：加权分 {summary['score']}，硬性项{'全部通过' if summary['hard_pass'] else '未通过：' + '、'.join(summary['hard_fail'])}，"
            f"初判 {summary['verdict']}。\n进入复核的原因：{'；'.join(summary['review_reasons'])}\n\n逐项标注：\n" + "\n".join(lines))
    user += ("\n请只返回一份整片裁决 JSON 对象，不要返回逐条原因数组。顶层必须同时包含 decision"
             "（accept 或 overturn）、final_verdict（pass 或 fail）、changes（数组）、reason 和 confidence。"
             "即使维持初判也要输出 final_verdict，逐条理由写到 reason 中。"
             '\n返回格式示例（字段值按实际证据填写）：{"decision":"accept","final_verdict":"fail",'
             '"changes":[],"reason":"S01 的证据支持原判。","confidence":0.8}')
    return system, user


def offline(rows: list[dict], results: dict, summary: dict) -> dict:
    """Rule-based arbitration when no model is reachable. Marked as such in the reason."""
    changes = []
    rule_fail = {c for c, x in results.items() if x["layer"] == 1 and x["verdict"] == "fail"}
    for c, x in results.items():
        if x["layer"] == 2 and x["verdict"] == "pass" and (
                ("H-AUDIO" in rule_fail and c.endswith(("LIPS", "VO"))) or ("H-PLAY" in rule_fail and c.endswith(("LOOK", "FACE", "SPACE")))):
            changes.append({"code": c, "from": "pass", "to": "fail", "why": f"规则测到的文件事实（{'、'.join(sorted(rule_fail))}）优先于模型结论"})
        elif x["confidence"] < 0.7 and x["verdict"] != "uncertain" and not x.get("evidence"):
            changes.append({"code": c, "from": x["verdict"], "to": "uncertain", "why": "置信度低且没有镜头号或时间戳证据，按 0.5 计分"})
    weight = {r["code"]: r["weight"] for r in rows}
    total = sum(weight.values()) or 100
    after = {c: dict(x) for c, x in results.items()}
    for ch in changes:
        after[ch["code"]]["verdict"] = ch["to"]
        after[ch["code"]]["score"] = {"pass": 1.0, "fail": 0.0}.get(ch["to"], 0.5)
    score = sum(weight[c] * after[c]["score"] for c in after if c in weight) * 100 / total
    final = "fail" if summary["hard_fail"] else ("pass" if score >= 70 else "fail")
    kept = len(changes) == 0
    open_items = [c for c, x in after.items() if x["verdict"] == "uncertain"]
    reason = ("离线仲裁（未调用模型）："
              + (f"维持初判 {summary['verdict']}，" if kept else f"改判 {len(changes)} 项，")
              + f"复核后加权分 {score:.1f}；"
              + (f"硬性项 {'、'.join(summary['hard_fail'])} 未通过，样本判为 fail。" if summary["hard_fail"] else "硬性项全部通过。")
              + (f"仍待模型或人工确认的项：{'、'.join(open_items)}。" if open_items else ""))
    return {"decision": "accept" if kept and final == summary["verdict"] else "overturn", "final_verdict": final,
            "changes": changes, "reason": reason, "confidence": 0.6, "score": round(score, 1), "source": "offline"}
