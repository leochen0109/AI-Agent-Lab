"use client";
/* Improvement Tracker (spec v5.3 + UI redesign 2026-12-07). Two tabs: the closed loop (default) and the manual records.
   The closed loop reads dev-split failures only and promotes a candidate only when dev rises with no val regression. */
import Link from "next/link";
import React, { useEffect, useState } from "react";
import { Card, DomainSelect, Empty, ErrorBox, Field, Loading, PageHead, Status, Tabs, Toast } from "@/components/ui";
import { api, ago, fx, pct, setQuery, short, useApi, useQuery } from "@/lib/api";
import { useLang, useT } from "@/lib/i18n";
import { ModelSelector } from "@/components/ModelSelector";
import { useFocus } from "@/lib/focus";

// 2026-12-08 IA: an improvement record is named by what it fixes, not by its build hash and rule codes
const FAULT_NAME: Record<string, string> = {
  crowded: "Crowded shots", total_off: "Total length off target", line_long: "Line longer than its shot",
  unknown_ref: "Unknown references", bad_enum: "Invalid camera values", prompt_copy: "Prompt copies the action",
  ignore_settings: "Requested settings dropped", stale_miss: "Stale marks missed", forbidden_tool: "Forbidden tool used",
  tool_fail: "Tool call failed",
};
function useRecordTitle() {
  const tr = useT();
  const f = useFocus();
  const byKey = (k?: string) => Object.values(f?.names || {}).find((n) => n.key === k)?.display;
  return (r: any) => {
    const faults: string[] = (r.evidence?.patch?.changes || []).map((c: any) => c.fault).filter(Boolean);
    if (!faults.length) return tr(r.title);
    return `${byKey(r.before_agent_version) || r.before_agent_version} · ${tr("Fix")}: ${[...new Set(faults)].map((x) => tr(FAULT_NAME[x] || x)).join(" + ")}`;
  };
}

const FLOW = ["proposed", "accepted", "implemented", "verified"];
// the generic fallback text analysis.suggest writes when it has no template for a failure category
const PLACEHOLDERS = ["人工分析代表性样本后制定方案。"];
const isPlaceholder = (r: any) => r.proposed_by === "ai-template" && (!r.proposal?.trim() || PLACEHOLDERS.includes(r.proposal.trim()));

export default function Improvements() {
  const tr = useT();
  const q = useQuery();
  const tab = (q.get("tab") === "records" ? "records" : "auto") as "auto" | "records";
  const domain = q.get("domain") || "video_agent";          // one Domain Pack at a time
  const { data, error, reload } = useApi<any[]>(q.ready ? `/improvements?domain_id=${domain}` : null);
  const runs = useApi<any[]>(q.ready ? `/benchmarks?domain_id=${domain}` : null);
  const [toast, setToast] = useState<string>();
  const [adding, setAdding] = useState(false);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const label = (rid?: string) => runs.data?.find((r) => r.id === rid);
  const manual = data.filter((d) => d.proposed_by !== "ai-auto");
  const regressions = data.filter((d) => Object.keys(d.outcome?.regressed_categories || {}).length || (d.outcome?.regressed_tasks || []).length
    || d.status === "rejected_regression");
  const summary: [string, number, string?][] = [
    ...FLOW.map((s) => [s, data.filter((d) => d.status === s).length] as [string, number]),
    ["promoted", data.filter((d) => d.status === "promoted").length],
    ["With regressions", regressions.length, regressions.length ? "var(--bad)" : undefined],
  ];

  return (
    <div className="fade-in">
      <PageHead title={tr("Improvement Tracker")} sub={tr("Benchmark failures → proposals → accepted changes → verified on the next version, with regressions surfaced.")}
        right={<><DomainSelect value={domain} testId="imp-domain" extra={{ cycle: null }} />
          <button className="btn" onClick={() => { setQuery({ tab: "records" }, true); setAdding(!adding); }} data-testid="manual-record-btn">{tr("＋ Manual record")}</button></>} />
      <div className="card px-4 py-2 mb-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12.5px]" data-testid="imp-summary">
        {summary.map(([s, n, c]) => (
          <span key={s} className="inline-flex items-baseline gap-1.5"><span className="muted">{tr(s)}</span>
            <span className="num font-semibold text-[14px]" style={c ? { color: c } : undefined}>{n}</span></span>
        ))}
      </div>
      <div className="mb-3" data-testid="imp-tabs">
        <Tabs value={tab} onChange={(v) => setQuery({ tab: v === "records" ? "records" : null }, true)}
          items={[["auto", tr("Auto-Improve")], ["records", <span key="r">{tr("Records")} <span className="num faint">{manual.length}</span></span>]]} />
      </div>
      {tab === "auto" ? <AutoCycle runs={runs.data || []} onDone={() => reload()} /> : (
        <>
          {adding && <NewRecord runs={runs.data || []} onDone={() => { setAdding(false); reload(); setToast(tr("Recorded.")); }} />}
          <Card pad={false} attrs={{ "data-testid": "records-list" }}>
            {manual.map((r) => <Record key={r.id} r={r} runs={runs.data || []} label={label} onChange={(m) => { setToast(m); reload(); }} />)}
            {!manual.length && <Empty>{tr("No improvement records. Open a benchmark run and click “Suggest improvements”.")}</Empty>}
          </Card>
        </>
      )}
      <Toast msg={toast} onDone={() => setToast(undefined)} />
    </div>
  );
}

/** One record as a single line; click to expand problem, proposal and verification. */
function Record({ r, runs, label, onChange }: { r: any; runs: any[]; label: (id?: string) => any; onChange: (m: string) => void }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const [after, setAfter] = useState("");
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(r.proposal || "");
  const [err, setErr] = useState<Error>();
  const before = label(r.before_run_id);
  const aft = label(r.after_run_id);
  const o = r.outcome || {};
  const placeholder = isPlaceholder(r);
  const patch = async (body: any, msg: string) => {
    setErr(undefined);
    try { await api(`/improvements/${r.id}`, { method: "PATCH", body }); onChange(msg); } catch (e: any) { setErr(e); }
  };
  const candidates = runs.filter((x) => x.status === "done" && x.id !== r.before_run_id && (!before || x.dataset_version_id === before.dataset_version_id));
  const title = useRecordTitle();
  const regCats = Object.entries<number>(o.regressed_categories || {});
  const impCats = Object.entries<number>(o.improved_categories || {});
  return (
    <div className="border-b hair last:border-b-0" data-testid="record-row">
      <button className="w-full flex items-center gap-2 px-4 py-2 text-left hover:bg-[var(--panel-2)]" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="faint text-[11px] w-3">{open ? "▾" : "▸"}</span>
        <span className="text-[13px] font-medium truncate flex-1 min-w-0" title={`${r.title} · ${r.id}`}>{title(r)}</span>
        {placeholder && <span className="pill text-[10.5px]" data-testid="placeholder-badge" style={{ color: "var(--warn)", background: "var(--warn-soft)" }}>{tr("Template placeholder")}</span>}
        <Status s={r.status} />
        <span className="text-[11.5px] faint whitespace-nowrap hidden md:inline" title={`${r.before_agent_version || "–"} → ${r.after_agent_version || "–"}`}>{r.after_run_id ? tr("verified by a later run") : tr("awaiting verification run")}</span>
        {o.success_rate && <span className="num text-[12px] whitespace-nowrap" style={{ color: o.success_rate[1] > o.success_rate[0] ? "var(--good)" : o.success_rate[1] < o.success_rate[0] ? "var(--bad)" : undefined }}>
          {pct(o.success_rate[0], 0)} → {pct(o.success_rate[1], 0)}</span>}
        <span className="faint text-[11.5px] whitespace-nowrap">{ago(r.created_at)}</span>
      </button>
      {open && (
        <div className="px-4 pb-3 pt-1 grid grid-cols-1 xl:grid-cols-[1fr_1fr_1.1fr] gap-4">
          <div>
            <div className="text-[11.5px] faint mb-1">{tr("Problem")}</div>
            <div className="text-[13px]">{tr(r.problem)}</div>
            {r.evidence?.execution_ids?.length > 0 && (
              <div className="flex flex-wrap gap-1 mt-2">
                {r.evidence.execution_ids.map((e: string) => <Link key={e} href={`/executions/?id=${e}`} className="tag mono hover:underline">{short(e)}</Link>)}
              </div>
            )}
            <div className="text-[11.5px] faint mt-2">{tr("by {p} · {t}", { p: r.proposed_by, t: ago(r.created_at) })}{r.decided_by ? tr(" · decided by {d}", { d: r.decided_by }) : ""}</div>
          </div>
          <div>
            <div className="text-[11.5px] faint mb-1">{tr("Proposal")}</div>
            {editing ? (
              <>
                <textarea className="textarea text-[13px]" rows={3} value={text} onChange={(e) => setText(e.target.value)} />
                <div className="flex gap-2 mt-2">
                  <button className="btn btn-sm btn-primary" disabled={!text.trim()} onClick={() => { setEditing(false); patch({ proposal: text.trim() }, tr("Proposal saved.")); }}>{tr("Save")}</button>
                  <button className="btn btn-sm" onClick={() => { setEditing(false); setText(r.proposal || ""); }}>{tr("Cancel")}</button>
                </div>
              </>
            ) : <div className="text-[13px]" style={placeholder ? { color: "var(--ink-3)" } : undefined}>{tr(r.proposal)}</div>}
            {placeholder && !editing && r.status === "proposed" && <div className="text-[11.5px] mt-1" style={{ color: "var(--warn)" }}>{tr("A generic template, not a real plan: write the proposal before accepting it.")}</div>}
            {!editing && (
              <div className="flex flex-wrap gap-2 mt-3">
                {r.status === "proposed" && <>
                  <button className="btn btn-sm btn-primary" disabled={placeholder} data-testid="accept-btn"
                    title={placeholder ? tr("A template placeholder cannot be accepted: edit the proposal first") : undefined}
                    onClick={() => patch({ status: "accepted", decided_by: "reviewer" }, tr("Accepted."))}>{tr("Accept")}</button>
                  <button className="btn btn-sm" onClick={() => setEditing(true)} data-testid="edit-proposal-btn">{tr("Edit proposal")}</button>
                  <button className="btn btn-sm" onClick={() => patch({ status: "rejected", decided_by: "reviewer" }, tr("Rejected."))}>{tr("Ignore / reject")}</button>
                </>}
                {r.status === "accepted" && <button className="btn btn-sm" onClick={() => patch({ status: "implemented" }, tr("Marked implemented."))}>{tr("Mark implemented")}</button>}
              </div>
            )}
          </div>
          <div className="rounded-lg p-3" style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}>
            <div className="text-[11.5px] faint mb-1">{tr("Verification")}</div>
            <div className="flex items-center gap-2 text-[13px]">
              <span className="mono text-[12px]">{r.before_agent_version || "–"}</span><span className="faint">→</span>
              {r.after_agent_version ? <span className="mono text-[12px]">{r.after_agent_version}</span> : <span className="text-[12px] faint">{tr("awaiting verification run")}</span>}
            </div>
            {o.success_rate ? (
              <>
                <div className="grid grid-cols-3 gap-2 mt-2">
                  <Delta l={tr("Success")} a={o.success_rate[0]} b={o.success_rate[1]} f={(v) => pct(v)} />
                  <Delta l={tr("Quality")} a={o.avg_quality[0]} b={o.avg_quality[1]} f={(v) => fx(v)} />
                  <div><div className="text-[11px] faint">{tr("Regression")}</div><div className="text-[15px] font-semibold num" style={{ color: o.regression_rate ? "var(--bad)" : "var(--good)" }}>{pct(o.regression_rate)}</div></div>
                </div>
                {impCats.length > 0 && <div className="text-[12px] mt-2"><span style={{ color: "var(--good)" }}>{tr("▲ improved")}</span> {impCats.map(([c, d]) => `${tr(c)} +${pct(d, 0)}`).join(" · ")}</div>}
                {regCats.length > 0 && <div className="text-[12px] mt-1"><span style={{ color: "var(--bad)" }}>{tr("▼ regressed")}</span> {regCats.map(([c, d]) => `${tr(c)} ${pct(d, 0)}`).join(" · ")}</div>}
                {o.regressed_tasks?.length > 0 && <div className="text-[12px] mt-1" style={{ color: "var(--bad)" }}>{tr("{n} task(s) passed before and fail now", { n: o.regressed_tasks.length })}</div>}
                {before && aft && <Link className="btn btn-sm mt-2" href={`/benchmarks/?ids=${before.id},${aft.id}`}>{tr("Compare runs →")}</Link>}
              </>
            ) : (
              <div className="flex gap-2 mt-2">
                <select className="select" value={after} onChange={(e) => setAfter(e.target.value)} aria-label={tr("Verification run")}>
                  <option value="">{tr("Pick the benchmark run after the change…")}</option>
                  {candidates.map((x) => <option key={x.id} value={x.id}>{x.name} · {pct(x.metrics?.success_rate, 0)}</option>)}
                </select>
                <button className="btn btn-sm" disabled={!after} onClick={() => patch({ after_run_id: after, decided_by: "reviewer" }, tr("Verified against the new run."))}>{tr("Verify")}</button>
              </div>
            )}
            <ErrorBox error={err} />
          </div>
        </div>
      )}
    </div>
  );
}

function Delta({ l, a, b, f }: { l: string; a: number; b: number; f: (v: number) => string }) {
  const tr = useT();
  const up = b > a;
  return (
    <div>
      <div className="text-[11px] faint">{l}</div>
      <div className="text-[15px] font-semibold num">{f(b)} <span className="text-[11px]" style={{ color: up ? "var(--good)" : b < a ? "var(--bad)" : "var(--ink-3)" }}>{up ? "▲" : b < a ? "▼" : "="} {f(Math.abs(b - a))}</span></div>
      <div className="text-[11px] faint num">{tr("was {v}", { v: f(a) })}</div>
    </div>
  );
}

function NewRecord({ runs, onDone }: { runs: any[]; onDone: () => void }) {
  const tr = useT();
  const [title, setTitle] = useState("");
  const [problem, setProblem] = useState("");
  const [proposal, setProposal] = useState("");
  const [run, setRun] = useState("");
  const [err, setErr] = useState<Error>();
  async function save() {
    try {
      const r = runs.find((x) => x.id === run);
      await api("/improvements", { body: { title, problem, proposal, before_run_id: run || null, before_agent_version: r?.agent_key || "" } });
      onDone();
    } catch (e: any) { setErr(e); }
  }
  return (
    <Card title={tr("Manual improvement record")} className="mb-3">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <Field label={tr("Title")}><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
        <Field label={tr("Baseline benchmark run")}>
          <select className="select" value={run} onChange={(e) => setRun(e.target.value)}>
            <option value="">(none)</option>{runs.filter((x) => x.status === "done").map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </Field>
        <Field label={tr("Problem")}><textarea className="textarea" rows={2} value={problem} onChange={(e) => setProblem(e.target.value)} /></Field>
        <Field label={tr("Proposal")}><textarea className="textarea" rows={2} value={proposal} onChange={(e) => setProposal(e.target.value)} /></Field>
      </div>
      <ErrorBox error={err} />
      <button className="btn btn-primary mt-3" disabled={!title.trim()} onClick={save}>{tr("Save")}</button>
    </Card>
  );
}


/* spec v5.3 E53-1: Stage 8 as a closed loop. Mock agents run the whole loop; a real agent gets a proposed patch. */
const CYCLE_TONE: Record<string, [string, string]> = {
  promoted: ["var(--good)", "var(--good-soft)"], rejected_regression: ["var(--bad)", "var(--bad-soft)"],
  rejected_no_gain: ["var(--warn)", "var(--warn-soft)"], proposed_patch: ["var(--accent)", "var(--accent-soft)"],
  baseline: ["var(--ink-2)", "var(--panel-2)"],
};
const REAL_SOURCES = ["live_workflow", "imported_report", "live_full"];

/** Failed tasks of a finished run (from its metrics), and whether it came from a real agent rather than the mock. */
const failedOf = (r: any) => {
  const m = r.metrics || {};
  if (m.tasks == null || m.success_rate == null) return 0;
  return Math.max(0, m.tasks - Math.round(m.success_rate * m.tasks));
};
/** The splits the closed loop actually uses on this run: only dev and val take part; a run without val has no val gate. */
const loopSplits = (r?: any): string[] => ((r?.splits as string[] | undefined) || ["dev", "val"]).filter((x) => x === "dev" || x === "val");
const isReal = (r: any) => Object.keys(r.execution_source_summary?.sources || {}).some((s) => REAL_SOURCES.includes(s));

function AutoCycle({ runs, onDone }: { runs: any[]; onDone: () => void }) {
  const tr = useT();
  const { lang } = useLang();
  const cycles = useApi<any[]>("/improvements/cycles");
  // finished runs with stage metrics (workflow or coding); auto-improvement candidates are results, not baselines
  const pool = runs.filter((r) => r.status === "done" && r.metrics?.workflow && !/^AUTO-IMP-/.test(r.label || ""));
  // default: the most recent run that still has failures, real (live / imported) before mock
  const smart = [...pool].filter((r) => failedOf(r) > 0).sort((a, b) => Number(isReal(b)) - Number(isReal(a)) || b.created_at - a.created_at)[0];
  const [rid, setRid] = useState("");
  const [iters, setIters] = useState(2);
  const [model, setModel] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [last, setLast] = useState<any>();
  const q = useQuery();
  const [pickCycle, setPickCycle] = useState("");
  // ?cycle=<id> (Guided Demo, shared links): show that cycle and its baseline run
  const urlCycle = q.ready ? q.get("cycle") || "" : "";
  useEffect(() => { if (urlCycle) setPickCycle(urlCycle); }, [urlCycle]);
  useEffect(() => {
    const c = urlCycle && (cycles.data || []).find((x: any) => x.cycle_id === urlCycle);
    if (c && pool.some((r) => r.id === c.baseline_run_id)) setRid(c.baseline_run_id);
  }, [urlCycle, cycles.data]); // eslint-disable-line
  const chosen = rid || smart?.id || pool[0]?.id || "";
  const run = pool.find((r) => r.id === chosen);
  const nothing = !!run && failedOf(run) === 0;
  async function go() {
    setErr(undefined); setBusy(true);
    try {
      const out = await api("/improvements/auto-cycle", { body: { benchmark_run_id: chosen, max_iters: iters, improver_model: model, budget_cap_usd: 2.0, lang } });
      setLast(out); setPickCycle(""); cycles.reload(); onDone();
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  const history: any[] = (cycles.data || []).filter((c: any) => runs.some((r) => r.id === c.baseline_run_id));   // this domain only
  const shown = (pickCycle && history.find((c) => c.cycle_id === pickCycle)) || last || history[0];
  const hasVal = loopSplits(run).includes("val");
  const steps = ["1. Read dev-split failures", hasVal ? "2. Patch, re-run dev + val" : "2. Patch, re-run dev (this run has no val split)",
    hasVal ? "3. Promote only without regression" : "3. Promote if dev rises (no val gate)"];
  return (
    <Card attrs={{ "data-testid": "auto-cycle-card" }} title={tr("Closed-Loop Auto-Improve")}
      sub={tr(hasVal ? "Dev-split failures only → structured patch → candidate run on dev + val → promoted only if dev rises and no val task regresses."
        : "Dev-split failures only → structured patch → candidate run on dev → promoted if dev rises. This run has no val split, so a val regression cannot be checked.")}>
      <div className="flex flex-wrap items-center gap-1.5 mb-3 text-[12px]" data-testid="auto-cycle-steps" data-demo-target="auto-cycle-steps">
        {steps.map((s, i) => (
          <React.Fragment key={s}>
            {i > 0 && <span className="faint">→</span>}
            <span className="rounded-md px-2.5 py-1" style={{ background: "var(--accent-soft)", color: "var(--accent)" }}>{tr(s)}</span>
          </React.Fragment>
        ))}
      </div>
      <div className="flex flex-wrap items-start gap-3" data-testid="auto-cycle-controls">
        <div className="min-w-0 flex-[1.4_1_240px]">
          <label htmlFor="auto-cycle-run" className="block text-[12px] muted mb-1 h-[18px]">{tr("Baseline run")}</label>
          <select id="auto-cycle-run" className="select" value={chosen} onChange={(e) => setRid(e.target.value)} data-testid="auto-cycle-run">
            {pool.map((r) => {
              const f = failedOf(r);
              return <option key={r.id} value={r.id}>{r.label} · {r.dataset || r.name} · {pct(r.metrics?.success_rate, 0)}{isReal(r) ? ` · ${tr("real")}` : ` · ${tr("mock")}`}
                {f ? ` · ${tr("{n} failed", { n: f })}` : ` · ${tr("no failures to improve")}`}</option>;
            })}
          </select>
        </div>
        <div className="w-[110px] shrink-0">
          <label htmlFor="auto-cycle-iters" className="block text-[12px] muted mb-1 h-[18px]">{tr("Max iterations")}</label>
          <select id="auto-cycle-iters" className="select" value={iters} onChange={(e) => setIters(Number(e.target.value))} data-testid="auto-cycle-iters">
            {[1, 2, 3].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </div>
        <div className="min-w-0 flex-[1_1_240px]"><ModelSelector role="improver_model" variant="field" onChange={setModel} /></div>
        <div className="max-w-full">
          <div className="mb-1 h-[18px]" aria-hidden="true" />
          <button className="btn btn-primary max-w-full" disabled={busy || !chosen || nothing} onClick={go} data-testid="auto-cycle-run-btn"
            title={nothing ? tr("This run has no failed task: nothing to improve") : undefined}>
            {busy ? tr("Running…") : `▶ ${tr("Run closed-loop self-improvement")}`}</button>
        </div>
      </div>
      {nothing && <div className="text-[12px] mt-2" data-testid="auto-cycle-nothing" style={{ color: "var(--warn)" }}>{tr("This run has no failed task: nothing to improve. Pick a run with failures.")}</div>}
      {run && isReal(run) && !nothing && <div className="text-[12px] mt-2 muted">{tr("A real agent is not changed here: the cycle proposes a patch for engineering, verified against its next live run.")}</div>}
      <div className="text-[11.5px] faint mt-2">{tr("Offline mock agents improve for $0 with deterministic rules; the improver model is called only online, within the budget cap. Hidden and val prompts are never shown to the improver.")}</div>
      <ErrorBox error={err} />
      <div className="mt-4 pt-3 border-t hair">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <span className="text-[13px] font-semibold">{tr("Cycle timeline")}</span>
          {history.length > 0 && (
            <select className="select w-auto max-w-full text-[12px]" value={shown?.cycle_id || ""} onChange={(e) => setPickCycle(e.target.value)} data-testid="cycle-history" aria-label={tr("Cycle history")}>
              {history.map((c) => <option key={c.cycle_id} value={c.cycle_id}>{new Date((c.created_at || 0) * 1000).toLocaleString()} · {c.iterations?.[0]?.label} · {tr("{n} iteration(s)", { n: (c.iterations?.length || 1) - 1 })}</option>)}
            </select>
          )}
        </div>
        {shown ? <CycleTimeline c={shown} /> : <Empty>{tr("No cycle yet: pick a baseline run with failures and run the loop.")}</Empty>}
      </div>
    </Card>
  );
}

function CycleTimeline({ c }: { c: any }) {
  const tr = useT();
  const its: any[] = c.iterations || [];
  const d = (a?: number | null, b?: number | null) => (a == null || b == null ? null : Math.round((b - a) * 100));
  const sign = (n: number | null) => (n === null ? "" : `${n >= 0 ? "+" : ""}${n}%`);
  const hasVal = loopSplits(c).includes("val");
  return (
    <div data-testid="cycle-timeline" data-demo-target="cycle-timeline">
      <div className="flex flex-wrap items-stretch gap-1.5">
        {its.map((it, i) => {
          const [fg, bg] = CYCLE_TONE[it.status] || CYCLE_TONE.baseline;
          const ref = i > 0 ? its.slice(0, i).reverse().find((x) => x.status === "baseline" || x.status === "promoted") : null;
          const dd = ref ? d(ref.dev, it.dev) : null, dv = ref ? d(ref.val, it.val) : null;
          return (
            <React.Fragment key={i}>
              {i > 0 && <span className="self-center faint">→</span>}
              <div className="rounded-lg px-3 py-2 min-w-[170px]" style={{ border: "1px solid var(--line)" }} data-testid="cycle-iter" data-status={it.status}>
                <div className="flex items-center gap-1.5 text-[11.5px]"><span className="faint num">{tr("Iter {n}", { n: it.iteration })}</span>
                  <span className="pill text-[10.5px]" style={{ color: fg, background: bg }}>{tr(it.status)}</span></div>
                {(it.origin === "engineering" || it.small_sample || (it.iteration > 0 && it.origin === "auto")) && <div className="flex flex-wrap gap-1 mt-1" data-testid="cycle-iter-tags">
                  {it.origin === "engineering" && <span className="pill text-[10px]" style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>{tr("Engineering iteration (not auto-improver)")}</span>}
                  {it.origin === "auto" && it.iteration > 0 && <span className="pill text-[10px]">{tr("Auto-improver")}</span>}
                  {it.small_sample && <span className="pill text-[10px]" style={{ color: "var(--warn, #b7791f)", background: "var(--warn-soft, #fdf3dc)" }}>{tr("Small sample (8 tasks)")}</span>}
                </div>}
                <div className="text-[13px] font-medium mt-0.5">{it.run_id ? <Link className="hover:underline" href={`/benchmarks/?id=${it.run_id}`}>{it.label}</Link> : (it.label || tr("no run (patch proposed)"))}</div>
                <div className="text-[12px] num mt-0.5">dev {pct(it.dev, 0)} {dd !== null && <span style={{ color: dd > 0 ? "var(--good)" : dd < 0 ? "var(--bad)" : "var(--ink-3)" }}>{sign(dd)}</span>}</div>
                <div className="text-[12px] num">val {pct(it.val, 0)} {dv !== null && <span style={{ color: dv > 0 ? "var(--good)" : dv < 0 ? "var(--bad)" : "var(--ink-3)" }}>{sign(dv)}</span>}
                  {it.outcome?.val_regressions > 0 && <span style={{ color: "var(--bad)" }}> · {tr("{n} val regression(s)", { n: it.outcome.val_regressions })}</span>}</div>
                {it.patch && <div className="text-[11px] faint mt-0.5 truncate max-w-[220px]" title={it.patch.changes.map((ch: any) => ch.fault).join(", ")}>
                  {it.patch.changes.map((ch: any) => ch.fault).join(" + ")}</div>}
              </div>
            </React.Fragment>
          );
        })}
      </div>
      {!hasVal && <div className="text-[11.5px] faint mt-2" data-testid="cycle-no-val">{tr("This run has no val split: only dev was re-run and no val regression could be checked.")}</div>}
      {its.filter((x) => x.patch).map((it) => (
        <details key={it.improvement_id} className="mt-2 rounded-lg p-2.5 text-[12px]" style={{ background: "var(--panel-2)" }} data-testid="cycle-patch" data-demo-target="cycle-patch" open={its.length <= 2}>
          <summary className="cursor-pointer flex flex-wrap items-center gap-2"><span className="faint num">{tr("Iter {n}", { n: it.iteration })}</span>
            <span className="tag mono">{it.patch.patch_type}</span><span className="tag mono">{it.patch.target_stage}/{it.patch.rule_code}</span>
            <span className="faint">{tr("model")}: <span className="mono">{it.patch.model_used}</span></span></summary>
          <pre className="mono text-[11.5px] mt-1.5 whitespace-pre-wrap">{it.patch.changes.map((ch: any) =>
            `- ${ch.fault}: ${ch.from}\n+ ${ch.fault}: ${ch.to}   # ${ch.rule}`).join("\n")}</pre>
          <div className="mt-1 muted">{it.patch.rationale}</div>
        </details>
      ))}
      {c.stop_reason && <div className="text-[12px] mt-2"><span className="faint">{tr("Stopped")}:</span> {c.stop_reason}
        {c.spent_usd != null && <span className="faint" title={tr("A budget estimate (a fixed amount per improver call plus the candidate runs' reported cost), not a bill")}> · {tr("est. spend")} ${Number(c.spent_usd).toFixed(2)}</span>}</div>}
    </div>
  );
}
