"""Stage the 15 v4 films independently, then publish v5 in one short transaction.

Default runs an offline rehearsal. --models stages paid annotations only.
--publish imports the staged rows without contacting a model. Never relabel candidates.
"""
import argparse
import json
import logging
import math
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.core import config
from backend.core.db import session
from backend.services import v6line as line, v6harbor

BASE = ROOT.parent / "_run" / "v63_release"
TABLES = [line.Rubric, line.RubricCriterion, line.Annotation, line.HumanReview, line.ReviewItem]


def require(test, reason):
    if not test:
        raise RuntimeError(reason)


def source(s):
    versions = line.versions(s)
    require(versions and versions[0]["version"] == 4, "Expected latest formal version v4")
    samples = list(s.scalars(select(line.DatasetSample).where(line.DatasetSample.version_id == versions[0]["id"])))
    splits = {x.reference_execution_id: x.split for x in samples}
    require(len(splits) == len(samples) == 15, "Expected exactly 15 v4 films")
    return splits


def backup(path):
    if not path.exists():
        with sqlite3.connect((config.DATA_DIR/"ldps.db").as_uri()+"?mode=ro", uri=True) as src, sqlite3.connect(path) as dst:
            src.backup(dst)


def correct_call_count(ann, duration):
    checks = {r["verification"] for r in ann["results"]}
    calls = ann["stage_verdicts"]["calls"]
    return (sum(c["model"] == line.TEXT_MODEL for c in calls) == int("llm:text" in checks)
            and sum(c["model"] == line.OMNI_MODEL for c in calls) ==
            (math.ceil(duration/line.ank.SLICE_S) if "omni:film" in checks else 0))


def stage(folder, eid, paid):
    result = folder / (eid + ".json")
    if result.exists():
        return json.loads(result.read_text("utf8"))
    db = folder / (eid + ".db")
    require(not db.exists(), "Unfinished stage, inspect before retrying " + eid)
    backup(db)
    engine = create_engine("sqlite:///" + db.as_posix())
    with Session(engine) as s:
        require(eid in source(s), "Not a v4 execution")
        e = s.get(line.Execution, eid)
        original = e.updated_at
        require(line.gate(s, e)["ok"], "Source failed gate")
        rb = line.build_rubric(s, s.get(line.Task,e.task_id), "V6.3 重标，保留原版")
        line._set_v6(e, rubric_id=rb.id)
        report = line.label(s, e, "auto" if paid else "off")
        info = line._v6(e)
        ann = s.get(line.Annotation, info["annotation_id"])
        calls = ann.stage_verdicts["calls"]
        errors = [c["error"] for c in calls if c.get("error")]
        review = report.get("review") or {}
        if paid and review.get("fallback_reason"):
            errors.append(review["fallback_reason"])
        if paid and any(r["source"]=="offline" for r in ann.results if r["layer"] == 2):
            errors.append("offline result")
        if paid and not correct_call_count(ann.to_dict(), info["film_facts"]["duration_s"]):
            errors.append("unexpected call count")
        rows = [[rb], list(s.scalars(select(line.RubricCriterion).where(line.RubricCriterion.rubric_id==rb.id))), [ann]]
        for cls in TABLES[3:]:
            rows.append(list(s.scalars(select(cls).where(cls.annotation_id==ann.id))))
        data = dict(id=eid, original=original, v6=info, errors=errors, paid=paid,
                    rows=[[obj.to_dict() for obj in group] for group in rows])
        s.commit()
    engine.dispose()
    result.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
    print(eid, "calls", len(calls), "review", review.get("source"), "errors", errors, flush=True)
    return data


def retry_slices(folder, splits):
    """Recompute only failed slices. Record the attempt allowance before making the requests."""
    require(line.models_on() and line.OMNI_MODEL=="qwen3.8-omni-flash" and line.TEXT_MODEL=="qwen4-max", "Check model configuration")
    usage = folder/"usage.log"
    logger = logging.getLogger("backend.services.llm")
    logger.setLevel(logging.INFO)
    logger.addHandler(logging.FileHandler(usage, encoding="utf8"))
    ledger = folder/"extra-slices.log"
    for eid in splits:
        path = folder/(eid+".json")
        if not path.exists():
            continue
        item = json.loads(path.read_text("utf8"))
        calls = item["rows"][2][-1]["stage_verdicts"]["calls"]
        needed = sum(1 for c in calls if c["model"] == line.OMNI_MODEL and c.get("error"))
        if not needed:
            continue
        previous = ledger.read_text("utf8").splitlines() if ledger.exists() else []
        require(len(previous)+needed <= 3, "Slice retry allowance exhausted")
        require(usage.read_text("utf8").count("model=qwen4-max ") < 29, "Review allowance exhausted")
        (folder/(eid+f".before-slice-{len(previous)}.json")).write_bytes(path.read_bytes())
        with ledger.open("a", encoding="utf8") as f:
            f.write((eid+"\n")*needed)
        with Session(create_engine("sqlite:///"+(folder/(eid+".db")).as_posix())) as s:
            e = s.get(line.Execution,eid)
            old = s.get(line.Annotation,line._v6(e)["annotation_id"])
            result = line.annotate(s,e,reuse=old)
            ann = s.get(line.Annotation,line._v6(e)["annotation_id"])
            item["rows"][2].append(ann.to_dict())
            errors = [c["error"] for c in ann.stage_verdicts["calls"] if c.get("error")]
            if not errors and result["needs_review"]:
                outcome = line.arbitrate(s,e)
                latest = s.get(line.HumanReview,outcome["review_id"])
                item["rows"][3].append(latest.to_dict())
                if outcome["fallback_reason"]:
                    errors.append(outcome["fallback_reason"])
            elif not errors:
                line._set_v6(e,label_status="reviewed",review_kind="无需复核")
            item["rows"][4].extend(r.to_dict() for r in s.scalars(select(line.ReviewItem).where(line.ReviewItem.annotation_id==ann.id)))
            item["v6"] = line._v6(e)
            item["errors"] = errors
            s.commit()
        path.write_text(json.dumps(item,ensure_ascii=False),encoding="utf8")
        print(eid, "slices retried", needed, "errors", errors, flush=True)


def retry_reviews(folder, splits):
    """Only retry invalid adjudications, within the original 15-review allowance."""
    require(line.models_on() and line.TEXT_MODEL == "qwen4-max", "Review model not available")
    require(all((folder/(eid+".json")).exists() for eid in splits), "Finish staging first")
    usage = folder/"usage.log"
    log = logging.getLogger("backend.services.llm")
    log.setLevel(logging.INFO)
    log.addHandler(logging.FileHandler(usage, encoding="utf8"))
    for eid in splits:
        path = folder/(eid+".json")
        item = json.loads(path.read_text("utf8"))
        reviews = item["rows"][3]
        if not reviews or reviews[-1]["overrides"]["source"] != "offline":
            continue
        reason = reviews[-1]["overrides"]["fallback_reason"]
        if reason not in item["errors"]:
            continue
        reply_path = folder/(eid+".review-reply.json")
        backup_path = folder/(eid+".before-review.json")
        if backup_path.exists():
            continue
        backup_path.write_bytes(path.read_bytes())
        with Session(create_engine("sqlite:///"+(folder/(eid+".db")).as_posix())) as s:
            e = s.get(line.Execution,eid)
            if not reply_path.exists():
                require(usage.read_text("utf8").count("model=qwen4-max ") < 29, "Review allowance exhausted")
                a = s.get(line.Annotation,line._v6(e)["annotation_id"])
                rows = line.rubric_rows(s,s.get(line.Rubric,a.rubric_id))
                results = {r["code"]:r for r in a.results}
                summary = line.ank.combine(rows,results)
                summary["review_reasons"] = list(a.review_reasons or [])
                system,user = line.arb.messages(s.get(line.Task,e.task_id).prompt,rows,results,summary)
                reply = line.llm.chat_json(system,user,model=line.TEXT_MODEL)
                reply_path.write_text(json.dumps(reply,ensure_ascii=False),encoding="utf8")
            reply = json.loads(reply_path.read_text("utf8"))
            outcome = line.arbitrate(s,e,saved_reply=reply)
            latest = s.get(line.HumanReview, outcome["review_id"])
            reviews.append(latest.to_dict())
            item["v6"] = line._v6(e)
            item["errors"].remove(reason)
            if outcome["fallback_reason"]:
                item["errors"].append(outcome["fallback_reason"])
            s.commit()
        path.write_text(json.dumps(item,ensure_ascii=False),encoding="utf8")
        print(eid, outcome["source"], item["errors"], flush=True)


def publish(s, folder, paid):
    splits = source(s)
    for eid in splits:
        item = json.loads((folder/(eid+".json")).read_text("utf8"))
        e = s.get(line.Execution, eid)
        require(item["id"]==eid and item["paid"]==paid and item["original"]==e.updated_at, "Execution changed")
        if paid:
            require(correct_call_count(item["rows"][2][-1], item["v6"]["film_facts"]["duration_s"]), "Invalid call count "+eid)
        require(not item["errors"], "Incomplete annotation "+eid)
        for cls, group in zip(TABLES, item["rows"]):
            s.add_all([cls(**row) for row in group])
            s.flush()
        line._set_v6(e, **item["v6"])
    version = line.build_version(s, "V6.3 · 从 v4 原分组重标 15 条，文本与成片按 rubric-video-v2 复核", source_splits=splits)
    require(version["version"]==5 and set(version["included"])==set(splits), "Release membership mismatch")
    view = line.versions(s)[0]
    require(view["rubric_version"]=="rubric-video-v2", "Unexpected rubric")
    files, manifest = v6harbor.export(s,version["version_id"])
    require(manifest["hidden_excluded"]==1 and v6harbor.validate(files)["ok"], "Harbor failed")
    print("v5 checked", len(splits), "hidden", manifest["hidden_excluded"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--models", action="store_true")
    group.add_argument("--publish", action="store_true")
    group.add_argument("--retry-reviews", action="store_true")
    group.add_argument("--retry-slices", action="store_true")
    args = parser.parse_args()
    folder = BASE / ("paid" if args.models or args.publish or args.retry_reviews or args.retry_slices else "offline")
    folder.mkdir(parents=True,exist_ok=True)
    with session() as s:
        splits = source(s)
        if args.publish:
            backup(folder/"before-v5.db")
            publish(s, folder, True)
            return
    if args.retry_slices:
        retry_slices(folder, splits)
        return
    if args.retry_reviews:
        retry_reviews(folder, splits)
        return
    if args.models:
        require(line.models_on() and line.TEXT_MODEL=="qwen4-max" and line.OMNI_MODEL=="qwen3.8-omni-flash", "Check model configuration")
        logger = logging.getLogger("backend.services.llm")
        logger.setLevel(logging.INFO)
        logger.addHandler(logging.FileHandler(folder/"usage.log", encoding="utf8"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(stage, folder, eid, args.models) for eid in splits]
        results = [job.result() for job in jobs]
        require(not any(item["errors"] for item in results), "Inspect failures before publishing")
    if not args.models:
        copy = folder/"rehearsal.db"
        backup(copy)
        with Session(create_engine("sqlite:///"+copy.as_posix())) as s:
            publish(s,folder,False)
            s.rollback()


if __name__=="__main__":
    main()
