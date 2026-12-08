"""Browser smoke test of the built UI (skipped when web/ is not built or Playwright has no browser).

Starts the real server on a free port, opens every page, checks there are no console errors, runs the Playground
demo, and walks the v2 entry points (spec v2 U4, U8, U10, hidden review) from the UI. The "real" agent is
tests/fake_wanjing.py, so nothing costs anything."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.core.db import session
from backend.models import AgentVersion, DatasetSample, Execution, Task
from backend.services import annotation, dataset as dssvc, execution
from tests.fake_wanjing import FakeWanjing
from tests.helpers import bench, make_tasks, make_version

ROOT = Path(__file__).resolve().parents[2]
pw = pytest.importorskip("playwright.sync_api")
if not (ROOT / "web" / "index.html").exists():
    pytest.skip("UI not built (cd frontend && npm run build)", allow_module_level=True)

PAGES = ["/", "/playground/", "/requirements/", "/tasks/", "/taxonomy/", "/rubrics/", "/executions/", "/reviews/",
         "/datasets/", "/benchmarks/", "/failures/", "/improvements/", "/workflow/", "/labeling/", "/models/", "/settings/"]


@pytest.fixture(scope="module")
def fake_agent(clip_factory):
    f = FakeWanjing(clip_factory(10, 320, 180, True)).start()
    f.polls_to_finish = None          # a real run goes on until somebody cancels it
    yield f
    f.stop()


@pytest.fixture(scope="module")
def server(fake_agent):
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    env = {**os.environ, "VIDEO_AGENT_URL": fake_agent.url, "LDPS_REAL_POLL_S": "0.2",
           "LDPS_VIDEO_AGENT_DIR": str(ROOT / "tests" / "fixtures" / "agent")}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(port)], cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import urllib.request
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    yield f"http://127.0.0.1:{port}"
    p.terminate()


@pytest.fixture(scope="module")
def page(server):
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # browser not installed
            pytest.skip(f"no chromium: {e}")
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        # the UI defaults to Chinese since 2026-12-08; these tests read English unless they switch on purpose
        pg.add_init_script("try { if (!localStorage.getItem('ldps-lang')) localStorage.setItem('ldps-lang', 'en'); } catch (e) {}")
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept())      # "this costs money" confirmations
        pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
        yield pg
        b.close()


def test_all_pages_render(server, page):
    for path in PAGES:
        page.goto(server + path, wait_until="networkidle")
        page.wait_for_selector("h1")
    assert page.errors == []


def test_playground_demo_from_ui(server, page):
    page.goto(server + "/playground/", wait_until="networkidle")
    page.get_by_role("button", name="Film demo").click()          # v3 opens in workflow mode; the film demo is one click
    page.get_by_role("button", name="Beach demo").click()
    page.get_by_role("button", name="Run evaluation").click()
    page.wait_for_selector("#stage-7", timeout=90_000)
    assert page.locator("text=Constraint Violation").count() >= 1
    assert page.locator("text=PASS").count() >= 1


def test_playground_workflow_mode_and_coding_domain_from_ui(server, page):
    """spec v3 §10.2: workflow mode with mock agents by default, and a second domain, offline."""
    page.goto(server + "/playground/", wait_until="networkidle")
    page.get_by_role("button", name="Run evaluation").click()
    page.wait_for_selector("#stage-7", timeout=90_000)
    assert page.locator("text=Storyboard").count() + page.locator("text=Intake").count() >= 1
    page.goto(server + "/playground/", wait_until="networkidle")
    page.get_by_label("Domain").select_option("coding_agent")
    page.get_by_role("button", name="Run evaluation").click()
    page.wait_for_selector("#stage-7", timeout=90_000)
    assert page.locator("text=CODE-V2").count() >= 1
    page.goto(server + "/benchmarks/?domain=coding_agent", wait_until="networkidle")
    assert page.get_by_test_id("bench-domain").input_value() == "coding_agent"
    assert page.errors == []


def test_language_switch(server, page):
    page.goto(server + "/", wait_until="networkidle")
    page.evaluate("localStorage.setItem('ldps-lang', 'en')")
    page.reload(wait_until="networkidle")
    page.wait_for_selector("h1:has-text('Overview')")
    page.locator("button", has_text="中文").click()
    page.wait_for_selector("h1:has-text('总览')")
    assert page.locator("text=数据打标").count() >= 1      # grouped navigation, plain Chinese labels
    page.goto(server + "/benchmarks/", wait_until="networkidle")      # the choice is remembered across pages
    page.wait_for_selector("h1:has-text('基准对比')")
    page.locator("button", has_text="EN").first.click()
    page.wait_for_selector("h1:has-text('Benchmark Comparison')")
    assert page.errors == []


# ------------------------------------------------------------------ v2
@pytest.fixture()
def ui(server, page):
    """The page in English, with a clean error list; every v2 test must end without console errors."""
    page.goto(server + "/", wait_until="networkidle")
    page.evaluate("localStorage.setItem('ldps-lang', 'en')")
    page.errors.clear()
    yield page
    assert page.errors == []


def mock_run(task_id: str, agent_version_id: str = "av_v2") -> str:
    with session() as s:
        exe = execution.execute(s, s.get(Task, task_id), s.get(AgentVersion, agent_version_id), context="manual")
        annotation.evaluate(s, exe)
        return exe.id


def test_requirement_draft_edit_confirm_publish(server, ui):
    ui.goto(server + "/requirements/", wait_until="networkidle")
    text = "Make a 7-second 16:9 video of a violet kite over a quarry"
    ui.locator("textarea").first.fill(text)
    ui.get_by_role("button", name="Save as draft").click()
    editor = ui.get_by_test_id("requirement-editor")
    editor.get_by_label("Setting").fill("quarry at dawn")
    editor.get_by_role("button", name="Save changes").click()
    ui.wait_for_selector("text=Draft saved.")
    editor.get_by_role("button", name="Confirm").click()
    ui.wait_for_selector("[data-testid=generated-tasks]")
    row = ui.locator("tr", has_text=text)
    row.get_by_role("button", name="Publish").click()
    row.get_by_role("button", name="Generate with model").click()       # no key in tests: templates, and it says so
    ui.wait_for_selector("text=used the fixed templates instead")


def test_rubric_regenerate_from_ui(server, ui):
    tid = make_tasks("Generate a 6-second 16:9 video of a copper teapot on a windowsill")[0]
    ui.goto(f"{server}/rubrics/?task={tid}", wait_until="networkidle")
    ui.get_by_role("button", name="Regenerate from template").click()
    ui.wait_for_selector("text=Rubric v2")
    ui.locator("tbody tr:has(input[type=number])").first.locator("input[type=number]").fill("40")   # rows grouped by stage
    ui.get_by_role("button", name="Save as v3").click()
    ui.wait_for_selector("text=This draft is not used for scoring until it is approved.")


def test_execution_reevaluate_and_step_artifacts(server, ui):
    eid = mock_run(make_tasks("Generate a 6-second 16:9 video of a heron standing in shallow water")[0])
    ui.goto(f"{server}/executions/?id={eid}", wait_until="networkidle")
    ui.locator("ol button", has_text="generate_video").first.click()
    ui.wait_for_selector("[data-testid=step-artifacts] a")
    ui.get_by_role("button", name="Evaluate again").click()
    ui.wait_for_selector("text=is reused, not repeated")


def test_import_wanjing_project_from_ui(server, ui, tmp_path, clip_factory):
    pdir = tmp_path / "p_ui_import"
    (pdir / "out").mkdir(parents=True)
    (pdir / "out" / "final.mp4").write_bytes(Path(clip_factory(10, 320, 180, True)).read_bytes())
    (pdir / "project.json").write_text(json.dumps({
        "id": "p_ui_import", "title": "UI import", "brief": "做一个 10 秒 16:9 的灯塔短片", "created_at": time.time(),
        "updated_at": time.time(), "chat": [], "shots": [], "anchors": [], "settings": {"aspect": "16:9", "target_duration": 10},
        "output": {"video": "out/final.mp4", "duration": 10.0}}), encoding="utf-8")
    ui.goto(server + "/executions/", wait_until="networkidle")
    ui.get_by_role("button", name="Import a 万镜 project").click()
    ui.get_by_placeholder("project folder").fill(str(pdir))
    ui.get_by_role("button", name="Import", exact=True).click()
    ui.wait_for_url("**/executions/?id=*")
    ui.wait_for_selector("text=UI import")


def test_new_version_of_an_existing_dataset(server, ui):
    base_tasks = make_tasks("Generate a 6-second 16:9 video of a baker folding dough")
    extra = make_tasks("Generate a 6-second 16:9 video of a tram crossing a snowy bridge")[0]
    vid = make_version("ui-new-version", base_tasks)
    ui.goto(f"{server}/datasets/?v={vid}", wait_until="networkidle")
    ui.wait_for_selector("text=hidden set too small")
    ui.get_by_role("button", name="New version from this one").click()
    panel = ui.get_by_test_id("new-version")
    with session() as s:
        title = s.get(Task, extra).title
    add_col = panel.locator("div.grid > div", has_text="Add tasks")
    add_col.locator("label", has_text=title).first.locator("input").check()
    panel.get_by_role("button", name="Create draft version").click()
    ui.wait_for_selector("text=ui-new-version · v2")


def test_compare_filters_warnings_and_regressions(server, ui):
    tasks = make_tasks("Generate a 10-second 16:9 video of a person running on a beach at sunset, ui compare", variants=True)
    vid = make_version("ui-compare", tasks)
    a, b = bench(vid, "av_v1"), bench(vid, "av_v2")
    ui.goto(f"{server}/benchmarks/?ids={a},{b}", wait_until="networkidle")
    filters = ui.get_by_test_id("compare-filters")
    filters.wait_for()
    count = lambda: filters.locator("span", has_text=" tasks").first.inner_text()
    everything = count()
    filters.get_by_label("Source").select_option("synthetic")
    assert count() != everything
    assert filters.locator("span.tag", has_text="success").count() == 2
    for label in ("Difficulty", "Category"):
        assert filters.get_by_label(label).locator("option").count() > 1
    ui.goto(f"{server}/benchmarks/?id={a}", wait_until="networkidle")      # V1 ignores the requested length: it has failures
    ui.get_by_role("button", name="as regression samples").click()
    ui.wait_for_selector("[data-testid=regressions-added]")


def test_hidden_sample_is_only_opened_through_review(server, ui):
    tid = make_tasks("Generate a 6-second 16:9 video of a zzqx-lighthouse blinking over black rocks")[0]
    vid = make_version("ui-hidden", [tid], hidden=(tid,))
    eid = mock_run(tid)
    with session() as s:
        s.scalar(select(DatasetSample).where(DatasetSample.version_id == vid)).reference_execution_id = eid
        s.flush()
        dssvc.prepare_hidden_review(s, s.get(dssvc.DatasetVersion, vid))
    ui.goto(f"{server}/executions/?id={eid}", wait_until="networkidle")
    assert ui.locator("video").count() == 0 and "zzqx-lighthouse" not in ui.content()
    ui.goto(f"{server}/reviews/?id={eid}", wait_until="networkidle")
    ui.wait_for_selector("text=Opening it here is recorded with your name.")
    assert ui.locator("video").count() == 0 and "zzqx-lighthouse" not in ui.content()
    ui.get_by_label("Reviewer").fill("ui-tester")
    ui.get_by_role("button", name="Open for review").click()
    ui.wait_for_selector("video")
    assert "zzqx-lighthouse" in ui.content()
    ui.get_by_role("button", name="Confirm AI verdict").click()
    ui.wait_for_selector("text=AI verdict confirmed.")
    ui.wait_for_selector("text=AI vs human agreement")


def test_cancel_a_real_run_from_ui(server, ui, fake_agent):
    tid = make_tasks("Generate a 10-second 16:9 video of a paper boat in a gutter, ui cancel")[0]
    ui.goto(f"{server}/tasks/?id={tid}", wait_until="networkidle")
    ui.locator("button", has_text="REAL").first.click()
    ui.wait_for_selector("text=Real execution started")
    ui.locator("tr", has_text="REAL").first.click()
    ui.get_by_role("button", name="Cancel run").click()
    ui.wait_for_selector("[data-testid=execution-actions] >> text=Cancel", timeout=10_000)
    ui.wait_for_selector("span.pill:has-text('cancelled')", timeout=30_000)
    with session() as s:
        e = s.scalar(select(Execution).where(Execution.task_id == tid))
        assert e.status == "cancelled" and fake_agent.cancelled



# ------------------------------------------------------------------ v2.1 workflow
def test_workflow_import_compare_and_spot_review(server, ui):
    """2026-12-08 IA: report imports live on Dataset versions, the stage table on Agent version comparison and spot
    review under Data labeling."""
    ui.goto(server + "/datasets/", wait_until="networkidle")
    ui.locator("[data-action=import-fixtures]").click()
    ui.wait_for_selector("text=Fixtures: 18 tasks")
    ui.locator("[data-import=small]").click()
    ui.wait_for_selector("text=Imported small", timeout=30_000)
    ui.goto(server + "/benchmarks/", wait_until="networkidle")
    ui.wait_for_selector("[data-testid=bench-stages] [data-testid=stage-table] >> text=Edit conversations passed")
    assert ui.locator("[data-testid=stage-table] >> text=1/2").count() >= 1
    ui.goto(server + "/labeling/?tab=spot", wait_until="networkidle")
    ui.select_option("select[aria-label='Run to review']", index=1)
    ui.wait_for_selector("[data-testid=spot-item]")
    ui.fill("[data-testid=spot-item] input[aria-label='Your name']", "Leo")
    ui.locator("[data-testid=spot-item] [data-review=ok]").click()
    ui.wait_for_selector("text=Reviewed 1/")
    with session() as s:
        exe = s.scalar(select(Execution).where(Execution.origin == "workflow", Execution.context == "import"))
        eid = exe.id
    ui.goto(server + f"/executions/?id={eid}", wait_until="networkidle")
    ui.wait_for_selector("[data-testid=wf-stages] [data-stage=tools]")
    assert ui.locator("text=REAL TEXT").count() >= 1


# ------------------------------------------------------------------ v5.0
# 2026-12-08: the demo follows the sidebar from top to bottom, then one appendix step (the coding Domain Pack)
DEMO_ROUTES = ["/", "/tasks/", "/taxonomy/", "/labeling/", "/taxonomy/", "/labeling/", "/labeling/", "/rubrics/", "/datasets/", "/models/", "/benchmarks/", "/benchmarks/",
               "/benchmarks/", "/playground/", "/executions/", "/failures/", "/improvements/", "/benchmarks/"]


def test_guided_demo_walkthrough_en_and_zh_offline(server, ui):
    """Guided Demo (S5-1, real-data walkthrough 2026-12-07): the demo opens from the sidebar, all 18 steps land on their
    routes with numbered cues and key takeaways, it works in English and Chinese, and it sends no request that could
    cost money (no POST at all; the evidence ids come from a GET)."""
    posts = []
    # Next.js prefetches pages with HEAD requests; what matters is that no API call writes or spends anything
    ui.on("request", lambda r: posts.append(f"{r.method} {r.url}") if "/api/" in r.url and r.method != "GET" else None)
    ui.goto(server + "/", wait_until="networkidle")
    ui.get_by_test_id("demo-open-sidebar").click()
    drawer = ui.get_by_test_id("demo-drawer")
    drawer.wait_for()
    ui.get_by_test_id("demo-step-1").click()
    ui.wait_for_url("**/?milestones=1")
    assert "Executive Overview" in ui.get_by_test_id("demo-title").inner_text()
    assert ui.get_by_test_id("demo-cues").locator("li").count() == 3 and ui.get_by_test_id("demo-takeaways").locator("li").count() == 3
    for i, route in enumerate(DEMO_ROUTES[1:], 2):
        ui.get_by_test_id("demo-next").click()
        ui.wait_for_function("r => location.pathname === r", arg=route)       # client-side navigation, no load event
        ui.wait_for_selector("h1")
        assert ui.get_by_test_id("demo-title").is_visible() and ui.get_by_test_id(f"demo-step-{i}").is_visible()
        assert ui.get_by_test_id("demo-cue-1").is_visible() and ui.get_by_test_id("demo-stage").is_visible()
        # the sidebar item of the step is ringed, and it is the item the step's page belongs to
        assert ui.locator("[data-demo-nav=on]").get_attribute("data-testid") == "nav-" + ({"taxonomy": "tasks"}.get(route.strip("/")) or route.strip("/") or "overview")
    assert "domain=coding_agent" in ui.url and "Coding Agent" in ui.get_by_test_id("demo-title").inner_text()
    assert ui.get_by_test_id("demo-finish").is_visible()
    ui.get_by_test_id("demo-step-13").click()                   # any step is one click away
    ui.wait_for_url("**/benchmarks/?scope=history*")
    ui.get_by_test_id("demo-close").click()
    assert ui.get_by_test_id("demo-drawer").count() == 0
    # Chinese (v5.1: the sidebar button is the single trigger)
    ui.evaluate("localStorage.setItem('ldps-lang', 'zh')")
    ui.goto(server + "/", wait_until="networkidle")
    ui.get_by_test_id("demo-open-sidebar").click()
    ui.get_by_test_id("demo-step-1").click()
    ui.wait_for_url("**/?milestones=1")
    assert "总览" in ui.get_by_test_id("demo-title").inner_text() and "要点" in ui.get_by_test_id("demo-drawer").inner_text()
    ui.get_by_test_id("demo-step-18").click()
    ui.wait_for_url("**/benchmarks/?domain=coding_agent*")
    assert "编码 Agent" in ui.get_by_test_id("demo-title").inner_text()
    ui.get_by_test_id("demo-step-17").click()
    ui.wait_for_url("**/improvements/*")
    assert "闭环" in ui.get_by_test_id("demo-title").inner_text()
    ui.get_by_test_id("demo-close").click()
    ui.evaluate("localStorage.setItem('ldps-lang', 'en')")
    assert posts == []


def test_milestone_pin_and_overview_toggle(server, ui):
    """spec v5.0 S5-2: pin a run on its benchmark page, then Milestones only on Overview shows it."""
    rid = bench(make_version("e2e-v5-pin", make_tasks("Generate a 6-second 16:9 video of a lighthouse at dawn, e2e pin.")))
    ui.goto(server + f"/benchmarks/?id={rid}", wait_until="networkidle")
    ui.get_by_test_id("pin-milestone").click()
    ui.wait_for_selector("[data-testid=pin-milestone]:has-text('Milestone')")
    ui.goto(server + "/", wait_until="networkidle")
    box = ui.get_by_test_id("milestones-only")
    box.check()
    ui.wait_for_url("**/?milestones=1")
    assert box.is_checked()
    box.uncheck()
    ui.wait_for_function("!location.search.includes('milestones=1')")


# ------------------------------------------------------------------ v5.1
def test_single_guided_demo_button_and_spotlight(server, ui):
    """UI51-3: one Guided Demo trigger (sidebar), none in the Overview header. UI51-5 (finer since 2026-12-07): the active
    cue's element is ringed and scrolled into view; picking another cue moves the ring; closing removes it."""
    ui.goto(server + "/", wait_until="networkidle")
    assert ui.get_by_test_id("demo-open-sidebar").count() == 1 and ui.get_by_test_id("demo-open").count() == 0
    assert ui.locator("button", has_text="Guided Demo").count() == 1
    ui.get_by_test_id("demo-open-sidebar").click()
    ui.get_by_test_id("demo-step-13").click()
    ui.wait_for_url("**/benchmarks/?scope=history*")
    ui.wait_for_selector("[data-testid=stage-comparison].demo-focus")
    ui.get_by_test_id("demo-step-17").click()
    ui.wait_for_url("**/improvements/*")
    ui.wait_for_selector("[data-testid=auto-cycle-steps].demo-focus")
    assert ui.locator(".demo-focus").count() == 1
    ui.wait_for_function("(() => { const r = document.querySelector('.demo-focus').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; })()")
    ui.get_by_test_id("demo-step-1").click()
    ui.wait_for_url("**/?milestones=1")
    ui.wait_for_selector("[data-demo-target=trend-card]")
    ui.get_by_test_id("demo-cue-3").click()                     # cue 3 rings the trend card instead
    ui.wait_for_selector("[data-demo-target=trend-card].demo-focus")
    assert ui.locator(".demo-focus").count() == 1
    ui.get_by_test_id("demo-close").click()
    assert ui.locator(".demo-focus").count() == 0


def test_guided_demo_is_a_fixed_corner_card_that_can_minimise_to_a_pill(server, ui):
    """2026-12-08 (simplified): the card is docked bottom-right and never moves between steps; Minimise folds it into a
    pill in the same corner and a click reopens it. No dock / hop logic, the page is never resized."""
    ui.set_viewport_size({"width": 1400, "height": 900})
    ui.goto(server + "/", wait_until="networkidle")
    ui.get_by_test_id("demo-open-sidebar").click()
    def box():
        return ui.evaluate("(() => { const r = document.querySelector('[data-testid=demo-drawer]').getBoundingClientRect(); return [r.right, r.bottom]; })()")
    ui.wait_for_selector("[data-testid=demo-drawer]")
    ui.wait_for_timeout(600)
    first = box()
    assert abs(first[0] - 1384) <= 6 and abs(first[1] - 884) <= 6          # right-4 / bottom-4
    for step in (1, 12, 16):
        ui.get_by_test_id(f"demo-step-{step}").click()
        ui.wait_for_timeout(700)
        assert box() == first, f"step {step}: the card moved"
    assert ui.evaluate("document.body.style.paddingRight") == ""
    for gone in ("demo-dock", "demo-side"):
        assert ui.get_by_test_id(gone).count() == 0
    ui.get_by_test_id("demo-min").click()
    pill = ui.get_by_test_id("demo-drawer")
    assert pill.inner_text().strip().startswith("▶") and pill.get_attribute("data-mode") == "min"
    assert ui.get_by_test_id("demo-title").count() == 0
    pill.click()
    assert ui.get_by_test_id("demo-title").count() == 1
    ui.get_by_test_id("demo-close").click()


def test_media_spot_check_shows_the_estimate_and_never_starts_without_confirmation(server, ui):
    """2026-12-08: the real-media spot check sits on the shot spot review tab; start stays disabled until the estimate is
    acknowledged, and without a DashScope key it points to Settings instead of starting."""
    ui.goto(server + "/labeling/?tab=spot", wait_until="networkidle")
    ui.wait_for_selector("[data-testid=media-spot-estimate]")
    assert "¥" in ui.get_by_test_id("media-spot-estimate").inner_text()
    assert ui.get_by_test_id("media-spot-start").is_disabled()
    ui.get_by_test_id("media-spot-confirm").check()
    ui.get_by_test_id("media-spot-start").click()
    ui.wait_for_selector("[data-testid=media-spot-nokey]")
    assert ui.get_by_test_id("media-spot-nokey").locator("a").get_attribute("href").rstrip("/") .endswith("/settings")
    assert ui.get_by_test_id("media-spot-result").count() == 0
    ui.errors.clear()                      # the 400 no_key answer is the expected one and the browser logs it


def test_real_data_first_defaults(server, ui):
    """2026-12-07: lists open on real agent data; the mock simulator is one filter away."""
    ui.goto(server + "/executions/", wait_until="networkidle")
    assert ui.get_by_test_id("exec-mode").input_value() == "real"
    ui.get_by_test_id("exec-mode").select_option("all")
    ui.wait_for_url("**/executions/?mode=all")
    ui.goto(server + "/failures/", wait_until="networkidle")
    assert ui.get_by_test_id("failures-mode").input_value() == "real"


def test_benchmarks_heatmap_is_chronological_without_raw_capability_text(server, ui, tmp_path):
    """UI51-1: heat-tinted stage matrix, oldest release on the left, stage names on one line, no "provided | provided"."""
    import shutil
    from backend.services import workflow
    root = tmp_path / "agent"
    shutil.copytree(ROOT / "tests" / "fixtures" / "agent", root)
    def rep(label, started):
        r = json.loads((root / "reports/V4/eval_small.json").read_text(encoding="utf-8"))
        r["label"], r["started"] = label, started
        (root / f"reports/V4/eval_{label}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        return f"reports/V4/eval_{label}.json"
    with session() as s:
        workflow.ensure_agent(s)
        late = workflow.import_report(s, rep("e2e51b", "2041-01-01 00:00:00"), root).id
        early = workflow.import_report(s, rep("e2e51a", "2040-01-01 00:00:00"), root).id
    ui.goto(server + f"/benchmarks/?ids={late},{early}", wait_until="networkidle")
    m = ui.get_by_test_id("stage-matrix")
    m.wait_for()
    heads = [h.strip() for h in m.locator("thead th").all_inner_texts()]
    assert heads[1].startswith("WF·e2e51a") and heads[2].startswith("WF·e2e51b")
    tones = m.locator("td.heat").evaluate_all("els => els.map(e => e.dataset.tone)")
    assert tones and set(tones) <= {"good", "warn", "bad", "na"} and set(tones) - {"na"}
    cell = m.locator("td.heat[data-tone=good], td.heat[data-tone=warn], td.heat[data-tone=bad]").first
    assert cell.evaluate("e => getComputedStyle(e).backgroundColor") not in ("rgba(0, 0, 0, 0)", "transparent")
    assert m.locator("td.stage-col").first.evaluate("e => getComputedStyle(e).whiteSpace") == "nowrap"
    assert "provided | provided" not in ui.content()
    # milestones toggle on the runs list, and the runs table is capped so the matrix stays near the top
    ui.get_by_test_id("bench-milestones-only").click()
    ui.wait_for_url("**milestones=1**")
    assert ui.get_by_test_id("runs-table").evaluate("e => e.getBoundingClientRect().height") <= 170
    ui.get_by_test_id("bench-milestones-all").click()


def test_playground_pipeline_uses_workflow_copy_and_locale_prompt(server, ui):
    """UI51-2: connected 8-step pipeline; workflow mode says what stages 6 and 7 really check; Chinese UI, Chinese prompt."""
    ui.goto(server + "/playground/", wait_until="networkidle")
    assert ui.locator("[data-testid=pipeline] .pipe-step").count() == 8 and ui.locator(".pipe-arrow").count() == 7
    assert ui.get_by_test_id("pipe-hint-6").inner_text() == "Script, anchors, storyboard & prompts"
    assert ui.get_by_test_id("pipe-hint-7").inner_text() == "Independent rules + text judge"
    assert "Generate a 10-second" in ui.locator("textarea").input_value()
    ui.get_by_role("button", name="Film demo").click()
    assert ui.get_by_test_id("pipe-hint-6").inner_text() == "Videos, manifests, subtitles"
    ui.evaluate("localStorage.setItem('ldps-lang', 'zh')")
    ui.goto(server + "/playground/", wait_until="networkidle")
    ui.wait_for_selector("text=剧本、锚点、分镜与提示词")
    assert ui.get_by_test_id("pipe-hint-7").inner_text() == "独立规则 + 文本评审"
    assert "海滩" in ui.locator("textarea").input_value()
    ui.evaluate("localStorage.setItem('ldps-lang', 'en')")


def test_workflow_imports_moved_to_datasets_and_hide_the_host_path(server, ui):
    """UI51-4, 2026-12-08 IA: the old /workflow page redirects to Agent version comparison; report imports sit on
    Dataset versions and show the agent folder without the host path."""
    ui.goto(server + "/workflow/", wait_until="networkidle")
    ui.wait_for_url("**/benchmarks/*")
    ui.goto(server + "/datasets/", wait_until="networkidle")
    ui.get_by_test_id("reports-card").wait_for()
    d = ui.get_by_test_id("agent-dir")
    assert d.inner_text() == "tests/fixtures/agent" and d.get_attribute("title").endswith("agent")
    body = ui.locator("main").inner_text()
    assert str(ROOT) not in body and str(Path.home()) not in body


# ------------------------------------------------------------------ v5.2
def test_reviews_page_leads_with_the_judge_calibration_card(server, ui):
    """E52-1: the calibration summary sits above the review queue."""
    ui.goto(server + "/reviews/", wait_until="networkidle")
    card = ui.get_by_test_id("calibration-card")
    card.wait_for()
    for k in ("calibration-n", "calibration-agreement", "calibration-fp", "calibration-fn", "calibration-status"):
        assert ui.get_by_test_id(k).is_visible()
    queue = ui.locator("text=Queue").first
    assert card.bounding_box()["y"] < queue.bounding_box()["y"]


def test_datasets_page_shows_freeze_readiness_on_release_versions(server, ui):
    """E52-1: a published release version with a hidden split shows how many hidden references are reviewed."""
    tids = [make_tasks("Generate a 6-second 16:9 video of a red tram crossing a bridge, e2e freeze pill.")[0],
            make_tasks("Make an 8-second vertical 9:16 clip of a bakery window at dawn, e2e freeze pill.")[0]]
    vid = make_version("e2e-v52-freeze", tids, hidden=(tids[0],))
    ui.goto(server + f"/datasets/?v={vid}", wait_until="networkidle")
    pill = ui.locator("[data-testid=freeze-readiness]", has_text="Hidden set reviewed 0/1")
    pill.first.wait_for()
    assert ui.get_by_test_id("bench-target").inner_text().endswith("release · 2 samples")


def test_benchmarks_export_report_and_resume(server, ui):
    """E52-2 / E52-3: Export Report (Markdown / HTML) downloads the report; a cancelled run offers Resume."""
    from backend.services import benchmark as bsvc
    vid = make_version("e2e-v52-resume", make_tasks("Generate a 5-second 16:9 video of gulls over a pier, e2e resume."))
    with session() as s:
        rid = bsvc.create(s, vid, "av_v2", name="e2e-v52-resume-run").id
    from backend.models import BenchmarkRun
    with session() as s:
        assert bsvc.request_cancel(s, s.get(BenchmarkRun, rid)) == "cancelled"     # never started: cancelled at once
    done = bench(vid, "av_v2")
    ui.goto(server + f"/benchmarks/?ids={done}", wait_until="networkidle")
    md, html = ui.get_by_test_id("export-md"), ui.get_by_test_id("export-html")
    assert md.is_visible() and html.is_visible()
    with ui.expect_download() as dl:
        md.click()
    assert dl.value.suggested_filename.startswith("eval_report_") and dl.value.suggested_filename.endswith(".md")
    r = ui.request.get(server + html.get_attribute("href"))
    assert r.status == 200 and "text/html" in r.headers["content-type"] and "Agent Evaluation Report" in r.text()
    # runs are listed by their plain name; the stored name is the row's tooltip
    btn = ui.locator("tr:has(td[title='e2e-v52-resume-run'])").locator("[data-testid=resume-run]")   # only this run
    assert btn.count() == 1
    with ui.expect_response(lambda x: "/resume" in x.url and x.request.method == "POST") as resp:
        btn.click()
    assert resp.value.status == 200
    for _ in range(100):
        with session() as s:
            if s.get(BenchmarkRun, rid).status == "done":
                break
        time.sleep(0.2)
    with session() as s:
        assert s.get(BenchmarkRun, rid).status == "done"


# ---- bug ledger regressions on /improvements (BUG-01, BUG-02, BUG-03) -------------------------------------------
CONTROLS = ["auto-cycle-run", "auto-cycle-iters", "model-picker-improver_model", "auto-cycle-run-btn"]


@pytest.fixture()
def ui_resize(ui):
    """The shared page, with its viewport restored afterwards even when an assertion fails."""
    yield ui
    ui.set_viewport_size({"width": 1440, "height": 900})


def _box(pg, tid):
    return pg.get_by_test_id(tid).bounding_box()


def test_bug01_controls_stay_aligned_after_the_model_probe(server, ui_resize):
    """BUG-01: the probe result used to grow the model column and push the other controls 21px off."""
    ui = ui_resize
    ui.set_viewport_size({"width": 1440, "height": 900})
    ui.goto(server + "/improvements/", wait_until="networkidle")
    ui.get_by_test_id("model-probe-improver_model").click()
    ui.get_by_test_id("model-probe-result-improver_model").wait_for()
    boxes = [_box(ui, t) for t in CONTROLS]
    tops, bottoms = [b["y"] for b in boxes], [b["y"] + b["height"] for b in boxes]
    assert max(tops) - min(tops) <= 1 and max(bottoms) - min(bottoms) <= 1, boxes


@pytest.mark.parametrize("width", [1024, 1100, 1200, 1440])
def test_bug02_no_horizontal_scroll_and_button_inside_card(server, ui_resize, width):
    """BUG-02: between 1024 and 1150 the four-column grid was wider than the card."""
    ui = ui_resize
    ui.set_viewport_size({"width": width, "height": 900})
    ui.goto(server + "/improvements/", wait_until="networkidle")
    assert ui.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    card, btn = _box(ui, "auto-cycle-card"), _box(ui, "auto-cycle-run-btn")
    assert btn["x"] + btn["width"] <= card["x"] + card["width"] + 0.5, (card, btn)
    ui.get_by_test_id("model-probe-improver_model").click()
    ui.get_by_test_id("model-probe-result-improver_model").wait_for()
    assert ui.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_bug03_phone_width_has_no_horizontal_scroll_and_the_sidebar_is_a_drawer(server, ui_resize):
    """BUG-03: at 500px the fixed 232px sidebar left 268px and the model row overflowed."""
    ui = ui_resize
    ui.set_viewport_size({"width": 500, "height": 844})
    ui.goto(server + "/improvements/", wait_until="networkidle")
    assert ui.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    assert _box(ui, "sidebar")["x"] + _box(ui, "sidebar")["width"] <= 0 + 1          # off-canvas until opened
    ui.get_by_test_id("model-probe-improver_model").click()
    ui.get_by_test_id("model-probe-result-improver_model").wait_for()
    assert ui.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    ui.get_by_test_id("nav-toggle").click()
    ui.wait_for_function("document.querySelector('[data-testid=sidebar]').getBoundingClientRect().x >= 0")   # slide-in transition
    assert _box(ui, "sidebar")["x"] >= 0
    ui.set_viewport_size({"width": 1440, "height": 900})
    ui.goto(server + "/improvements/", wait_until="networkidle")
    assert _box(ui, "sidebar")["x"] >= 0 and _box(ui, "sidebar")["width"] > 200      # desktop layout unchanged


@pytest.mark.parametrize("width", [1280, 1440])
def test_reviews_layout_fits_and_queue_header_stays_one_line(server, ui_resize, width):
    """/reviews/ bugs 1 and 2 (2026-12-07): no horizontal clipping of the review pane, tab header on one line (zh too)."""
    ui = ui_resize
    ui.set_viewport_size({"width": width, "height": 900})
    for lang in ("en", "zh"):
        ui.goto(server + "/", wait_until="networkidle")
        ui.evaluate(f"localStorage.setItem('ldps-lang', '{lang}')")
        ui.goto(server + "/reviews/", wait_until="networkidle")
        ui.get_by_test_id("reviews-tabs").wait_for()
        assert ui.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        assert ui.get_by_test_id("reviews-tabs").bounding_box()["height"] <= 40
        lay = ui.get_by_test_id("reviews-layout").bounding_box()
        pane = ui.locator("[data-testid=reviews-layout] > *").nth(1).bounding_box()
        assert pane["x"] + pane["width"] <= lay["x"] + lay["width"] + 1
    ui.evaluate("localStorage.setItem('ldps-lang', 'en')")


def test_reviews_workflow_output_preview_and_hidden_unlock(server, ui):
    """/reviews/ (2026-12-07): a workflow run shows what the agent produced (script, anchors, shots, tools, issues) next
    to the stage verdicts; a hidden sample shows it only after the logged open, with its stage verdicts, no empty video box."""
    from backend.models import EvaluationResult
    from backend.services import benchmark as bsvc, release
    with session() as s:
        rel = release.import_release(s)
        rid = bsvc.create(s, rel["version_id"], "av_v1", name="e2e preview").id
    bsvc.start(rid, background=False)
    with session() as s:
        hidden = {x.task_id for x in bsvc.samples_of(s, rel["version_id"], ["hidden"])}
        res = list(s.scalars(select(EvaluationResult).where(EvaluationResult.benchmark_run_id == rid)))
        plain = next(r.execution_id for r in res if r.task_id not in hidden)
        hid = next(r.execution_id for r in res if r.task_id in hidden)
    ui.goto(f"{server}/reviews/?id={plain}", wait_until="networkidle")
    ui.get_by_test_id("wf-preview").wait_for()
    assert ui.get_by_test_id("wf-preview-shots").count() == 1 and ui.get_by_test_id("wf-preview-shot").count() >= 1
    ui.goto(f"{server}/reviews/?id={hid}", wait_until="networkidle")
    assert ui.get_by_test_id("wf-preview").count() == 0                   # masked until opened with a name
    ui.get_by_role("button", name="Open for review").click()
    ui.get_by_test_id("wf-preview").wait_for()
    ui.get_by_test_id("stage-review").wait_for()
    assert ui.locator("text=No video artifact").count() == 0


# ---- 2026-12-08 Studio cleanup ---------------------------------------------------------------------------------
def test_model_picker_leads_with_four_primary_models_and_tucks_the_rest_away(server, ui):
    """The selector opens on four purpose-picked models with role tags; "More models…" shows the full catalog; custom
    names still work. Expanding the list saves nothing."""
    ui.goto(server + "/improvements/", wait_until="networkidle")
    pick = ui.get_by_test_id("model-picker-improver_model")
    pick.wait_for()
    texts = lambda: [t.strip() for t in pick.locator("option").all_inner_texts()]
    first = texts()
    assert [t.split()[0] for t in first[:4]] == ["qwen4-max", "qwen3.8-max", "qwen-max", "qwen3.8-flash"]
    assert "SOTA · LLM / Improver" in first[0] and "Fast / Low-cost" in first[3]
    assert "More models…" in first and "Custom…" in first and not any(t.startswith("deepseek-v4-pro") for t in first)
    before = pick.input_value()
    pick.select_option("__more")
    ui.wait_for_function("() => [...document.querySelectorAll('[data-testid=model-picker-improver_model] option')].some(o => o.value === 'deepseek-v4-pro')")
    assert pick.input_value() == before and "Fewer models" in texts()
    pick.select_option("__less")
    ui.wait_for_function("() => ![...document.querySelectorAll('[data-testid=model-picker-improver_model] option')].some(o => o.value === 'deepseek-v4-pro')")


# ------------------------------------------------------------------ 2026-12-08 IA
def test_new_ia_labeling_and_model_evaluation_pages(server, ui):
    """Grouped navigation; Data labeling hosts the task / reference / stage / review / spot queues; the old /reviews
    link lands on the review tab; Model evaluation offers an estimate before anything can be started."""
    ui.goto(server + "/", wait_until="networkidle")
    for nav in ("nav-labeling", "nav-models", "nav-benchmarks", "nav-improvements", "nav-settings"):
        assert ui.get_by_test_id(nav).count() == 1, nav
    tids = make_tasks("Generate a 6-second 16:9 video of a glass lantern on a pier, e2e labeling.")
    vid = make_version("e2e-labeling", tids)
    ui.goto(server + "/labeling/", wait_until="networkidle")
    for k in ("task", "reference", "stage", "review", "spot"):
        assert ui.get_by_test_id(f"labeling-tab-{k}").is_visible()
    ui.get_by_test_id("labeler-name").fill("e2e-labeler")
    ui.get_by_test_id("label-new-queue").first.click()          # a queue over any dataset version, from the UI
    ui.get_by_test_id("label-new-queue-source").select_option(vid)
    ui.get_by_test_id("label-new-queue-create").click()
    ui.get_by_test_id("label-queue").wait_for()
    ui.get_by_test_id("label-item").first.wait_for()
    assert "AI" in ui.get_by_test_id("label-ai").inner_text()
    ui.get_by_test_id("label-save").click()                     # confirm the AI pre-label as a person
    ui.wait_for_selector("[data-testid=label-state-done] >> text=1")
    assert ui.get_by_test_id("label-export-json").is_visible() and ui.get_by_test_id("label-export-csv").is_visible()
    ui.goto(server + "/reviews/", wait_until="networkidle")
    ui.wait_for_url("**/labeling/**tab=review*")
    ui.get_by_test_id("calibration-card").wait_for()
    ui.goto(server + "/models/", wait_until="networkidle")
    ui.get_by_test_id("models-tabs").wait_for()
    assert ui.get_by_test_id("me-kind").is_visible() and ui.get_by_test_id("me-mode").is_visible() and ui.get_by_test_id("me-subset").is_visible()
    assert ui.get_by_test_id("me-local").is_visible()                                       # local mode: one click, $0
    ui.get_by_test_id("me-mode-real").click()                                                # live mode: estimate first
    assert ui.get_by_test_id("me-estimate").is_visible() and ui.get_by_test_id("me-no-key").is_visible()   # offline: no key -> link to Settings
    assert ui.get_by_test_id("me-go-settings").get_attribute("href").rstrip("/").endswith("/settings")
    ui.get_by_test_id("me-kind-omni").click()                                                # Omni tab: same panel, Omni models
    ui.get_by_test_id("me-model-qwen3.8-omni-flash").wait_for()
    ui.get_by_test_id("me-mode-local").click()
    ui.get_by_test_id("me-local").click()
    ui.get_by_test_id("model-matrix").wait_for()
    assert ui.get_by_test_id("me-sim-badge").count() == 2 and "qwen3.5-omni-plus" in ui.get_by_test_id("model-matrix").inner_text()
    ui.locator("[data-testid=model-tasks] tr.click").first.click()
    ui.get_by_test_id("sbs-media").wait_for()
    assert ui.get_by_test_id("sbs-omni").count() == 2
    ui.get_by_test_id("models-tab-probe").click()
    ui.get_by_test_id("omni-probe").wait_for()
    assert ui.get_by_test_id("omni-probe-row").count() == 2 and "Not probed" in ui.get_by_test_id("omni-probe").inner_text()


def test_local_creations_card_and_sync_button(server, ui):
    """2026-12-08: projects made in the Video Agent page can be pulled into Studio from the shot spot tab and from Executions."""
    ui.goto(server + "/labeling/?tab=spot", wait_until="networkidle")
    ui.wait_for_selector("[data-testid=local-creations]")
    assert ui.get_by_test_id("local-sync").count() == 1
    ui.get_by_test_id("local-sync").click()
    ui.wait_for_selector("[data-testid=local-sync-msg]")
    assert ui.get_by_test_id("local-sync-msg").inner_text().strip()
    assert ui.get_by_test_id("local-include-mock").count() == 1          # mock / demo projects are opt-in
    ui.goto(server + "/executions/", wait_until="networkidle")
    assert ui.get_by_test_id("local-sync").count() == 1


def test_rollout_export_buttons(server, ui):
    """2026-12-08: Rollout JSONL and task packages download from Executions and Datasets; the message names what was left out."""
    ui.goto(server + "/executions/", wait_until="networkidle")
    ui.get_by_test_id("exec-rollout-export").wait_for()
    with ui.expect_download() as dl:
        ui.get_by_test_id("exec-rollout-export").click()
    assert dl.value.suggested_filename == "rollouts.jsonl"
    ui.get_by_test_id("exec-rollout-export-msg").wait_for()
    vid = make_version("ui-rollout-export", make_tasks("Generate a 6-second 16:9 video of a ferry crossing a misty bay, rollout export."))
    ui.goto(f"{server}/datasets/?v={vid}", wait_until="networkidle")
    ui.get_by_test_id("ds-rollout-export").wait_for()
    ui.get_by_test_id("taskpkg-export-subset").select_option("core-5")
    with ui.expect_download() as dl2:
        ui.get_by_test_id("taskpkg-export").click()
    assert dl2.value.suggested_filename == "task_packages.zip"
    ui.get_by_test_id("taskpkg-export-msg").wait_for()


def test_taxonomy_v2_subclass_explorer_and_case_chain(server, ui):
    """2026-12-08 tax-v2: filter real cases by sub-class and follow one from the requirement to the Rubric."""
    tids = make_tasks("一款便携咖啡杯，主打保温12小时、单手开盖 e2e tx2")
    with session() as s:
        rid = s.get(Task, tids[0]).requirement_id
    ui.goto(server + "/taxonomy/", wait_until="networkidle")
    ui.get_by_test_id("subclass-explorer").wait_for()
    assert ui.get_by_test_id("tx2-principle").is_visible()
    ui.get_by_test_id("tx2-bar-obj_function").click()
    assert "主打" in ui.get_by_test_id("tx2-boundary").inner_text() or "selling" in ui.get_by_test_id("tx2-boundary").inner_text().lower() or "spec" in ui.get_by_test_id("tx2-boundary").inner_text().lower()
    ui.get_by_test_id(f"tx2-case-{rid}").click()
    chain = ui.get_by_test_id("case-chain")
    chain.wait_for()
    for step in ("chain-text", "chain-tags", "chain-tasks", "chain-rubric"):
        assert ui.get_by_test_id(step).is_visible()
    assert "咖啡杯" in ui.get_by_test_id("chain-text").inner_text()
    assert "Function, Selling Point" in ui.get_by_test_id("chain-tag-chips").inner_text()
    ui.get_by_test_id("chain-criteria").wait_for()
    ui.get_by_test_id("tx2-bar-edit_voice").click()
    ui.get_by_test_id(f"tx2-case-{rid}").wait_for(state="detached")                 # filtered out by another sub-class
    ui.goto(server + "/requirements/", wait_until="networkidle")
    assert ui.get_by_test_id("req-tag").count() >= 1


def test_task_sample_card_carries_tax2_tags_and_the_taxonomy_page_is_slim(server, ui):
    """2026-12-08: tax-v2 lives in the Task samples label card (one card: sub-class tags, difficulty, keep, ambiguity; no separate
    tab), the AI basis is plain words, and /taxonomy shows grouped bars beside the sunburst (no duplicate list)."""
    tids = make_tasks("一款便携咖啡杯，主打保温12小时、单手开盖 e2e tax2 label")
    vid = make_version("e2e-tax2-merge", tids)
    with session() as s:
        rid = s.get(Task, tids[0]).requirement_id
    ui.goto(server + "/labeling/", wait_until="networkidle")
    assert ui.get_by_test_id("labeling-tab-tax2").count() == 0                              # no separate tab any more
    ui.get_by_test_id("label-new-queue").first.click()
    ui.get_by_test_id("label-new-queue-source").select_option(vid)
    ui.get_by_test_id("label-new-queue-create").click()
    ui.get_by_test_id("label-item").first.wait_for()
    ui.get_by_test_id("tax2-section").wait_for()
    assert ui.get_by_test_id("label-lowconf").is_visible() and ui.get_by_test_id("label-skip").is_visible()
    assert ui.locator("[data-testid^=label-category-]").count() == 0                        # category is the sub-class now
    assert "Function, Selling Point" in ui.get_by_test_id("tax2-ai").inner_text()
    basis = ui.get_by_test_id("tax2-ai-reason").inner_text()
    assert "Matched the rules" in basis and "rule score" not in basis and "margin" not in basis
    assert ui.get_by_test_id("tax2-traits").locator("button").count() >= 10 and ui.get_by_test_id("label-difficulty-easy").is_visible()
    ui.get_by_test_id("labeler-name").fill("")
    ui.get_by_test_id("label-save").click()
    ui.wait_for_selector("[data-testid=label-form] >> text=Enter your name")
    ui.get_by_test_id("labeler-name").fill("e2e-leo")
    ui.get_by_test_id("tax2-rules").wait_for()                                               # the decision order and multi-label rules are on the card
    ui.get_by_test_id("tax2-dim-object").select_option("tx2_obj_look")                       # change the Object sub-class
    ui.get_by_test_id("tax2-dim-plot").select_option("tx2_plot_warm")                        # add a second dimension
    ui.get_by_test_id("tax2-primary-object").check()
    ui.get_by_test_id("tax2-trait-pick-audio:music").click()
    ui.get_by_test_id("label-save").click()
    ui.wait_for_selector("[data-testid=label-form] >> text=short reason")                   # a change needs a reason
    ui.get_by_test_id("label-reason").fill("it is a look piece")
    with ui.expect_response(lambda r: r.request.method == "PUT" and "/tag" in r.url):        # the save is two requests: wait for the last
        ui.get_by_test_id("label-save").click()
    ui.wait_for_selector("[data-testid=tax2-by]:has-text('e2e-leo')")                       # the list has reloaded with the saved tag
    ui.get_by_test_id("label-state-disputed").click()
    ui.get_by_test_id("label-item").first.click()
    ui.wait_for_selector("[data-testid=tax2-by]:has-text('e2e-leo')")
    assert "Function, Selling Point" in ui.get_by_test_id("tax2-ai").inner_text()                # the AI pre-label stays visible
    ui.get_by_test_id("tax2-agreement").wait_for()
    assert "Sub-class agreement" in ui.get_by_test_id("tax2-agreement").inner_text()
    # the taxonomy page: grouped bars, no duplicate 26-row list, bars filter the cases
    ui.goto(server + "/taxonomy/", wait_until="networkidle")
    ui.get_by_test_id("tx2-bars").wait_for()
    assert ui.locator("[data-testid^=tx2-bar-]").count() == 26 and ui.locator("[data-testid^=tx2-leaf-]").count() == 0
    assert ui.get_by_test_id("tx1-bars").is_visible()
    for sid, n in (("tx1-sunburst", 8), ("tx2-sunburst", 26)):                                # the ECharts sunbursts stay, beside the bars
        ui.get_by_test_id(sid).locator("svg path").first.wait_for()
        assert ui.get_by_test_id(sid).locator("svg path").count() >= n
    ui.get_by_test_id("tx2-bar-obj_look").click()
    ui.wait_for_function("location.search.includes('node=tx2_obj_look')")
    ui.get_by_test_id(f"tx2-case-{rid}").wait_for()                                         # the corrected tag is now filed here
    ui.get_by_test_id("tx2-bar-edit_voice").click()
    ui.get_by_test_id(f"tx2-case-{rid}").wait_for(state="detached")
