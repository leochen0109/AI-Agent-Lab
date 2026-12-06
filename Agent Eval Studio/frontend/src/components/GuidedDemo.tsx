"use client";
/* spec v5.0 S5-1: a 5-step guided walkthrough for a 3-minute executive demo.
   Pure navigation and talking points: it calls no API, so it is offline and costs nothing. */
import React, { createContext, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useT } from "@/lib/i18n";

export type DemoStep = { href: string; route: string; title: string; points: string[]; click: string };

export const DEMO_STEPS: DemoStep[] = [
  {
    href: "/?milestones=1", route: "/", title: "Executive Overview & Workflow-Only Boundary",
    points: [
      "We score the agent's workflow (intake, script, anchors, storyboard, prompts, tools, edits, assembly), not the video model's aesthetics.",
      "The Workflow Impact strip shows the headline leap between the first and the latest real workflow run.",
      "Milestones only keeps the trend uncluttered; All runs brings every debug run back. Nothing is deleted.",
    ],
    click: "Point at the Workflow Impact strip, then flip Milestones / All runs on the trend card.",
  },
  {
    href: "/playground/", route: "/playground/", title: "Live Playground: 8-Stage Video Workflow Run",
    points: [
      "Pick a preset prompt and run Mock V1 and Mock V2 side by side: deterministic, offline, $0.",
      "Each run walks the eight pipeline stages live, from requirement to verdict.",
      "Mock runs are demo data, never evidence about the real agent.",
    ],
    click: "Choose a preset, select Mock V1 and Mock V2, press Run.",
  },
  {
    href: "/executions/", route: "/executions/", title: "Stage Trace & First-Failing-Stage Attribution",
    points: [
      "Open a failed execution: the trace shows every stage, tool call and parameter.",
      "The verdict blames the earliest failing stage, so the fix goes where the problem starts.",
      "Raw executions and annotations are append-only; a human review overrides without rewriting them.",
    ],
    click: "Filter by a failure category and open one execution.",
  },
  {
    href: "/workflow/", route: "/workflow/", title: "Real Workflow Stage Comparison & Spot Review",
    points: [
      "Real agent runs (real LLM, mocked media) compared stage by stage across releases.",
      "Unknown anchor references, shot cleanliness and edit consistency are checked by independent rules.",
      "Spot review lets a person confirm or overturn shots; the agent's own judge is shown for reference only.",
    ],
    click: "Compare two releases, then open the spot review sample.",
  },
  {
    href: "/benchmarks/?domain=coding_agent", route: "/benchmarks/", title: "Multi-Domain Proof: Coding Agent CODE-V1 vs CODE-V2",
    points: [
      "The same eight-stage pipeline evaluates a coding agent through its own Domain Pack.",
      "CODE-V1 carries deliberate faults, CODE-V2 fixes them: the comparison shows which stages improved.",
      "New agent types plug in as Domain Packs without changing the platform.",
    ],
    click: "Select CODE-V1 and CODE-V2 and compare.",
  },
];

const Ctx = createContext<{ open: () => void }>({ open: () => {} });
export const useGuidedDemo = () => useContext(Ctx);

export function GuidedDemoProvider({ children }: { children: React.ReactNode }) {
  const [show, setShow] = useState(false);
  const [step, setStep] = useState(0);
  useEffect(() => {
    try { const s = Number(localStorage.getItem("ldps-demo-step")); if (s >= 0 && s < DEMO_STEPS.length) setStep(s); } catch {}
  }, []);
  useEffect(() => { try { localStorage.setItem("ldps-demo-step", String(step)); } catch {} }, [step]);
  return (
    <Ctx.Provider value={{ open: () => setShow(true) }}>
      {children}
      {show && <DemoDrawer step={step} setStep={setStep} onClose={() => setShow(false)} />}
      {show && <Spotlight step={step + 1} />}
    </Ctx.Provider>
  );
}

/** spec v5.1 UI51-5: while the demo is open, ring the active step's primary card (elements marked data-demo-target="n").
 *  Pages render after navigation and data loads, so the ring follows DOM changes; closing the demo removes it. */
function Spotlight({ step }: { step: number }) {
  useEffect(() => {
    const apply = () => {
      document.querySelectorAll(".demo-focus").forEach((el) => { if (el.getAttribute("data-demo-target") !== String(step)) el.classList.remove("demo-focus"); });
      document.querySelectorAll(`[data-demo-target="${step}"]`).forEach((el) => el.classList.add("demo-focus"));
    };
    apply();
    const mo = new MutationObserver(apply);
    mo.observe(document.body, { childList: true, subtree: true });
    return () => { mo.disconnect(); document.querySelectorAll(".demo-focus").forEach((el) => el.classList.remove("demo-focus")); };
  }, [step]);
  return null;
}

export function GuidedDemoButton({ className = "btn btn-sm", testId = "demo-open" }: { className?: string; testId?: string }) {
  const tr = useT();
  const { open } = useGuidedDemo();
  return <button className={className} data-testid={testId} onClick={open} title={tr("3-minute guided demo, offline, $0")}>▶ {tr("Guided Demo")}</button>;
}

function DemoDrawer({ step, setStep, onClose }: { step: number; setStep: (n: number) => void; onClose: () => void }) {
  const tr = useT();
  const router = useRouter();
  const path = usePathname() || "/";
  const go = (i: number) => { setStep(i); router.push(DEMO_STEPS[i].href); };
  const cur = DEMO_STEPS[step];
  const here = path === cur.route || (cur.route !== "/" && path.startsWith(cur.route.replace(/\/$/, "")));
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <aside role="dialog" aria-label={tr("Guided Demo")} data-testid="demo-drawer"
      className="fixed right-4 bottom-4 z-50 w-[380px] max-w-[calc(100vw-2rem)] card shadow-xl fade-in"
      style={{ background: "var(--panel)" }}>
      <div className="flex items-center gap-2 px-4 h-11 border-b hair">
        <span className="text-[13.5px] font-semibold">{tr("Guided Demo")}</span>
        <span className="pill text-[11px]" style={{ color: "var(--good)", background: "var(--good-soft)" }}>{tr("offline · $0")}</span>
        <span className="faint text-[12px] num ml-auto">{tr("Step {i} of {n}", { i: step + 1, n: DEMO_STEPS.length })}</span>
        <button className="btn btn-sm btn-ghost" onClick={onClose} aria-label={tr("Close")} data-testid="demo-close">✕</button>
      </div>
      <ol className="flex gap-1 px-4 pt-3" data-testid="demo-steps">
        {DEMO_STEPS.map((s, i) => (
          <li key={i} className="flex-1">
            <button data-testid={`demo-step-${i + 1}`} title={tr(s.title)} onClick={() => go(i)}
              className="w-full h-7 rounded-md text-[12px] num"
              style={i === step ? { background: "var(--accent)", color: "white", fontWeight: 600 }
                : { background: i < step ? "var(--accent-soft)" : "var(--panel-2)", color: i < step ? "var(--accent)" : "var(--ink-2)" }}>
              {i + 1}
            </button>
          </li>
        ))}
      </ol>
      <div className="px-4 py-3">
        <div className="text-[14px] font-semibold leading-snug" data-testid="demo-title">{tr(cur.title)}</div>
        <ul className="mt-2 space-y-1.5 text-[12.5px] list-disc pl-4" style={{ color: "var(--ink-2)" }}>
          {cur.points.map((p) => <li key={p}>{tr(p)}</li>)}
        </ul>
        <div className="mt-2 text-[12px] faint">{tr("On screen")}: {tr(cur.click)}</div>
      </div>
      <div className="flex items-center gap-2 px-4 pb-3">
        <button className="btn btn-sm" disabled={step === 0} onClick={() => go(step - 1)} data-testid="demo-prev">← {tr("Back")}</button>
        {!here && <button className="btn btn-sm" onClick={() => go(step)} data-testid="demo-go">{tr("Open this page")}</button>}
        <span className="flex-1" />
        {step < DEMO_STEPS.length - 1
          ? <button className="btn btn-sm btn-primary" onClick={() => go(step + 1)} data-testid="demo-next">{tr("Next")} →</button>
          : <button className="btn btn-sm btn-primary" onClick={() => { setStep(0); onClose(); }} data-testid="demo-finish">{tr("Finish")}</button>}
      </div>
    </aside>
  );
}
