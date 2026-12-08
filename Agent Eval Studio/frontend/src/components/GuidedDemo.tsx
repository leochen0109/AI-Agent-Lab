"use client";
/* Guided Demo: an end-to-end walkthrough of the real-data story (requirement to closed-loop improvement).
   spec v5.0 S5-1 / v5.1 UI51-5, extended 2026-12-07: every step lands on a concrete real record (ids from the read-only
   GET /api/demo/evidence), each step has numbered on-screen cues that ring and scroll to their element
   (data-demo-target="<name>"), and key takeaways. It only navigates and reads: no write, no model call, offline, $0. */
import React, { createContext, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { navOf } from "@/lib/nav";

/** Ids of real records for the demo (null when the database has none: the step then opens the page's own default). */
export type DemoEvidence = {
  real_run_id?: string | null; compare_ids?: string[] | null; failed_execution_id?: string | null; failure_stage?: string | null;
  review_execution_id?: string | null; dataset_version_id?: string | null; cycle_id?: string | null; real_task_id?: string | null;
  coding_run_ids?: string[] | null;
  taxonomy_node_id?: string | null; taxonomy_case_id?: string | null; taxonomy_task_id?: string | null;
};
export type DemoCue = { text: string; target?: string };
export type DemoStep = {
  /** the sidebar item this step belongs to (its group and label are shown as the step's location) */
  nav: string; appendix?: boolean;
  route: string; title: string; points: string[]; cues: DemoCue[];
  href: (e: DemoEvidence) => string;
  /** the evidence id this step lands on, shown under the title so the presenter can name it */
  evidence?: (e: DemoEvidence) => string | null | undefined;
};

// 2026-12-08: the walkthrough follows the sidebar from top to bottom (Overview, then Data & labeling, Evaluation &
// benchmarks, Diagnose & iterate); each step names its sidebar item and the item is ringed while the step is open.
export const DEMO_STEPS: DemoStep[] = [
  {
    nav: "/", route: "/", title: "Executive Overview: Real Workflow Evidence First",
    href: () => "/?milestones=1",
    points: [
      "We score the agent's workflow (intake, script, anchors, storyboard, prompts, tools, edits, assembly), not the video model's aesthetics.",
      "One comparison basis at a time: the Core-14 standard set, the full 54 tasks, the V4 history or simulated data, never mixed into one line.",
      "The cards answer the headline: the current version against the one before it, on the same tasks.",
    ],
    cues: [
      { text: "Pick the comparison basis: Core-14 by default.", target: "scope-select" },
      { text: "The current version against the one before it, and what waits for a person.", target: "overview-kpis" },
      { text: "On the trend card: releases on the same task set.", target: "trend-card" },
    ],
  },
  {
    nav: "/tasks/", route: "/tasks/", title: "From a Real Brief to a Task",
    href: (e) => (e.real_task_id ? `/tasks/?id=${e.real_task_id}` : "/tasks/?origin=real"),
    evidence: (e) => e.real_task_id,
    points: [
      "A real user brief is parsed into slots, decomposed into subtasks and placed in the taxonomy (two levels in tax-v1, a third level of sub-classes in tax-v2).",
      "Requirements, tasks and the category tree are three tabs of the same item in the sidebar.",
      "One task, many comparable runs: every execution of it across agent versions is listed on the same page.",
    ],
    cues: [
      { text: "Requirement and provenance: a REAL brief and how it was parsed.", target: "task-requirement" },
      { text: "Subtasks from the decomposition step.", target: "task-subtasks" },
      { text: "Every run of this task, newest first.", target: "task-executions" },
    ],
  },
  {
    nav: "/tasks/", route: "/taxonomy/", title: "tax-v2 Tree: Person, Scene, Object, Plot",
    href: (e) => (e.taxonomy_node_id ? `/taxonomy/?node=${e.taxonomy_node_id}` : "/taxonomy/"),
    evidence: (e) => e.taxonomy_node_id,
    points: [
      "Under Text-to-Video, tax-v2 splits by what is on screen: Person, Scene, Object and Plot (plus Mood & Imagery and Information as fallbacks), then 19 sub-classes cut from the real briefs. Edits keep 7 sub-classes. Each one has a definition, verbatim examples and boundary rules.",
      "The sunburst shows class, Text-to-Video, dimension and sub-class (sector size = briefs that mention it); the bars beside it count primary and secondary tags. Click a sector or a bar and the cases below follow.",
      "A brief can hit several dimensions at once: one sub-class per dimension, the first present dimension in the order Information, Object, Plot, Mood & Imagery, Person, Scene is the primary, the rest are secondary (up to three). Traits are sound, constraints and clarity. A low-margin tag is flagged for review instead of guessed.",
    ],
    cues: [
      { text: "Sunburst and bars: Text-to-Video → dimension → sub-class. Click a sector or a bar to filter the cases.", target: "subclass-chart" },
      { text: "Filter by trait or by tags that need review.", target: "subclass-filters" },
      { text: "Definition, boundary rules and verbatim examples of the picked sub-class.", target: "subclass-spec" },
      { text: "Real cases in that sub-class: original text, primary and secondary tags.", target: "subclass-cases" },
    ],
  },
  {
    nav: "/labeling/", route: "/labeling/", title: "Calibrating tax-v2 Tags in Task Samples",
    href: (e) => (e.taxonomy_task_id ? `/labeling/?tab=task&item=task:${e.taxonomy_task_id}` : "/labeling/?tab=task"),
    evidence: (e) => e.taxonomy_task_id,
    points: [
      "The task-sample card labels a sample once: one row per dimension (one sub-class each, mark the primary) and the traits, next to difficulty, keep and ambiguity.",
      "The AI pre-label comes with its basis in plain words. Low-confidence tags can be listed first or on their own.",
      "A person confirms or changes the dimensions, sub-classes and traits, with the decision order and the multi-label rules open in the card; the save is recorded as calibrated, and agreement with the rule is counted on calibrated tags only. Nothing is saved in the demo.",
    ],
    cues: [
      { text: "Queue switch, state filter and the low-confidence toggle; skip with S.", target: "label-toolbar" },
      { text: "The AI pre-label for the sample, with its basis.", target: "label-ai" },
      { text: "Dimension rows with sub-classes, traits, difficulty, keep and ambiguity in one card; save once (not in the demo).", target: "tax2-section" },
    ],
  },
  {
    nav: "/tasks/", route: "/taxonomy/", title: "Requirement to Rubric: One Case End to End",
    href: (e) => (e.taxonomy_case_id ? `/taxonomy/?node=${e.taxonomy_node_id || ""}&case=${e.taxonomy_case_id}` : "/taxonomy/"),
    evidence: (e) => e.taxonomy_case_id,
    points: [
      "The chain: original requirement, refined tags (primary and secondary), derived tasks, Rubric review state and criteria.",
      "The last link is the basis of the latest verdict, criterion by criterion with the evidence.",
      "The tags are a lens only: tasks, Rubrics and the frozen Core-14 are untouched.",
    ],
    cues: [
      { text: "One case end to end: requirement, tags, derived tasks, Rubric review and the basis of the latest verdict.", target: "case-chain" },
    ],
  },
  {
    nav: "/labeling/", route: "/labeling/", title: "Data Labeling: AI Pre-Labels, People Decide",
    href: () => "/labeling/?tab=task",
    points: [
      "Queues cover task samples (category, difficulty, keep, ambiguity), gold references and stage outputs.",
      "Every item arrives with an AI suggestion taken from existing data; a person confirms it or corrects it with a reason.",
      "Labeler and AI agreement are recorded; labels export as JSON or CSV or flow into a new draft dataset version.",
    ],
    cues: [
      { text: "Five kinds of work: task samples, gold references, stage quality, result review, shot spot checks.", target: "labeling-tabs" },
      { text: "Queue, state (to label, labeled, disputed) and export.", target: "label-toolbar" },
      { text: "The AI suggestion and the choices; keys 1-9 pick, Enter saves (nothing is saved in the demo).", target: "label-form" },
    ],
  },
  {
    nav: "/labeling/", route: "/labeling/", title: "Human Review Overrides the AI",
    href: (e) => (e.review_execution_id ? `/labeling/?tab=review&id=${e.review_execution_id}` : "/labeling/?tab=review"),
    evidence: (e) => e.review_execution_id,
    points: [
      "Routed executions wait in the review queue, real agent runs first.",
      "A reviewer passes or fails whole stages; the human verdict becomes final (VERIFIED) and the AI record is kept.",
      "Judge calibration compares AI verdicts with human references on real runs only.",
    ],
    cues: [
      { text: "Judge calibration: agreement, false positives and false negatives.", target: "calibration" },
      { text: "The queue, real runs first.", target: "review-queue" },
      { text: "Stage verdicts: confirm or overturn each stage (submitting is not part of the demo).", target: "stage-review" },
    ],
  },
  {
    nav: "/rubrics/", route: "/rubrics/", title: "Rubrics: What Each Stage Is Scored On",
    href: (e) => (e.real_task_id ? `/rubrics/?task=${e.real_task_id}` : "/rubrics/"),
    evidence: (e) => e.real_task_id,
    points: [
      "Each task has a versioned rubric: hard rules, weights and the workflow stage each criterion belongs to.",
      "Saving never changes a rubric that results already reference; it creates a new version that must be approved.",
      "A workflow rubric cannot score rendered media: visual checks stay advisory.",
    ],
    cues: [
      { text: "The task and its rubric versions.", target: "rubric-versions" },
      { text: "Criteria grouped by workflow stage, with weights and hard rules.", target: "rubric-card" },
    ],
  },
  {
    nav: "/datasets/", route: "/datasets/", title: "Dataset Versions and Hidden-Split Governance",
    href: (e) => (e.dataset_version_id ? `/datasets/?v=${e.dataset_version_id}` : "/datasets/"),
    evidence: (e) => e.dataset_version_id,
    points: [
      "Splits are leakage-safe: near-duplicates share one split, so the hidden test cannot be learned from dev.",
      "Hidden content is masked everywhere; opening it goes through hidden review with a name and writes an access log.",
      "Freezing needs at least 10 hidden samples and 15% of the set, a human-reviewed reference run for each, and a named approver.",
    ],
    cues: [
      { text: "Leakage, duplicate and hidden-set checks.", target: "ds-checks" },
      { text: "Split, origin and difficulty distribution.", target: "ds-splits" },
      { text: "Hidden review: queues reference runs for a person (not clicked in the demo).", target: "ds-hidden-review" },
      { text: "Freeze status: Release v1 is already frozen, with all 12/12 hidden references human-reviewed.", target: "freeze-pill" },
    ],
  },
  {
    nav: "/models/", route: "/models/", title: "Model Evaluation: Same Agent, Different Text Models",
    href: () => "/models/",
    points: [
      "Same agent build, same tasks, same judge: only the agent's text model changes, so differences belong to the model.",
      "The judge is never one of the models under test, and every start shows a cost estimate first.",
      "Results compare success, quality, stage pass rates, latency P50/P95, tokens and cost, then task by task side by side.",
    ],
    cues: [
      { text: "Pick models, a task set (Core-5 for a quick screen) and the judge.", target: "model-launch" },
      { text: "The comparison matrix and the task-by-task view.", target: "model-results" },
    ],
  },
  {
    nav: "/benchmarks/", route: "/benchmarks/", title: "Before and After: Two Real Releases on One Dataset",
    href: (e) => (e.compare_ids?.length ? `/benchmarks/?ids=${e.compare_ids.join(",")}` : "/benchmarks/"),
    evidence: (e) => e.compare_ids?.join(" → "),
    points: [
      "Same dataset version, rubric, judges and scoring version: the difference is attributable to the agent.",
      "The stage matrix shows where it improved: pass rate per workflow stage, first-failure counts in brackets.",
      "Both runs are real Video Agent releases: no simulator data is part of the comparison.",
    ],
    cues: [
      { text: "Compare the KPI cards: success, quality, hard pass and cost.", target: "run-kpis" },
      { text: "Read the stage matrix from left (oldest release) to right.", target: "stage-matrix" },
    ],
  },
  {
    nav: "/benchmarks/", route: "/benchmarks/", title: "The Live Release Benchmark: dev, val and hidden",
    href: (e) => (e.real_run_id ? `/benchmarks/?id=${e.real_run_id}` : "/benchmarks/"),
    evidence: (e) => e.real_run_id,
    points: [
      "A WF-LIVE run: the real agent and a real language model on every task, media mocked per project, cost measured.",
      "Success is split three ways: dev for improving, val for checking, hidden as the held-out test.",
      "Hidden rows keep their scores but their titles are masked.",
    ],
    cues: [
      { text: "Headline KPIs of the live run.", target: "run-detail-kpis" },
      { text: "Success by split: dev, val and hidden.", target: "run-by-split" },
      { text: "Failure categories of this run.", target: "run-failures" },
      { text: "Per-task results; hidden titles are masked.", target: "run-results" },
    ],
  },
  {
    nav: "/benchmarks/", route: "/benchmarks/", title: "Real Workflow Releases and Live-Run Safety",
    href: () => "/benchmarks/?scope=history",
    points: [
      "Agent releases compared stage by stage from the agent's own reports, re-checked with this platform's rules.",
      "WF-LIVE runs always use project-level mock media; a run stops if the project does not report mock.",
      "Live runs and the text judge are paid calls: they need explicit confirmation and a cost preview.",
    ],
    cues: [{ text: "Stage comparison across real releases.", target: "stage-comparison" }],
  },
  {
    nav: "/playground/", route: "/playground/", title: "Live Debugging: One Requirement Through the Whole Pipeline",
    href: () => "/playground/",
    points: [
      "Type one requirement and watch every step: parse, classify, decompose, rubric, execute, evaluate, report.",
      "By default it runs offline against the workflow simulator, so trying an idea costs nothing.",
      "Each run is kept and can be opened again from the recent runs list.",
    ],
    cues: [
      { text: "The requirement and the agent mode (not run in the demo).", target: "playground-input" },
      { text: "The eight-step pipeline and what each step checks.", target: "pipeline" },
      { text: "Recent runs.", target: "playground-runs" },
    ],
  },
  {
    nav: "/executions/", route: "/executions/", title: "One Failed Real Run, Stage by Stage",
    href: (e) => (e.failed_execution_id ? `/executions/?id=${e.failed_execution_id}&tab=eval` : "/executions/"),
    evidence: (e) => e.failed_execution_id && (e.failure_stage ? `${e.failed_execution_id} · ${e.failure_stage}` : e.failed_execution_id),
    points: [
      "The trace keeps every event, tool call and parameter of the run; raw records are append-only.",
      "Stage verdicts come from independent rules and the text judge; the agent's own self-check is never authoritative.",
      "The verdict blames the earliest failing stage, so the fix goes where the problem starts.",
    ],
    cues: [
      { text: "Stage summary: the first failing stage is marked.", target: "exec-stages" },
      { text: "Evaluation tab: criteria, evidence and pinned judge versions.", target: "exec-detail" },
      { text: "Timeline of events and tool calls.", target: "exec-timeline" },
      { text: "Workflow panel: storyboard, prompts and tool contracts.", target: "exec-workflow" },
    ],
  },
  {
    nav: "/failures/", route: "/failures/", title: "Failure Attribution on Real Runs",
    href: () => "/failures/",
    points: [
      "Only real agent runs are analysed (Real only).",
      "Each failed run counts once, at its first failing stage: Intake, Script, Anchors, Storyboard, Prompts, Tool Calls, Edit Consistency, Assembly.",
      "Root causes are clusters of first failing stage and rule code, each with example executions.",
    ],
    cues: [
      { text: "Root causes: first failing stage × rule, with example runs.", target: "failure-clusters" },
      { text: "The failure taxonomy; click a bar to list its cases.", target: "failure-reasons" },
    ],
  },
  {
    nav: "/improvements/", route: "/improvements/", title: "Closed-Loop Improvement on the Real Agent",
    href: (e) => (e.cycle_id ? `/improvements/?cycle=${e.cycle_id}` : "/improvements/"),
    evidence: (e) => e.cycle_id,
    points: [
      "The improver reads dev-split failures only; val and hidden prompts are never shown to it.",
      "For the real agent the cycle proposes a structured patch; engineering applies it and a new WF-LIVE run verifies it.",
      "Promotion is gated: dev must rise and no val task may regress, otherwise the candidate is rejected.",
    ],
    cues: [
      { text: "The three steps and the promotion gate.", target: "auto-cycle-steps" },
      { text: "Cycle timeline: the baseline, then each iteration's decision.", target: "cycle-timeline" },
      { text: "Open a patch: target stage, rules and rationale.", target: "cycle-patch" },
    ],
  },
  {
    nav: "/benchmarks/", appendix: true, route: "/benchmarks/", title: "Beyond Video: the Coding Agent Domain Pack",
    href: (e) => (e.coding_run_ids?.length ? `/benchmarks/?domain=coding_agent&ids=${e.coding_run_ids.join(",")}` : "/benchmarks/?domain=coding_agent"),
    points: [
      "The same eight-stage pipeline evaluates a coding agent through its own Domain Pack.",
      "These runs are deterministic fixtures (MOCK): they show that the platform generalises, not how a real coding agent performs.",
      "New agent types plug in as Domain Packs without changing the platform.",
    ],
    cues: [{ text: "CODE-V1 versus CODE-V2, stage by stage.", target: "stage-matrix" }],
  },
];

const Ctx = createContext<{ open: () => void; activeNav: string | null }>({ open: () => {}, activeNav: null });
export const useGuidedDemo = () => useContext(Ctx);

export function GuidedDemoProvider({ children }: { children: React.ReactNode }) {
  const [show, setShow] = useState(false);
  const [step, setStepRaw] = useState(0);
  const [cue, setCue] = useState(0);
  const setStep = (n: number) => { setStepRaw(n); setCue(0); };
  useEffect(() => {
    try { const s = Number(localStorage.getItem("ldps-demo-step")); if (s >= 0 && s < DEMO_STEPS.length) setStepRaw(s); } catch {}
  }, []);
  useEffect(() => { try { localStorage.setItem("ldps-demo-step", String(step)); } catch {} }, [step]);
  const target = DEMO_STEPS[step]?.cues[cue]?.target;
  return (
    <Ctx.Provider value={{ open: () => setShow(true), activeNav: show ? DEMO_STEPS[step]?.nav ?? null : null }}>
      {children}
      {show && <DemoDrawer step={step} setStep={setStep} cue={cue} setCue={setCue} onClose={() => setShow(false)} />}
      {show && target && <Spotlight target={target} nonce={`${step}:${cue}`} />}
    </Ctx.Provider>
  );
}

/** Ring the active cue's element(s) (data-demo-target="<name>") and scroll the first one into view once it renders.
 *  Pages render after navigation and data loads, so the ring follows DOM changes; closing the demo removes it. */
function Spotlight({ target, nonce }: { target: string; nonce: string }) {
  useEffect(() => {
    let scrolled = false;
    const sel = `[data-demo-target="${target}"]`;
    const apply = () => {
      document.querySelectorAll(".demo-focus").forEach((el) => { if (el.getAttribute("data-demo-target") !== target) el.classList.remove("demo-focus"); });
      const els = document.querySelectorAll(sel);
      els.forEach((el) => el.classList.add("demo-focus"));
      if (!scrolled && els[0]) {
        scrolled = true;
        try { (els[0] as HTMLElement).scrollIntoView({ behavior: "smooth", block: "center" }); } catch {}
      }
    };
    apply();
    const mo = new MutationObserver(apply);
    mo.observe(document.body, { childList: true, subtree: true });
    return () => { mo.disconnect(); document.querySelectorAll(".demo-focus").forEach((el) => el.classList.remove("demo-focus")); };
  }, [target, nonce]);
  return null;
}

export function GuidedDemoButton({ className = "btn btn-sm", testId = "demo-open" }: { className?: string; testId?: string }) {
  const tr = useT();
  const { open } = useGuidedDemo();
  return <button className={className} data-testid={testId} onClick={open} title={tr("End-to-end guided demo on real data, offline, $0")}>▶ {tr("Guided Demo")}</button>;
}

function DemoDrawer({ step, setStep, cue, setCue, onClose }: {
  step: number; setStep: (n: number) => void; cue: number; setCue: (n: number) => void; onClose: () => void;
}) {
  const tr = useT();
  const router = useRouter();
  const path = usePathname() || "/";
  const ev = useApi<DemoEvidence>("/demo/evidence");
  const evd: DemoEvidence = ev.data || {};
  const go = (i: number) => {
    setStep(i);
    const href = DEMO_STEPS[i].href(evd);
    router.push(href);
    // same route, new query (e.g. /benchmarks/?ids= then ?id=): pages read the query through useQuery, so tell them
    const tick = (n: number) => setTimeout(() => {
      if (window.location.pathname + window.location.search === href || n > 40) window.dispatchEvent(new Event("ldps:nav"));
      else tick(n + 1);
    }, 50);
    tick(0);
  };
  const cur = DEMO_STEPS[step];
  const loc = navOf(cur.nav);
  // A fixed card at the bottom-right: it never moves with the highlighted element. It can be folded into a small pill
  // in the same corner (and reopened from there).
  const [mini, setMiniRaw] = useState(false);
  useEffect(() => {
    try { setMiniRaw(localStorage.getItem("ldps-demo-mini") === "1"); } catch {}
  }, []);
  const setMini = (m: boolean) => { setMiniRaw(m); try { localStorage.setItem("ldps-demo-mini", m ? "1" : "0"); } catch {} };
  // the step bar follows the sidebar sections, in order; the appendix sits after the last section
  const groups: { key: string; label: string; steps: number[] }[] = [];
  DEMO_STEPS.forEach((s, i) => {
    const key = s.appendix ? "appendix" : navOf(s.nav).group || "overview";
    const label = s.appendix ? "Appendix" : navOf(s.nav).group || "Overview";
    if (groups.length && groups[groups.length - 1].key === key) groups[groups.length - 1].steps.push(i);
    else groups.push({ key, label, steps: [i] });
  });
  const here = path === cur.route || (cur.route !== "/" && path.startsWith(cur.route.replace(/\/$/, "")));
  const evidence = cur.evidence?.(evd);
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      const t = e.target as HTMLElement | null;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return;
      if (e.key === "ArrowDown") setCue(Math.min(cur.cues.length - 1, cue + 1));
      if (e.key === "ArrowUp") setCue(Math.max(0, cue - 1));
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose, cue, cur, setCue]);
  if (mini) return (
    <button data-testid="demo-drawer" data-mode="min" aria-label={tr("Guided Demo")} onClick={() => setMini(false)}
      className="fixed right-4 bottom-4 z-50 card shadow-xl px-3 h-9 text-[12.5px] flex items-center gap-2" style={{ background: "var(--panel)" }}>
      <span className="font-semibold">▶ {tr("Guided Demo")}</span>
      <span className="faint num">{step + 1}/{DEMO_STEPS.length}</span>
      <span data-testid="demo-expand" className="faint">▴</span>
    </button>
  );
  return (
    <aside role="dialog" aria-label={tr("Guided Demo")} data-testid="demo-drawer" data-mode="card"
      className="fixed right-4 bottom-4 z-50 w-[380px] max-w-[calc(100vw-2rem)] max-h-[min(70vh,calc(100vh-2rem))] card shadow-xl fade-in flex flex-col"
      style={{ background: "var(--panel)" }}>
      <div className="flex items-center gap-2 px-4 h-11 border-b hair shrink-0">
        <span className="text-[13.5px] font-semibold">{tr("Guided Demo")}</span>
        <span className="pill text-[11px]" style={{ color: "var(--good)", background: "var(--good-soft)" }}>{tr("offline · $0")}</span>
        <span className="faint text-[12px] num ml-auto">{tr("Step {i} of {n}", { i: step + 1, n: DEMO_STEPS.length })}</span>
        <button className="btn btn-sm" onClick={() => setMini(true)} aria-label={tr("Minimise")} title={tr("Minimise to a small pill")} data-testid="demo-min">– {tr("Minimise")}</button>
        <button className="btn btn-sm btn-ghost" onClick={onClose} aria-label={tr("Close")} data-testid="demo-close">✕</button>
      </div>
      <div className="flex gap-2 px-4 pt-3 shrink-0" data-testid="demo-steps">
        {groups.map((g) => (
          <div key={g.key} className="min-w-0" style={{ flex: g.steps.length }}>
            <div className="text-[10px] faint truncate mb-0.5" title={tr(g.label)}>{tr(g.label)}</div>
            <ol className="flex gap-1">
              {g.steps.map((i) => (
                <li key={i} className="flex-1">
                  <button data-testid={`demo-step-${i + 1}`} title={tr(DEMO_STEPS[i].title)} aria-label={`${i + 1}. ${tr(DEMO_STEPS[i].title)}`}
                    aria-current={i === step ? "step" : undefined} onClick={() => go(i)} className="w-full h-7 rounded-md text-[12px] num"
                    style={i === step ? { background: "var(--accent)", color: "white", fontWeight: 600 }
                      : { background: i < step ? "var(--accent-soft)" : "var(--panel-2)", color: i < step ? "var(--accent)" : "var(--ink-2)" }}>
                    {i + 1}
                  </button>
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
      <div className="px-4 py-3 overflow-auto scroll-thin min-h-0">
        <div className="flex items-center gap-2">
          <span className="tag text-[11px] whitespace-nowrap" data-testid="demo-stage" title={tr("Where this is in the sidebar")}>
            {cur.appendix ? `${tr("Appendix")} · ` : ""}{loc.group ? `${tr(loc.group)} › ` : ""}{tr(loc.label)}</span>
          {evidence && <span className="mono text-[11px] faint truncate" data-testid="demo-evidence" title={tr("The real record this step opens")}>{evidence}</span>}
        </div>
        <div className="text-[14px] font-semibold leading-snug mt-1.5" data-testid="demo-title">{tr(cur.title)}</div>
        {cur.evidence && !evidence && ev.data && <div className="text-[11.5px] mt-1" style={{ color: "var(--warn)" }} data-testid="demo-no-evidence">
          {tr("No real record of this kind yet: the page opens on its default view.")}</div>}
        <div className="text-[11px] uppercase tracking-[.06em] font-semibold mt-3" style={{ color: "var(--accent)" }}>{tr("On screen")}</div>
        <ol className="mt-1 space-y-1" data-testid="demo-cues">
          {cur.cues.map((c, i) => (
            <li key={i}>
              <button data-testid={`demo-cue-${i + 1}`} onClick={() => setCue(i)} aria-pressed={i === cue}
                className="w-full text-left flex gap-2 rounded-md px-2 py-1.5 text-[12.5px]"
                style={i === cue ? { background: "var(--accent-soft)", color: "var(--ink)" } : { color: "var(--ink-2)" }}>
                <span className="num shrink-0 w-4 h-4 mt-[1px] rounded-full text-[10.5px] grid place-items-center"
                  style={i === cue ? { background: "var(--accent)", color: "white" } : { background: "var(--panel-2)", border: "1px solid var(--line)" }}>{i + 1}</span>
                <span>{tr(c.text)}</span>
              </button>
            </li>
          ))}
        </ol>
        <div className="text-[11px] uppercase tracking-[.06em] font-semibold mt-3" style={{ color: "var(--accent)" }}>{tr("Key takeaways")}</div>
        <ul className="mt-1 space-y-1.5 text-[12.5px] list-disc pl-4" style={{ color: "var(--ink-2)" }} data-testid="demo-takeaways">
          {cur.points.map((p) => <li key={p}>{tr(p)}</li>)}
        </ul>
      </div>
      <div className="flex items-center gap-2 px-4 py-3 border-t hair shrink-0">
        <button className="btn btn-sm" disabled={step === 0} onClick={() => go(step - 1)} data-testid="demo-prev">← {tr("Back")}</button>
        {!here && <button className="btn btn-sm" onClick={() => go(step)} data-testid="demo-go">{tr("Open this page")}</button>}
        <span className="flex-1" />
        {cue < cur.cues.length - 1 && <button className="btn btn-sm" onClick={() => setCue(cue + 1)} data-testid="demo-next-cue">{tr("Next cue")} ↓</button>}
        {step < DEMO_STEPS.length - 1
          ? <button className="btn btn-sm btn-primary" onClick={() => go(step + 1)} data-testid="demo-next">{tr("Next")} →</button>
          : <button className="btn btn-sm btn-primary" onClick={() => { setStep(0); onClose(); }} data-testid="demo-finish">{tr("Finish")}</button>}
      </div>
    </aside>
  );
}
