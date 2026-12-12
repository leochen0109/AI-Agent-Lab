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
            b = p.chromium.launch(channel=os.getenv("PLAYWRIGHT_CHANNEL") or None)
        except Exception as e:  # browser not installed
            pytest.skip(f"no chromium: {e}")
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        # the UI defaults to Chinese since 2026-12-08; these tests read English unless they switch on purpose
        pg.add_init_script("try { if (!localStorage.getItem('ldps-lang')) localStorage.setItem('ldps-lang', 'en'); } catch (e) {}")
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept())      # "this costs money" confirmations
        pg.on("console", lambda m: pg.errors.append(m.location.get("url","")+" "+m.text) if m.type == "error" else None)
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


# ------------------------------------------------------------------ v2.1 workflow
# ------------------------------------------------------------------ v5.0
# 2026-12-08: the demo follows the sidebar from top to bottom, then one appendix step (the coding Domain Pack)
DEMO_ROUTES = ["/", "/tasks/", "/taxonomy/", "/labeling/", "/taxonomy/", "/labeling/", "/labeling/", "/rubrics/", "/datasets/", "/models/", "/benchmarks/", "/benchmarks/",
               "/benchmarks/", "/playground/", "/executions/", "/failures/", "/improvements/", "/benchmarks/"]


# ------------------------------------------------------------------ v5.1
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


# ------------------------------------------------------------------ v5.2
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
