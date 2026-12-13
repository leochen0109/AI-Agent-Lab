"""Dependency-free scoring kernel shared by Studio and exported Harbor verifiers."""
from math import fsum, isfinite


def reward_summary(rows, results):
    weights = [float(row["weight"]) for row in rows]
    if any(not isfinite(w) or w < 0 for w in weights) or not sum(weights):
        raise ValueError("Rubric weights must be finite, non-negative and have a positive total")
    hard_fail, terms = [], []
    for row, weight in zip(rows, weights):
        code = row["code"]
        item = results.get(code, {})
        verdict = item.get("verdict")
        if row["type"] == "hard" and verdict != "pass":
            hard_fail.append(code)
        value = float(item.get("score", {"pass": 1, "uncertain": .5}.get(verdict, 0)))
        if not 0 <= value <= 1:
            raise ValueError("Invalid criterion score: " + code)
        terms.append(weight * value)
    reward = 0.0 if hard_fail else fsum(terms) / fsum(weights)
    return {"reward": reward, "score": round(100 * reward, 1), "hard_pass": not hard_fail,
            "hard_fail": hard_fail, "verdict": "fail" if hard_fail else "pass"}


def reviewed_items(results, changes):
    after = {code: dict(item) for code, item in results.items()}
    scores = {"pass": 1.0, "fail": 0.0, "uncertain": 0.5}
    for change in changes:
        code, verdict = change.get("code"), change.get("to")
        if code in after and verdict in scores:
            after[code].update(verdict=verdict, score=scores[verdict], review_reason=change.get("why", ""))
    return after
