"use client";
/* Guided Demo: an end-to-end walkthrough of the real-data story (requirement to closed-loop improvement).
   spec v5.0 S5-1 / v5.1 UI51-5, extended 2026-12-07: every step lands on a concrete real record (ids from the read-only
   GET /api/demo/evidence), each step has numbered on-screen cues that ring and scroll to their element
   (data-demo-target="<name>"), and key takeaways. It only navigates and reads: no write, no model call, offline, $0. */
import React, { createContext, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";

/** Ids of real records for the demo (null when the database has none: the step then opens the page's own default). */
export type DemoEvidence = {
  real_run_id?: string | null; compare_ids?: string[] | null; failed_execution_id?: string | null; failure_stage?: string | null;
  review_execution_id?: string | null; dataset_version_id?: string | null; cycle_id?: string | null; real_task_id?: string | null;
  coding_run_ids?: string[] | null;
};
export type DemoCue = { text: string; target?: string };
export type DemoStep = {
  route: string; stage: string; title: string; points: string[]; cues: DemoCue[];
  href: (e: DemoEvidence) => string;
  /** the evidence id this step lands on, shown under the title so the presenter can name it */
  evidence?: (e: DemoEvidence) => string | null | undefined;
};

export const DEMO_STEPS: DemoStep[] = [
  {
    route: "/", stage: "Overview", title: "Executive Overview: Real Workflow Evidence First",
    href: () => "/?milestones=1",
    points: [
      "We score the agent's workflow (intake, script, anchors, storyboard, prompts, tools, edits, assembly), not the video model's aesthetics.",
      "Every number carries its provenance: WORKFLOW (live), IMPORTED (agent reports) and MOCK (simulator) are never mixed into one line.",
      "The Workflow Impact strip is the headline: the first versus the latest real workflow run.",
    ],
    cues: [
      { text: "Read the source mix: real workflow and imported runs versus the mock simulator.", target: "source-mix" },
      { text: "Point at the Workflow Impact strip: first versus latest real run.", target: "impact-strip" },
      { text: "On the trend card, Real Workflow is the default series; Mock Demo is one click away.", target: "trend-card" },
    ],
  },
  {
    route: "/tasks/", stage: "Stages 1-3", title: "Requirement, Task and Rubric for a Real Brief",
    href: (e) => (e.real_task_id ? `/tasks/?id=${e.real_task_id}` : "/tasks/?origin=real"),
    evidence: (e) => e.real_task_id,
    points: [
      "A real user brief is parsed into slots, decomposed into subtasks and placed in taxonomy tax-v1.",
      "Each task gets a versioned rubric: hard rules, weights and the workflow stage each criterion belongs to.",
      "One task, many comparable runs: every execution of it across agent versions is listed on the same page.",
    ],
    cues: [
      { text: "Requirement and provenance: a REAL brief and how it was parsed.", target: "task-requirement" },
      { text: "Subtasks from the decomposition step.", target: "task-subtasks" },
      { text: "The rubric criteria the judges will score.", target: "task-rubric" },
      { text: "Every run of this task, newest first.", target: "task-executions" },
    ],
  },
  {
    route: "/benchmarks/", stage: "Stage 7", title: "Before and After: Two Real Releases on One Dataset",
    href: (e) => (e.compare_ids?.length ? `/benchmarks/?ids=${e.compare_ids.join(",")}` : "/benchmarks/"),
    evidence: (e) => e.compare_ids?.join(" → "),
    points: [
      "Same dataset version, rubric, judges and scoring version: the difference is attributable to the agent.",
      "The stage matrix shows where it improved: pass rate per workflow stage, first-failure counts in brackets.",
      "Mock simulator runs are hidden from the run list by default; the Mock runs button brings them back.",
    ],
    cues: [
      { text: "Compare the KPI cards: success, quality, hard pass and cost.", target: "run-kpis" },
      { text: "Read the stage matrix from left (oldest release) to right.", target: "stage-matrix" },
    ],
  },
  {
    route: "/benchmarks/", stage: "Stage 7", title: "The Live Release Benchmark: dev, val and hidden",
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
    route: "/failures/", stage: "Stage 8", title: "Failure Attribution on Real Runs",
    href: () => "/failures/",
    points: [
      "Only real agent runs are analysed by default (Real only); mock data is one filter away.",
      "Each failed run counts once, at its first failing stage: Intake, Script, Anchors, Storyboard, Prompts, Tool Calls, Edit Consistency, Assembly.",
      "Root causes are clusters of first failing stage and rule code, each with example executions.",
    ],
    cues: [
      { text: "Root causes: first failing stage × rule, with example runs.", target: "failure-clusters" },
      { text: "The failure taxonomy; click a bar to list its cases.", target: "failure-reasons" },
    ],
  },
  {
    route: "/executions/", stage: "Stages 4-5", title: "One Failed Real Run, Stage by Stage",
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
    route: "/reviews/", stage: "Stage 5", title: "Human Spot Review Overrides the AI",
    href: (e) => (e.review_execution_id ? `/reviews/?id=${e.review_execution_id}` : "/reviews/"),
    evidence: (e) => e.review_execution_id,
    points: [
      "Routed executions wait in the review queue, real agent runs first.",
      "A reviewer passes or fails whole stages; the human verdict becomes final (VERIFIED) and the AI record is kept.",
      "Judge calibration compares AI verdicts with human references on real runs only.",
    ],
    cues: [
      { text: "Judge calibration: agreement, false positives and false negatives.", target: "calibration" },
      { text: "The queue, real runs first (Mock + real on request).", target: "review-queue" },
      { text: "Stage verdicts: confirm or overturn each stage (submitting is not part of the demo).", target: "stage-review" },
    ],
  },
  {
    route: "/datasets/", stage: "Stage 6", title: "Hidden-Split Governance",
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
      { text: "Freeze readiness: hidden references reviewed so far.", target: "freeze-pill" },
    ],
  },
  {
    route: "/improvements/", stage: "Stage 8", title: "Closed-Loop Improvement on the Real Agent",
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
    route: "/workflow/", stage: "Stages 4-7", title: "Real Workflow Releases and Live-Run Safety",
    href: () => "/workflow/",
    points: [
      "Agent releases compared stage by stage from the agent's own reports, re-checked with this platform's rules.",
      "WF-LIVE runs always use project-level mock media; a run stops if the project does not report mock.",
      "Live runs and the text judge are paid calls: they need explicit confirmation and a cost preview.",
    ],
    cues: [{ text: "Stage comparison across real releases.", target: "stage-comparison" }],
  },
  {
    route: "/benchmarks/", stage: "Domain Packs", title: "Beyond Video: the Coding Agent Domain Pack",
    href: (e) => (e.coding_run_ids?.length ? `/benchmarks/?domain=coding_agent&ids=${e.coding_run_ids.join(",")}` : "/benchmarks/?domain=coding_agent"),
    points: [
      "The same eight-stage pipeline evaluates a coding agent through its own Domain Pack.",
      "These runs are deterministic fixtures (MOCK): they show that the platform generalises, not how a real coding agent performs.",
      "New agent types plug in as Domain Packs without changing the platform.",
    ],
    cues: [{ text: "CODE-V1 versus CODE-V2, stage by stage.", target: "stage-matrix" }],
  },
];

const Ctx = createContext<{ open: () => void }>({ open: () => {} });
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
    <Ctx.Provider value={{ open: () => setShow(true) }}>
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
  return (
    <aside role="dialog" aria-label={tr("Guided Demo")} data-testid="demo-drawer"
      className="fixed right-4 bottom-4 z-50 w-[420px] max-w-[calc(100vw-2rem)] max-h-[calc(100vh-2rem)] card shadow-xl fade-in flex flex-col"
      style={{ background: "var(--panel)" }}>
      <div className="flex items-center gap-2 px-4 h-11 border-b hair shrink-0">
        <span className="text-[13.5px] font-semibold">{tr("Guided Demo")}</span>
        <span className="pill text-[11px]" style={{ color: "var(--good)", background: "var(--good-soft)" }}>{tr("offline · $0")}</span>
        <span className="faint text-[12px] num ml-auto">{tr("Step {i} of {n}", { i: step + 1, n: DEMO_STEPS.length })}</span>
        <button className="btn btn-sm btn-ghost" onClick={onClose} aria-label={tr("Close")} data-testid="demo-close">✕</button>
      </div>
      <ol className="flex gap-1 px-4 pt-3 shrink-0" data-testid="demo-steps">
        {DEMO_STEPS.map((s, i) => (
          <li key={i} className="flex-1">
            <button data-testid={`demo-step-${i + 1}`} title={tr(s.title)} aria-label={`${i + 1}. ${tr(s.title)}`} aria-current={i === step ? "step" : undefined} onClick={() => go(i)}
              className="w-full h-7 rounded-md text-[12px] num"
              style={i === step ? { background: "var(--accent)", color: "white", fontWeight: 600 }
                : { background: i < step ? "var(--accent-soft)" : "var(--panel-2)", color: i < step ? "var(--accent)" : "var(--ink-2)" }}>
              {i + 1}
            </button>
          </li>
        ))}
      </ol>
      <div className="px-4 py-3 overflow-auto scroll-thin min-h-0">
        <div className="flex items-center gap-2">
          <span className="tag text-[11px]" data-testid="demo-stage">{tr(cur.stage)}</span>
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
