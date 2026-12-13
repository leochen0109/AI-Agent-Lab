"use client";
/* Guided Demo: an end-to-end walkthrough of the post-training data line (V6 Rev 4: six-page navigation).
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
  real_execution_id?: string | null; reviewed_execution_id?: string | null; real_task_id?: string | null; compare_task_id?: string | null;
  dataset_version_id?: string | null; gap_sub?: string | null; real_runs?: number; demo_runs?: number;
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

// 2026-12-12 V6 Rev 4 (产品优化方案 S11): the walkthrough follows the six-page navigation from top to bottom:
// 总览 → 任务与分类 (B1) → 评分标准 (B2) → 任务执行 (B3 real film) → 数据标注 (B3 labels, review, attribution)
// → 数据集与交付 (B4). Every step opens a real record from GET /api/line/demo-evidence.
export const DEMO_STEPS: DemoStep[] = [
  {
    nav: "/", route: "/", title: "总览：核心主线（Taxonomy · Rubrics · Scaling）与三条支线",
    href: () => "/",
    points: ["PDSA Studio 聚焦“少量真实 Query → 规模化产出高质量 Task（Prompt + 分类 + 100 分 Rubric）”。", "上游生成完全独立于本机视频，下游支线按需接入万镜 Agent 跑测与交付。"],
    cues: [{ text: "主线三步：Taxonomy 分类树 → Rubrics 自动出题 → Scaling 10 进 2–3 漏斗。", target: "v6-flow" },
           { text: "底部三条支线：万镜 Agent 跑测 → 自动标注归因 → 数据集交付。", target: "v6-skills" }],
  },
  {
    nav: "/tasks/", route: "/tasks/", title: "主线 ① · 任务生成树（Taxonomy 10 域 56 叶）",
    href: () => "/tasks/",
    evidence: (e) => e.gap_sub,
    points: ["视频 Taxonomy 含 10 个一级域、56 个叶子，浅色空叶子一目了然。", "为规模化增广明确方向，确保扩充出的任务覆盖全面、不重复堆砌。"],
    cues: [{ text: "查看 10 域 56 叶旭日图与覆盖统计，定位待补缺口。", target: "b1-steps" }],
  },
  {
    nav: "/rubrics/", route: "/rubrics/", title: "主线 ② · 自动化评分标准（Rubrics）",
    href: (e) => (e.real_task_id ? `/rubrics/?task=${e.real_task_id}${e.compare_task_id ? `&cmp=${e.compare_task_id}` : ""}` : "/rubrics/"),
    evidence: (e) => e.real_task_id,
    points: ["纯代码确定性规则按主/次叶子与内容形式自动装配 100 分专属 Rubric。", "解决任务规模化后的评估瓶颈，人工仅需做抽样 Review，无需重新出题。"],
    cues: [{ text: "四步装配：读取类别 → 决定重点 → 生成评分项 → 权重与理由。", target: "b2-steps" },
           { text: "对比不同主类别任务，检查项自动差异化适配。", target: "b2-compare" }],
  },
  {
    nav: "/scaling/", route: "/scaling/", title: "主线 ③ · 规模化增广漏斗（Scaling：1 种子 → 10 候选 → 高质量 Task）",
    href: () => "/scaling/",
    points: ["输入任意种子 Query（默认《第七晚》，可随时换题），批量生成 10 条候选。", "经过去重、完整性、分类一致、可评测性 4 重门禁淘汰低质候选，最终产出 2–3 个配齐 100 分 Rubric 的高质量 Task。"],
    cues: [{ text: "可切换或直接修改任意 User Query 重新运行漏斗。", target: "scaling-input" },
           { text: "查看 1 → 10 → 淘汰 → 2–3 个高质量 Task 的真实漏斗数据。", target: "scaling-funnel" },
           { text: "点击左侧通过/淘汰条目，查看完整 Task 三件套或具体拦截原因。", target: "scaling-detail" }],
  },
  {
    nav: "/executions/", route: "/executions/", title: "支线 ① · 万镜 Agent 环境（跑测考场）",
    href: (e) => (e.real_execution_id ? `/executions/?tab=list&id=${e.real_execution_id}` : "/executions/?tab=list"),
    evidence: (e) => e.real_execution_id,
    points: ["复现产品 Agent 作为跑测环境，将高质量 Task 跑出真实成片与完整 trace 轨迹。"],
    cues: [{ text: "查看万镜 Agent 真实执行记录与成片轨迹。", target: "run-list" }],
  },
  {
    nav: "/labeling/", route: "/labeling/", title: "支线 ② · 标注与归因（三层漏斗 + 责任定位）",
    href: (e) => (e.reviewed_execution_id ? `/labeling/?id=${e.reviewed_execution_id}` : "/labeling/"),
    evidence: (e) => e.reviewed_execution_id,
    points: ["按自动生成的 Rubric 执行三层漏斗标注（硬规则 → 分模态看片 → 复核门禁），精准定位镜头穿帮与失败责任方。"],
    cues: [{ text: "第一层确定性硬规则（零成本）与第二层分模态看片证据。", target: "funnel-l1" },
           { text: "第三层复核结论与入集门禁。", target: "ai-review" }],
  },
  {
    nav: "/datasets/", route: "/datasets/", title: "支线 ③ · 数据集交付（版本与 Harbor 导出）",
    href: () => "/datasets/?tab=harbor",
    points: ["通过门禁的样本建版并导出标准任务包（Harbor / JSONL），交付算法团队做 Post-training Scaling。"],
    cues: [{ text: "四步查看闭环样本导出、校验与效果推演。", target: "harbor-steps" }],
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
  const ev = useApi<DemoEvidence>("/line/demo-evidence");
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
