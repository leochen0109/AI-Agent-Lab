"""Browser test of the V6 Rev 4 six-page Chinese navigation (产品优化方案 第三章) and the guided demo (S11).
Skipped when web/ is not built or Playwright has no browser. Offline: no model call, no real agent."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pw = pytest.importorskip("playwright.sync_api")
if not (ROOT / "web" / "index.html").exists():
    pytest.skip("UI not built (cd frontend && npm run build)", allow_module_level=True)

NAV = ["总览", "任务与分类", "评分标准", "任务执行", "数据标注", "数据集与交付"]
HIDDEN = ["Agent 版本对比", "改进闭环", "EN"]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    data = tmp_path_factory.mktemp("v6ui")
    env = {**os.environ, "LDPS_DATA_DIR": str(data), "LDPS_OFFLINE": "1", "LDPS_FAST": "1"}
    env["LDPS_VA_PROJECTS_DIR"] = str(data / "projects")
    subprocess.run([sys.executable, "-c", """
import json, os
from pathlib import Path
from backend.core.db import session,init_db
from backend.services import v6line as l
from backend.core import media
init_db()
for pid in ("seed-film","new-film"):
    d = Path(os.environ["LDPS_VA_PROJECTS_DIR"])/pid
    d.mkdir(parents=True)
    media.run(["-f","lavfi","-i","testsrc=size=160x90:duration=2","-pix_fmt","yuv420p",d/"film.mp4"])
    (d/"project.json").write_text(json.dumps(dict(id=pid,brief="竖屏美食广告"+pid,media_mode="real",
        settings={}, output=dict(video="film.mp4",duration=2))),encoding="utf8")
with session() as s:
    item=l.import_project(s,"seed-film")
    l.label(s,s.get(l.Execution,item["execution_id"]),"off")
    for _ in range(4):
        l.build_version(s)
"""], check=True, env=env, cwd=ROOT)
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(port)], cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    import urllib.request
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/api/line/overview", timeout=1)
            break
        except Exception:
            time.sleep(0.25)
    yield base
    p.terminate()


@pytest.fixture(scope="module")
def page(server):
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel=os.getenv("PLAYWRIGHT_CHANNEL") or None)
        except Exception as e:  # browser not installed
            pytest.skip(f"no chromium: {e}")
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        yield pg
        b.close()


def test_sidebar_has_six_chinese_pages_and_no_language_switch(server, page):
    page.goto(server + "/", wait_until="networkidle")
    side = page.get_by_test_id("sidebar")
    text = side.inner_text()
    for n in NAV:
        assert n in text, n
    for n in HIDDEN:
        assert n not in text, n
    assert "设置" in text
    page.wait_for_selector("h1:has-text('后训练闭环总览')")
    assert page.errors == []


def test_each_page_and_its_tabs_render(server, page):
    for path, h1, tabs in [("/tasks/", "任务与分类", ["五步演示流", "视频 Taxonomy"]), ("/rubrics/", "评分标准", ["动态评分标准"]),
                           ("/executions/", "任务执行", ["发起运行", "执行记录"]), ("/labeling/", "数据标注", ["自动标注与复核", "失败归因统计"]),
                           ("/datasets/", "数据集与交付", ["数据集版本", "Harbor 交付演示"])]:
        page.goto(server + path, wait_until="networkidle")
        page.wait_for_selector(f"h1:has-text('{h1}')")
        tab_text = page.get_by_test_id("page-tabs").inner_text()
        for t in tabs:
            assert t in tab_text
    assert page.errors == []


def test_b1_five_steps_and_derive_a_draft(server, page):
    page.goto(server + "/tasks/", wait_until="networkidle")
    for i in range(1, 6):
        page.get_by_test_id(f"line-step-{i}").click()
        page.wait_for_timeout(300)
    page.wait_for_selector('[data-testid="derive-go"]')
    page.get_by_test_id("derive-go").click()
    page.wait_for_selector('[data-testid="derive-result"]', timeout=15000)
    assert page.locator('[data-testid="derive-result"] >> text=主叶子').count() >= 1
    assert page.errors == []


def test_b2_rubric_shows_reasons_and_regenerates(server, page):
    import json
    import urllib.request
    def post(path, body):
        req = urllib.request.Request(server + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    cov = json.loads(urllib.request.urlopen(server + "/api/line/b1/coverage").read())
    drafts = post("/api/line/b1/derive", {"sub": cov["gaps"][0]["id"], "n": 2, "mode": "off"})["drafts"]
    post("/api/line/b1/confirm", {"ids": [d["id"] for d in drafts]})
    page.goto(server + "/rubrics/", wait_until="networkidle")
    page.wait_for_selector('[data-testid="b2-rubric"] >> text=为什么查')
    page.get_by_test_id("b2-regen").click()
    page.wait_for_selector("text=v2", timeout=15000)
    assert page.errors == []


def test_guided_demo_follows_the_new_steps(server, page):
    page.goto(server + "/", wait_until="networkidle")
    page.get_by_test_id("demo-open-sidebar").click()
    page.wait_for_selector('[data-testid="demo-drawer"]')
    assert "后训练闭环总览" in page.get_by_test_id("demo-title").inner_text()
    seen = []
    for _ in range(7):
        page.get_by_test_id("demo-next").click()
        page.wait_for_timeout(500)
        seen.append(page.get_by_test_id("demo-title").inner_text())
    assert seen[0].startswith("B1") and seen[1].startswith("B2") and "Harbor" in seen[-1]
    assert page.url.endswith("/datasets/?tab=harbor")
    assert page.errors == []


def test_video_taxonomy_page_shows_the_sunburst_the_table_and_filters_tasks(server, page):
    """V6.1: 10 domains / 56 leaves (3DCodeFactory structure), the Table S1 numbers, click a domain to see its tasks."""
    page.goto(server + "/taxonomy/", wait_until="networkidle")
    page.wait_for_selector("h1:has-text('视频 Taxonomy')")
    page.wait_for_selector('[data-testid="tax-sunburst"] svg path')
    rows = page.locator('[data-testid^="tax-row-"]')
    assert rows.count() == 10
    assert "3DCodeFactory" in page.get_by_test_id("video-taxonomy").inner_text()
    page.locator('[data-testid="tax-row-D09"] td').first.click()
    page.wait_for_selector('[data-testid="tax-tasks"] >> text=角色')
    page.goto(server + "/tasks/?tab=tree", wait_until="networkidle")
    page.wait_for_selector('[data-testid="video-taxonomy"]')
    assert page.errors == []


# ---------------------------------------------------------------- V6.2 (Spec 11): /tasks/ fixes T1-T7
def test_demo_step_is_in_the_url_and_survives_reload_and_back(server, page):
    page.goto(server + "/tasks/", wait_until="networkidle")
    page.get_by_test_id("line-step-2").click()
    page.wait_for_selector('[data-testid="induce-D01"]')
    assert "step=2" in page.url
    page.reload(wait_until="networkidle")
    page.wait_for_selector('[data-testid="induce-D01"]')                      # T3: reload keeps the step
    page.get_by_test_id("line-step-4").click()
    page.get_by_test_id("cov-dim-D09").click()
    page.wait_for_selector('[data-testid^="cov-D09L"]')                      # T8: a domain expands
    page.go_back()
    page.wait_for_selector('[data-testid="induce-D01"]')
    page.goto(server + "/tasks/?tab=reqs", wait_until="networkidle")
    page.wait_for_selector('[data-testid="b1-flow"]')                        # T9: 需求语料 is step 1 now
    assert page.errors == []


def test_task_list_opens_a_detail_drawer_that_survives_reload(server, page):
    page.goto(server + "/tasks/", wait_until="networkidle")
    page.get_by_role("button", name="任务列表").click()
    page.wait_for_selector('[data-testid="task-table"]')
    assert "tab=tasks" in page.url
    text = page.get_by_test_id("task-list-v6").inner_text()
    assert "[object Object]" not in text and "REAL" not in text and "[需求]" not in text      # T2
    page.get_by_test_id("task-filter-dom").select_option("D09")
    page.wait_for_timeout(200)
    row = page.locator('[data-testid^="task-row-"]').first
    tid = row.get_attribute("data-testid").replace("task-row-", "")
    row.click()
    page.wait_for_selector('[data-testid="task-drawer-title"]')
    assert f"id={tid}" in page.url and "dom=D09" in page.url                  # T1: the drawer has an address
    page.reload(wait_until="networkidle")
    page.wait_for_selector('[data-testid="task-drawer-title"]')
    page.keyboard.press("Escape")
    page.wait_for_selector('[data-testid="task-drawer"]', state="detached")
    assert "id=" not in page.url and "tab=tasks" in page.url
    page.goto(server + f"/tasks/?id={tid}", wait_until="networkidle")         # an old link
    page.wait_for_selector('[data-testid="task-drawer-title"]')
    page.get_by_test_id("task-drawer-close").click()
    page.wait_for_selector('[data-testid="task-list-v6"]')                   # closing stays on the list
    assert page.errors == []


def test_taxonomy_pick_shows_its_tasks_and_opens_the_drawer(server, page):
    page.goto(server + "/tasks/?tab=tree", wait_until="networkidle")
    page.wait_for_selector('[data-testid="tax-sunburst"] svg path')
    page.locator('[data-testid="tax-row-D09"] td').first.click()
    page.wait_for_selector('[data-testid^="tax-task-"]')
    page.wait_for_timeout(300)
    box = page.get_by_test_id("tax-tasks").bounding_box()
    assert 0 <= box["y"] < 900                                                  # T7: the result is on screen
    page.locator('[data-testid^="tax-task-"]').first.click()
    page.wait_for_selector('[data-testid="task-drawer-title"]')
    assert "tab=tree" in page.url and "id=" in page.url
    page.get_by_test_id("task-drawer-close").click()
    page.wait_for_selector('[data-testid="video-taxonomy"]')
    assert page.errors == []


def test_v63_manual_tabs_and_create(server,page):
    page.goto(server+"/labeling/?tab=manual",wait_until="networkidle")
    queue = page.get_by_test_id("label-queue")
    queue.wait_for()
    assert page.get_by_test_id("labeling-tabs").count()==0
    assert len(queue.locator("option").all_text_contents())>=2
    queue.select_option(index=1)
    page.wait_for_url("**/*queue=*")
    page.goto(server+"/labeling/?tab=manual",wait_until="networkidle")
    page.get_by_test_id("label-new-queue").click()
    page.wait_for_function("""() => document.querySelector('[data-testid="label-new-queue-source"]')?.selectedOptions[0]?.text.includes('v4')""")
    with page.expect_response(lambda r:r.url.endswith("/labeling/queues") and r.request.method=="POST") as resp:
        page.get_by_test_id("label-new-queue-create").click()
    assert resp.value.ok
    page.goto(server+"/labeling/?tab=xxx")
    page.get_by_test_id("label-panel").wait_for()


def test_v63_candidate_import_and_all(server,page):
    page.goto(server+"/labeling/",wait_until="networkidle")
    page.get_by_test_id("label-all").click()
    page.get_by_text("没有待标注样本；有 1 条新成片尚未导入").wait_for()
    page.get_by_role("button",name="导入",exact=True).click()
    page.get_by_text("已导入 1 条，待标注").wait_for()
    page.get_by_test_id("label-all").click()
    page.get_by_text("已标注 1 条").wait_for()
    page.get_by_test_id("label-all").click()
    page.get_by_text("没有待标注样本",exact=True).wait_for()
