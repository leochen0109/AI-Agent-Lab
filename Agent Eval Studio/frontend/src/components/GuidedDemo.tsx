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
    nav: "/", route: "/", title: "后训练闭环总览：任务、环境、评测三样多样性",
    href: () => "/",
    points: ["Eval Studio 负责任务和评测，并调度视频 Agent 作为真实执行环境。", "真实数据和演示数据分开统计，演示数据不进入正式数据集。"],
    cues: [{ text: "四个数字：正式任务、真实成片、已完成标注、最新正式数据集。", target: "v6-kpis" },
           { text: "闭环五步，从上到下就是接下来的演示顺序。", target: "v6-flow" },
           { text: "四个 Skill：版本号写进每条产出记录。", target: "v6-skills" }],
  },
  {
    nav: "/tasks/", route: "/tasks/", title: "B1 分类与任务派生：真实需求 → 视频 Taxonomy（10 域 56 叶）→ 主叶子和其他叶子 → 缺口 → 派生",
    href: () => "/tasks/",
    evidence: (e) => e.gap_sub,
    points: ["视频 Taxonomy 采用 3DCodeFactory 的结构：10 个一级域、56 个叶子，叶子编号可以对照开源仓库核对。", "每个任务按画面主体多标签打标，另有一个内容形式决定评分标准的叙事重点。", "派生的任务先进草稿，确认后才能跑成片、进数据集。"],
    cues: [{ text: "五步按顺序点：先看真实需求语料。", target: "b1-steps" },
           { text: "第 3 步：每条需求的主类别、辅类别和理由。", target: "b1-steps" },
           { text: "第 4、5 步：看缺口，现场派生新任务（不雷同、进草稿）。", target: "b1-steps" }],
  },
  {
    nav: "/rubrics/", route: "/rubrics/", title: "B2 评分标准：主类别决定评分重点",
    href: (e) => (e.real_task_id ? `/rubrics/?task=${e.real_task_id}${e.compare_task_id ? `&cmp=${e.compare_task_id}` : ""}` : "/rubrics/"),
    evidence: (e) => e.real_task_id,
    points: ["物件类重点查商品外观和卖点，剧情类重点查情节完整和转折。", "每一项都写明为什么查、为什么是这个权重，合计 100；成片项按真实画面和声音计分。"],
    cues: [{ text: "四步：读取类别 → 决定重点 → 生成评分项 → 权重与理由。", target: "b2-steps" },
           { text: "逐项看「为什么查」和「为什么是这个权重」。", target: "b2-table" },
           { text: "下方是另一个主类别的任务，评分重点不同。", target: "b2-compare" }],
  },
  {
    nav: "/executions/", route: "/executions/", title: "B3 任务执行：视频 Agent 真实执行，产出带声音的成片",
    href: (e) => (e.real_execution_id ? `/executions/?tab=list&id=${e.real_execution_id}` : "/executions/?tab=list"),
    evidence: (e) => e.real_execution_id,
    points: ["真实成片模式需要明确开启：先估算费用，单条超过 ¥100 需要确认。", "成片、执行轨迹和费用都能看到；离线测试仍用模拟媒体。"],
    cues: [{ text: "执行记录：真实数据与演示数据分开标识。", target: "run-list" },
           { text: "成片与执行轨迹（每个片段的 HappyWan 调用都有记录）。", target: "run-detail" }],
  },
  {
    nav: "/labeling/", route: "/labeling/", title: "B3 数据标注：三层漏斗 + AI 复核",
    href: (e) => (e.reviewed_execution_id ? `/labeling/?id=${e.reviewed_execution_id}` : "/labeling/"),
    evidence: (e) => e.reviewed_execution_id,
    points: ["第一层确定性硬规则零成本；第二层按任务评分标准分模态标注；第三层复核队列与入集门禁。",
             "每条标注都有结论、带镜头号或时间戳的证据、失败归因环节和置信度。"],
    cues: [{ text: "第一层：可播放、时长、画幅、音轨、流程、节奏、空泛词。", target: "funnel-l1" },
           { text: "第二层：qwen4-max 评文本与轨迹，qwen3.8-omni-flash 评成片画面和声音。", target: "funnel-l2" },
           { text: "第三层：AI 复核给出维持或改判，以及理由。", target: "ai-review" }],
  },
  {
    nav: "/labeling/", route: "/labeling/", title: "失败归因：Agent 流程写坏，还是底层模型没做好",
    href: () => "/labeling/?tab=attr",
    points: ["按环节和责任方统计，点击环节筛选到具体失败项和证据。", "真实数据和演示数据分开统计。"],
    cues: [{ text: "按责任方和环节的统计。", target: "attr-owners" }],
  },
  {
    nav: "/datasets/", route: "/datasets/", title: "入集门禁与正式数据集版本",
    href: (e) => (e.dataset_version_id ? `/datasets/?v=${e.dataset_version_id}` : "/datasets/"),
    evidence: (e) => e.dataset_version_id,
    points: ["没有完成标注和复核的样本不能进入正式版本，也不能导出；演示数据永远不进。", "版本只增不改。"],
    cues: [{ text: "门禁：每条样本能不能入集、为什么。", target: "gate" }],
  },
  {
    nav: "/datasets/", route: "/datasets/", title: "B4 通过 Harbor 交给模型团队",
    href: () => "/datasets/?tab=harbor",
    points: ["第 1、2 步是真实数据：入集样本导出为 Harbor 任务包和轨迹，并通过格式与 Mock 运行校验。",
             "第 3、4 步没有真实训练结果，用演示数据并明确标注。"],
    cues: [{ text: "四步依次点开：闭环走通 → 导出 → 模型团队使用 → 效果对比。", target: "harbor-steps" }],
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
