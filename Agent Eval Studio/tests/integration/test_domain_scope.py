"""Domain-scoped Overview KPIs and dataset names on the runs list (offline, $0)."""
from sqlalchemy import func, select

from backend.core.db import session
from backend.core.ids import new_id
from backend.models import Annotation, Dataset, DatasetVersion, Execution, ReviewItem, Task
from backend.services import coding
from tests.helpers import bench, make_tasks, make_version


def _open_reviews(s, domain):
    return s.scalar(select(func.count()).select_from(ReviewItem).join(Execution, Execution.id == ReviewItem.execution_id)
                    .join(Task, Task.id == Execution.task_id).where(ReviewItem.status == "open", Task.domain_id == domain))


def _active(s, domain):
    return s.scalar(select(func.count()).select_from(DatasetVersion).join(Dataset, Dataset.id == DatasetVersion.dataset_id)
                    .where(DatasetVersion.status.in_(["published", "frozen"]), Dataset.domain_id == domain))


def test_pending_reviews_and_active_versions_follow_the_domain(client):
    with session() as s:
        coding.import_fixtures(s)
    vid = make_version("domain-scope-video", make_tasks("Generate a 5-second 16:9 video of a lantern festival, domain scope."))
    bench(vid, "av_v2")
    with session() as s:                                  # one more open item on a video run, none on coding
        eid, aid = s.execute(select(Annotation.execution_id, Annotation.id).join(Execution, Execution.id == Annotation.execution_id)
                             .join(Task, Task.id == Execution.task_id).where(Task.domain_id == "video_agent")).first()
        s.add(ReviewItem(id=new_id("rev"), execution_id=eid, annotation_id=aid, reasons=["spot_check"], priority=3))
    with session() as s:
        video, code = _open_reviews(s, "video_agent"), _open_reviews(s, "coding_agent")
        av, ac = _active(s, "video_agent"), _active(s, "coding_agent")
        total_open = s.scalar(select(func.count()).select_from(ReviewItem).where(ReviewItem.status == "open"))
        total_active = s.scalar(select(func.count()).select_from(DatasetVersion).where(DatasetVersion.status.in_(["published", "frozen"])))
    assert video >= 1 and ac >= 1
    c = client.get("/api/overview", params={"domain_id": "coding_agent"}).json()["kpi"]
    v = client.get("/api/overview", params={"domain_id": "video_agent"}).json()["kpi"]
    a = client.get("/api/overview").json()["kpi"]
    assert (c["pending_reviews"], c["active_dataset_versions"]) == (code, ac)
    assert (v["pending_reviews"], v["active_dataset_versions"]) == (video, av)
    assert (a["pending_reviews"], a["active_dataset_versions"]) == (total_open, total_active)   # no domain: everything
    assert c["pending_reviews"] < v["pending_reviews"] and c["active_dataset_versions"] < a["active_dataset_versions"]


def test_benchmark_list_names_the_dataset_without_a_doubled_version(client):
    vid = make_version("Scope Release Suite v1", make_tasks("Generate a 4-second 1:1 video of a paper crane, dataset name."))
    rid = bench(vid, "av_v2")
    vid2 = make_version("scope-plain-name", make_tasks("Generate a 4-second 9:16 video of a koi pond, dataset name."))
    rid2 = bench(vid2, "av_v2")
    rows = {r["id"]: r for r in client.get("/api/benchmarks").json()}
    assert rows[rid]["dataset"] == "Scope Release Suite v1" and rows[rid2]["dataset"] == "scope-plain-name v1"
    assert all(" v1 v1" not in r["dataset"] for r in rows.values())
    assert all(k in rows[rid] for k in ("id", "label", "agent_key", "released_at", "dataset_version_id", "metrics"))
