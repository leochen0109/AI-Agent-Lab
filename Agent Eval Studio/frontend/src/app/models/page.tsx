"use client";
/* Model evaluation (2026-12-08): several underlying text models run by the same agent build on the same tasks with
   the same judge, side by side: success, quality, stages, latency P50/P95, tokens and estimated cost per task, and a
   per-task side-by-side view. Media models are shown read-only as advisory A/B results (never part of the workflow
   score); the connectivity probe lists which models answer. */
import React, { useMemo, useState } from "react";
import Link from "next/link";
import { api, pct, setQuery, useApi, useQuery, usd } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Card, Empty, ErrorBox, HeatCell, Loading, PageHead, Verdict } from "@/components/ui";
import { STAGE_LABEL, STAGE_ORDER } from "@/components/Workflow";

const TABS: [string, string][] = [["llm", "Text models"], ["omni", "Omni models"], ["media", "Generation models (advisory)"], ["probe", "Connectivity probe"]];

export default function Models() {
  const tr = useT();
  const q = useQuery();
  const tab = q.get("tab") || "llm";
  return (
    <div className="fade-in space-y-3">
      <PageHead title={tr("Model evaluation")} sub={tr("Compare underlying models on the same tasks, with the same agent build and the same judge: which one is best value, and where each one breaks.")} />
      <div className="flex gap-1 border-b hair" role="tablist" data-testid="models-tabs">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setQuery({ tab: k, id: null, task: null })} className="px-3 h-9 text-[13px] -mb-px border-b-2"
            data-testid={`models-tab-${k}`} style={tab === k ? { borderColor: "var(--accent)", color: "var(--accent)", fontWeight: 600 } : { borderColor: "transparent", color: "var(--ink-2)" }}>{tr(label)}</button>
        ))}
      </div>
      {tab === "llm" || tab === "omni" ? <Evals kind={tab === "omni" ? "omni" : "text"} /> : tab === "media" ? <Media /> : <Probe />}
    </div>
  );
}

function Evals({ kind }: { kind: "text" | "omni" }) {
  const tr = useT();
  const q = useQuery();
  const list = useApi<any[]>("/model-evals", (d) => (d?.some((x) => x.status === "running" || x.status === "pending") ? 5000 : false));
  const mine = (list.data || []).filter((x) => (kind === "omni") === (x.role === "omni"));
  const id = q.get("id") || mine[0]?.id;
  return (
    <div className="space-y-3">
      <Launch kind={kind} onStarted={(mid) => { list.reload(); setQuery({ id: mid }); }} />
      {mine.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
          <span className="faint">{tr("Evaluation")}</span>
          <select className="select w-auto" value={id} data-testid="model-eval-pick" onChange={(e) => setQuery({ id: e.target.value, task: null })}>
            {mine.map((x) => <option key={x.id} value={x.id}>{x.name} · {tr(x.status)}</option>)}
          </select>
        </div>
      )}
      <div data-demo-target="model-results">
        {!list.data ? <Loading /> : !id ? <Card><Empty>{tr("No model evaluation yet. Pick two or more models above, check the estimate, then start one.")}</Empty></Card> : <Matrix id={id} onChange={list.reload} />}
      </div>
    </div>
  );
}

function Launch({ kind, onStarted }: { kind: "text" | "omni"; onStarted: (id: string) => void }) {
  const tr = useT();
  const opt = useApi<any>("/model-evals/options");
  const [mode, setMode] = useState<"local" | "real">("local");
  const [sel, setSel] = useState<Record<string, string[]>>({ text: ["qwen4-max", "qwen-max", "qwen3.8-flash"], omni: ["qwen3.8-omni-flash", "qwen3.5-omni-plus"] });
  const [subsetBy, setSubsetBy] = useState<Record<string, string>>({ text: "core-5", omni: "omni-5" });
  const [judge, setJudge] = useState<string>();
  const [est, setEst] = useState<any>();
  const [err, setErr] = useState<string>();
  const [noKey, setNoKey] = useState(false);
  const [busy, setBusy] = useState(false);
  const o = opt.data;
  if (!o) return null;
  const models = sel[kind], subset = subsetBy[kind];
  const pool: string[] = kind === "omni" ? o.omni.models : o.models.slice(0, 8);
  const subsets: any[] = kind === "omni" ? o.omni.subsets : o.subsets;
  const j = judge ?? o.judge_default;
  const keyMissing = mode === "real" && !o.has_key;
  const reset = () => { setEst(undefined); setErr(undefined); setNoKey(false); };
  const toggle = (m: string) => { reset(); setSel({ ...sel, [kind]: models.includes(m) ? models.filter((x) => x !== m) : [...models, m] }); };
  const body = (extra: any = {}) => ({ kind, mode, models, subset, judge_model: kind === "omni" ? undefined : j, ...extra });
  async function check() {
    reset();
    try { await api("/model-evals", { body: body() }); }
    catch (e: any) { if (e.detail?.estimate) setEst(e.detail.estimate); else setErr(e.message); }
  }
  async function run(extra: any = {}) {
    setBusy(true); setErr(undefined);
    try { const r = await api("/model-evals", { body: body(extra) }); onStarted(r.id); setEst(undefined); }
    catch (e: any) { if (e.detail?.code === "no_key") setNoKey(true); else setErr(e.message); } finally { setBusy(false); }
  }
  async function goReal() {
    if (!confirm(tr("This calls paid models: about ${u} (estimate). Start?", { u: est?.usd_total }))) return;
    await run({ confirm_real: true });
  }
  const noKeyBox = (keyMissing || noKey) && (
    <div className="text-[12.5px] rounded-lg px-3 py-2 mt-3" style={{ background: "var(--warn-soft, #fdf3dc)", color: "var(--warn, #b7791f)" }} data-testid="me-no-key">
      {tr("No Bailian (DashScope) API key is configured on this computer, so a live evaluation cannot start.")} <Link className="underline font-medium" href="/settings/" data-testid="me-go-settings">{tr("Open Settings to add the key")}</Link>. {tr("Local mode needs no key.")}
    </div>);
  return (
    <Card title={tr("Start a model evaluation")} sub={tr("Pick the type and the run mode. Local mode is free and offline; a live run shows the estimate first and asks you to confirm.")}
      attrs={{ "data-testid": "model-eval-launch", "data-demo-target": "model-launch" }}>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 mt-2 text-[12.5px]">
        <div className="flex items-center gap-2"><span className="muted">{tr("Evaluation type")}</span>
          <div className="inline-flex rounded-lg overflow-hidden border hair" role="radiogroup" data-testid="me-kind">
            {([["text", "Text models"], ["omni", "Omni (all-modal)"]] as const).map(([k, label]) => (
              <button key={k} role="radio" aria-checked={kind === k} data-testid={`me-kind-${k}`} className="px-3 h-8"
                style={kind === k ? { background: "var(--accent)", color: "#fff" } : undefined}
                onClick={() => { reset(); setQuery({ tab: k === "omni" ? "omni" : "llm", id: null, task: null }); }}>{tr(label)}</button>))}
          </div></div>
        <div className="flex items-center gap-2"><span className="muted">{tr("Run mode")}</span>
          <div className="inline-flex rounded-lg overflow-hidden border hair" role="radiogroup" data-testid="me-mode">
            {([["local", "Local simulation · $0"], ["real", "Live evaluation"]] as const).map(([k, label]) => (
              <button key={k} role="radio" aria-checked={mode === k} data-testid={`me-mode-${k}`} className="px-3 h-8"
                style={mode === k ? { background: "var(--accent)", color: "#fff" } : undefined} onClick={() => { reset(); setMode(k); }}>{tr(label)}</button>))}
          </div></div>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 mt-3 text-[12.5px]">
        <div>
          <div className="muted mb-1">{tr("Models to compare")}</div>
          <div className="flex flex-wrap gap-1">{pool.map((m: string) => (
            <button key={m} className={`btn btn-sm ${models.includes(m) ? "btn-primary" : ""}`} onClick={() => toggle(m)} data-testid={`me-model-${m}`}>{m}</button>))}</div>
        </div>
        <div>
          <div className="muted mb-1">{tr("Task set")}</div>
          <select className="select w-full" value={subset} onChange={(e) => { setSubsetBy({ ...subsetBy, [kind]: e.target.value }); reset(); }} data-testid="me-subset">
            {subsets.map((x: any) => <option key={x.key} value={x.key} title={x.rule}>{x.label} · {tr("{n} tasks", { n: x.tasks })}</option>)}</select>
          {subset === "core-5" && <div className="faint text-[11px] mt-1">{tr("Five tasks: one task is 20 points. A quick screen, not a verdict.")}</div>}
          {kind === "omni" && <div className="faint text-[11px] mt-1">{tr("Five synthetic image and audio items with known answers: character colour, keyframe counting, prompt-image alignment, text in frame, audio cue count.")}</div>}
        </div>
        <div>
          <div className="muted mb-1">{tr("Judge model")}</div>
          {kind === "omni" ? <div className="select w-full opacity-70" data-testid="me-judge">{tr("Rule-based (known answers)")}</div> :
            <select className="select w-full" value={j} onChange={(e) => { setJudge(e.target.value); reset(); }} data-testid="me-judge">
              {o.models.filter((m: string) => !models.includes(m)).map((m: string) => <option key={m} value={m}>{m}</option>)}</select>}
          <div className="faint text-[11px] mt-1">{kind === "omni" ? tr("Omni items have a known answer, so no judge model is spent.") : tr("The judge is never one of the models under test.")}</div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 mt-3">
        {mode === "local"
          ? <button className="btn btn-primary" onClick={() => run()} disabled={models.length < 2 || busy} data-testid="me-local">{tr("Run now (free, offline)")}</button>
          : <>
            <button className="btn" onClick={check} disabled={models.length < 2} data-testid="me-estimate">{tr("Show the estimate")}</button>
            {est && <>
              <span className="text-[12.5px]" data-testid="me-estimate-result">{tr("{t} tasks × {m} models · about ${u} · about {min} min", { t: est.tasks, m: est.models.length, u: est.usd_total, min: est.minutes })}</span>
              <button className="btn btn-primary" onClick={goReal} disabled={busy || keyMissing} data-testid="me-start">{tr("Confirm and start")}</button></>}
          </>}
        {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{err}</span>}
      </div>
      {mode === "real" && noKeyBox}
      {est && <div className="faint text-[11px] mt-1">{tr("Estimate basis")}: {est.basis}</div>}
    </Card>
  );
}

function RunStatus({ d, onChange }: { d: any; onChange: () => void }) {
  const tr = useT();
  const [msg, setMsg] = useState<string>();
  const rows: any[] = d.rows || [];
  const done = rows.reduce((a, r) => a + (r.progress?.done ?? 0), 0), total = rows.reduce((a, r) => a + (r.progress?.total ?? 0), 0);
  const live = d.status === "running" || d.status === "pending";
  if (!live && d.status !== "failed" && d.status !== "cancelled") return null;
  async function cancel() { try { await api(`/model-evals/${d.id}/cancel`, { body: {} }); onChange(); } catch (e: any) { setMsg(e.message); } }
  async function retry() {
    setMsg(undefined);
    try { await api(`/model-evals/${d.id}/retry`, { body: {} }); onChange(); }
    catch (e: any) {
      if (e.detail?.estimate && confirm(tr("Retrying calls paid models: about ${u} (estimate). Start?", { u: e.detail.estimate.usd_total }))) {
        try { await api(`/model-evals/${d.id}/retry`, { body: { confirm_real: true } }); onChange(); } catch (e2: any) { setMsg(e2.detail?.code === "no_key" ? tr("No Bailian (DashScope) API key is configured on this computer, so a live evaluation cannot start.") : e2.message); }
      } else if (e.detail?.code === "no_key") setMsg(tr("No Bailian (DashScope) API key is configured on this computer, so a live evaluation cannot start."));
      else if (!e.detail?.estimate) setMsg(e.message);
    }
  }
  return (
    <div className="rounded-lg px-4 py-3 flex flex-wrap items-center gap-3 text-[12.5px]" style={{ background: "var(--panel-2)" }} data-testid="me-progress">
      <span className="font-medium">{tr(d.status)}</span>
      <div className="flex-1 min-w-[160px] h-2 rounded-full overflow-hidden" style={{ background: "var(--line)" }}><div className="h-full" style={{ width: `${total ? Math.round(100 * done / total) : 0}%`, background: "var(--accent)" }} /></div>
      <span className="num" data-testid="me-progress-count">{done}/{total}</span>
      {live && <button className="btn btn-sm" onClick={cancel} data-testid="me-cancel">{tr("Cancel")}</button>}
      {!live && <button className="btn btn-sm btn-primary" onClick={retry} data-testid="me-retry">{tr("Retry the missing or failed items")}</button>}
      {msg && <span style={{ color: "var(--bad)" }}>{msg} {msg.includes("DashScope") && <Link className="underline" href="/settings/">{tr("Open Settings to add the key")}</Link>}</span>}
    </div>);
}

const ROWS: [string, string, (r: any) => any, "rate" | "num" | "usd" | "s"][] = [
  ["success_rate", "Success rate", (r) => r.success_rate, "rate"],
  ["avg_quality", "Average quality", (r) => r.avg_quality, "num"],
  ["hard_pass_rate", "Hard-rule pass", (r) => r.hard_pass_rate, "rate"],
  ["ttft_p50_s", "First token P50", (r) => r.ttft_p50_s, "s"],
  ["ttft_p95_s", "First token P95", (r) => r.ttft_p95_s, "s"],
  ["latency_p50_s", "Time per task P50", (r) => r.latency_p50_s, "s"],
  ["latency_p95_s", "Time per task P95", (r) => r.latency_p95_s, "s"],
  ["tokens_in_per_task", "Input tokens per task", (r) => r.tokens_in_per_task, "num"],
  ["tokens_out_per_task", "Output tokens per task", (r) => r.tokens_out_per_task, "num"],
  ["calls_per_task", "Model calls per task", (r) => r.calls_per_task, "num"],
  ["usd_per_task_est", "Cost per task (est.)", (r) => r.usd_per_task_est, "usd"],
  ["success_per_usd", "Success per dollar (est.)", (r) => r.success_per_usd, "num"],
];

function Matrix({ id, onChange }: { id: string; onChange: () => void }) {
  const tr = useT();
  const q = useQuery();
  const { data: d, error, reload } = useApi<any>(`/model-evals/${id}`, (x) => (x && (x.status === "running" || x.status === "pending") ? 2000 : false));
  const task = q.get("task");
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  const rows: any[] = d.rows || [];
  const fmt = (v: any, k: string) => v == null ? "–" : k === "rate" ? pct(v, 0) : k === "usd" ? usd(v) : k === "s" ? (v < 10 ? `${v.toFixed(1)}s` : `${Math.round(v)}s`) : typeof v === "number" ? (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : v.toFixed(2)) : v;
  const shownRows = ROWS.filter(([, , get]) => rows.some((r) => get(r) != null));
  return (
    <>
      <RunStatus d={d} onChange={() => { reload(); onChange(); }} />
      <Card title={tr("Comparison")} sub={`${d.name} · ${tr("judge")} ${d.judge_model} · ${tr(d.status)}`} pad={false} attrs={{ "data-testid": "model-matrix" }}>
        <div className="overflow-auto scroll-thin">
          <table className="tbl">
            <thead><tr><th className="stage-col">{tr("Metric")}</th>{rows.map((r) => (
              <th key={r.model} className="text-right"><span className="inline-flex items-center gap-1">{r.model}
                {r.source === "simulated" && <span className="pill text-[10px]" style={{ color: "var(--warn, #b7791f)", background: "var(--warn-soft, #fdf3dc)" }} data-testid="me-sim-badge">{tr("Local simulation")}</span>}
                {d.by_source?.[r.source]?.best_value === r.model && <span className="pill text-[10px]" style={{ color: "var(--good)", background: "var(--good-soft)" }}>{tr("Best value")}{r.source === "simulated" ? tr(" (simulated)") : ""}</span>}
                {d.by_source?.[r.source]?.best_success === r.model && <span className="pill text-[10px]" style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>{tr("Highest success")}{r.source === "simulated" ? tr(" (simulated)") : ""}</span>}
              </span><div className="faint text-[11px] font-normal">{r.status !== "done" ? `${tr(r.status)} ${r.progress?.done ?? 0}/${r.progress?.total ?? "?"}` : tr("{n} tasks", { n: r.tasks })}</div></th>))}</tr></thead>
            <tbody>
              {shownRows.map(([k, label, get, kind]) => (
                <tr key={k}><td className="stage-col">{tr(label)}</td>{rows.map((r) => kind === "rate" ? <HeatCell key={r.model} v={get(r)}>{fmt(get(r), kind)}</HeatCell>
                  : <td key={r.model} className="text-right num">{fmt(get(r), kind)}</td>)}</tr>
              ))}
              {STAGE_ORDER.map((sk) => rows.some((r) => r.stage_pass_rate?.[sk] != null) && (
                <tr key={sk}><td className="stage-col">{tr("Stage")}: {tr(STAGE_LABEL[sk])}</td>
                  {rows.map((r) => <HeatCell key={r.model} v={r.stage_pass_rate?.[sk]}>{fmt(r.stage_pass_rate?.[sk], "rate")}</HeatCell>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows.some((r) => r.source === "simulated") && <div className="text-[11.5px] px-4 py-2" data-testid="me-sim-note" style={{ color: "var(--warn, #b7791f)" }}>{tr("Simulated columns come from the offline mock workflow with demo presets, not from the real model. They are never compared with real columns; badges are given within the same source only.")}</div>}
        <div className="faint text-[11px] px-4 py-2">{tr("Costs are estimates (measured tokens × configured prices); the provider's bill is the truth.")}</div>
      </Card>
      <Card title={tr("Task by task")} sub={tr("Click a task to see every model's output on it side by side.")} pad={false} attrs={{ "data-testid": "model-tasks" }}>
        <table className="tbl">
          <thead><tr><th>{tr("Task")}</th>{rows.map((r) => <th key={r.model}>{r.model}</th>)}</tr></thead>
          <tbody>{(d.tasks || []).map((t: any) => (
            <tr key={t.task_id} className="click" onClick={() => setQuery({ task: t.task_id }, true)} style={t.task_id === task ? { background: "var(--accent-soft)" } : undefined}>
              <td className="max-w-[360px] truncate" title={t.title}>{t.title}<div className="faint text-[11px]">{tr(t.category)} · {tr(t.difficulty)}</div></td>
              {rows.map((r) => { const c = t.cells[r.model]; return <td key={r.model}>{c ? <span className="inline-flex items-center gap-1.5"><Verdict success={c.success} small /><span className="num faint text-[12px]">{c.score?.toFixed(2)}</span>{c.failure && <span className="faint text-[11px]">{tr(c.failure)}</span>}</span> : <span className="faint">–</span>}</td>; })}
            </tr>))}</tbody>
        </table>
      </Card>
      {task && <SideBySide id={id} task={task} />}
    </>
  );
}

function SideBySide({ id, task }: { id: string; task: string }) {
  const tr = useT();
  const { data: d, error } = useApi<any>(`/model-evals/${id}/tasks/${task}`);
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  const cols: any[] = d.columns || [];
  return (
    <Card title={d.title} sub={d.prompt} attrs={{ "data-testid": "side-by-side" }}>
      {d.media && <div className="mt-2 flex flex-wrap items-center gap-3" data-testid="sbs-media">
        {d.media === "image" ? <img src={`/api/model-evals/omni-media/${d.task_id}`} alt={d.title} className="rounded-lg border hair max-h-[180px]" /> : <audio controls src={`/api/model-evals/omni-media/${d.task_id}`} />}
        <div className="text-[12.5px]"><span className="faint">{tr("Expected answer")}: </span><b>{d.expected}</b></div></div>}
      <div className="grid gap-3 mt-2" style={{ gridTemplateColumns: `repeat(${Math.max(1, cols.length)}, minmax(0, 1fr))` }}>
        {cols.map((c) => (
          <div key={c.model} className="rounded-lg p-3 space-y-2" style={{ background: "var(--panel-2)" }} data-testid="sbs-col">
            <div className="flex items-center gap-2"><span className="font-semibold text-[13px]">{c.model}</span>{!c.missing && <Verdict success={c.success} small />}
              {!c.missing && <span className="num faint text-[12px] ml-auto">{c.score?.toFixed(2)} · {Math.round(c.latency_s || 0)}s</span>}</div>
            {c.missing ? <div className="faint text-[12px]">{tr("Not run yet")}</div> : <>
              {c.answer !== undefined && <div className="text-[12.5px] space-y-1" data-testid="sbs-omni">
                <div><span className="faint">{tr("Answer")}: </span><b>{c.answer || "–"}</b></div>
                {c.reason && <div className="muted">{tr("Reason")}: {c.reason}</div>}
                <div className="faint text-[11px] num">{tr("First token")} {c.ttft_s ?? "–"}s · {tr("tokens")} {c.tokens?.input_tokens ?? 0}/{c.tokens?.output_tokens ?? 0}{c.source === "simulated" ? ` · ${tr("Local simulation")}` : ""}</div></div>}
              {c.failure && <div className="text-[12px]" style={{ color: "var(--bad)" }}>{tr(c.failure)}: {c.reason}</div>}
              <div className="flex flex-wrap gap-1">{Object.entries<string>(c.stages || {}).map(([k, v]) => (
                <span key={k} className="tag text-[10.5px]" style={{ color: v === "pass" ? "var(--good)" : v === "fail" ? "var(--bad)" : "var(--ink-3)" }}>{tr(STAGE_LABEL[k] || k)}</span>))}</div>
              {c.title && <div className="text-[12.5px]"><span className="faint">{tr("Title")}: </span>{c.title}</div>}
              <div className="space-y-1 max-h-[320px] overflow-auto scroll-thin">{(c.shots || []).map((sh: any) => (
                <div key={sh.id} className="text-[12px]"><span className="mono faint">{sh.id} · {sh.duration}s</span> {sh.action}{sh.line && <div className="muted">「{sh.line}」</div>}</div>))}</div>
              {!c.shots?.length && c.last_message && <div className="text-[12px] muted whitespace-pre-wrap">{c.last_message}</div>}
              {c.execution_id && <a className="text-[12px] hover:underline" href={`/executions/?id=${c.execution_id}`}>{tr("Open the run")}</a>}
            </>}
          </div>
        ))}
      </div>
    </Card>
  );
}

function Media() {
  const tr = useT();
  const p = useApi<any>("/model-evals/probes");
  const media: any[] = p.data?.media || [];
  return (
    <Card title={tr("Generation models (advisory)")} sub={tr("Earlier A/B comparisons of video models: the same first frame and prompt to each model, then a person picked blind. Picture quality is outside the workflow score.")}
      pad={false} attrs={{ "data-testid": "media-ab" }}>
      {!p.data ? <Loading /> : !media.length ? <Empty>{tr("No media comparison found in the video agent's data folder.")}</Empty> : (
        <table className="tbl">
          <thead><tr><th>{tr("Comparison")}</th><th>{tr("Shot type")}</th><th>{tr("Models")}</th><th>{tr("Time per clip")}</th><th>{tr("Blind pick")}</th></tr></thead>
          <tbody>{media.flatMap((m) => m.items.map((it: any) => (
            <tr key={`${m.run_id}-${it.type}`}>
              <td className="mono text-[12px]">{m.run_id}</td><td>{tr(it.type)}</td><td className="text-[12px]">{(m.models || []).join(" vs ")}</td>
              <td className="text-[12px] num">{Object.entries<any>(it.clips || {}).map(([k, c]) => `${k}: ${c.ok ? `${Math.round(c.elapsed_s)}s` : tr("failed")}`).join(" · ")}</td>
              <td className="text-[12px]">{m.choices?.[it.type]?.winner ? (m.choices[it.type].winner === "same" ? tr("about the same") : m.choices[it.type].winner) : <span className="faint">{tr("not picked")}</span>}</td>
            </tr>)))}</tbody>
        </table>
      )}
    </Card>
  );
}

function Probe() {
  const tr = useT();
  const p = useApi<any>("/model-evals/probes");
  const models = Object.entries<any>(p.data?.probe?.models || {});
  return (
    <div className="space-y-3"><OmniProbe />
    <Card title={tr("Connectivity probe")} sub={tr("Which models answer on the agent's key, and how fast one short call is (the video agent's own probe).")} pad={false} attrs={{ "data-testid": "model-probe" }}>
      {!p.data ? <Loading /> : !models.length ? <Empty>{tr("No probe result found in the video agent's data folder.")}</Empty> : (
        <table className="tbl">
          <thead><tr><th>{tr("Model")}</th><th>{tr("Kind")}</th><th>{tr("Answers")}</th><th className="text-right">{tr("One call")}</th></tr></thead>
          <tbody>{models.map(([k, v]) => (
            <tr key={k}><td className="mono">{k}</td><td>{v.kind}</td><td><Verdict success={!!v.available} small /></td><td className="text-right num">{v.elapsed_s != null ? `${v.elapsed_s}s` : "–"}</td></tr>))}</tbody>
        </table>
      )}
    </Card></div>
  );
}

function OmniProbe() {
  const tr = useT();
  const p = useApi<any>("/model-evals/probes");
  const opt = useApi<any>("/model-evals/options");
  const [busy, setBusy] = useState<string>();
  const [msg, setMsg] = useState<string>();
  const list: any[] = p.data?.omni || [];
  async function probe(m: string) {
    if (!confirm(tr("The probe makes one tiny live call (about 20 tokens, a fraction of a cent). Run it?"))) return;
    setBusy(m); setMsg(undefined);
    try { await api(`/model-evals/probe/${m}`, { body: { confirm_real: true } }); p.reload(); }
    catch (e: any) { setMsg(e.detail?.code === "no_key" ? tr("No Bailian (DashScope) API key is configured on this computer, so a live evaluation cannot start.") : e.message); }
    finally { setBusy(undefined); }
  }
  return (
    <Card title={tr("Omni models: connectivity")} sub={tr("Not probed until you run it once. One probe is one tiny call that checks the model name with your key.")} pad={false} attrs={{ "data-testid": "omni-probe" }}>
      {!p.data ? <Loading /> : (
        <table className="tbl">
          <thead><tr><th>{tr("Model")}</th><th>{tr("Status")}</th><th className="text-right">{tr("One call")}</th><th /></tr></thead>
          <tbody>{list.map((x) => (
            <tr key={x.model} data-testid="omni-probe-row"><td className="mono">{x.model}</td>
              <td>{x.status === "unprobed" ? <span className="pill text-[10.5px]">{tr("Not probed")}</span> : <Verdict success={x.status === "ok"} small />}{x.error && <span className="faint text-[11px] ml-2">{x.error}</span>}</td>
              <td className="text-right num">{x.latency_s != null ? `${x.latency_s}s` : "–"}</td>
              <td className="text-right"><button className="btn btn-sm" disabled={busy === x.model || (opt.data && !opt.data.has_key)} onClick={() => probe(x.model)} data-testid={`omni-probe-${x.model}`}>{tr("Probe once")}</button></td></tr>))}</tbody>
        </table>
      )}
      {opt.data && !opt.data.has_key && <div className="text-[12px] px-4 py-2" style={{ color: "var(--warn, #b7791f)" }}>{tr("No Bailian (DashScope) API key is configured on this computer, so a live evaluation cannot start.")} <Link className="underline" href="/settings/">{tr("Open Settings to add the key")}</Link></div>}
      {msg && <div className="text-[12px] px-4 py-2" style={{ color: "var(--bad)" }}>{msg}</div>}
    </Card>
  );
}
