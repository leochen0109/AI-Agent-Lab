"use client";
/* Model evaluation (2026-12-08): several underlying text models run by the same agent build on the same tasks with
   the same judge, side by side: success, quality, stages, latency P50/P95, tokens and estimated cost per task, and a
   per-task side-by-side view. Media models are shown read-only as advisory A/B results (never part of the workflow
   score); the connectivity probe lists which models answer. */
import React, { useMemo, useState } from "react";
import { api, pct, setQuery, useApi, useQuery, usd } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Card, Empty, ErrorBox, HeatCell, Loading, PageHead, Verdict } from "@/components/ui";
import { STAGE_LABEL, STAGE_ORDER } from "@/components/Workflow";

const TABS: [string, string][] = [["llm", "Text models"], ["media", "Generation models (advisory)"], ["probe", "Connectivity probe"]];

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
      {tab === "llm" ? <TextModels /> : tab === "media" ? <Media /> : <Probe />}
    </div>
  );
}

function TextModels() {
  const tr = useT();
  const q = useQuery();
  const list = useApi<any[]>("/model-evals", (d) => (d?.some((x) => x.status === "running" || x.status === "pending") ? 5000 : false));
  const id = q.get("id") || list.data?.[0]?.id;
  return (
    <div className="space-y-3">
      <Launch onStarted={(mid) => { list.reload(); setQuery({ id: mid }); }} />
      {list.data && list.data.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
          <span className="faint">{tr("Evaluation")}</span>
          <select className="select w-auto" value={id} data-testid="model-eval-pick" onChange={(e) => setQuery({ id: e.target.value, task: null })}>
            {list.data.map((x) => <option key={x.id} value={x.id}>{x.name} · {tr(x.status)}</option>)}
          </select>
        </div>
      )}
      <div data-demo-target="model-results">
        {!list.data ? <Loading /> : !id ? <Card><Empty>{tr("No model evaluation yet. Pick two or more models above, check the estimate, then start one.")}</Empty></Card> : <Matrix id={id} />}
      </div>
    </div>
  );
}

function Launch({ onStarted }: { onStarted: (id: string) => void }) {
  const tr = useT();
  const opt = useApi<any>("/model-evals/options");
  const [models, setModels] = useState<string[]>(["qwen4-max", "qwen-max", "qwen3.8-flash"]);
  const [subset, setSubset] = useState("core-5");
  const [judge, setJudge] = useState<string>();
  const [est, setEst] = useState<any>();
  const [err, setErr] = useState<string>();
  const [busy, setBusy] = useState(false);
  const o = opt.data;
  if (!o) return null;
  const j = judge ?? o.judge_default;
  const toggle = (m: string) => { setEst(undefined); setModels(models.includes(m) ? models.filter((x) => x !== m) : [...models, m]); };
  async function check() {
    setErr(undefined); setEst(undefined);
    try { await api("/model-evals", { body: { models, subset, judge_model: j } }); }
    catch (e: any) { if (e.detail?.estimate) setEst(e.detail.estimate); else setErr(e.message); }
  }
  async function go() {
    if (!confirm(tr("This calls paid models: about ${u} (estimate). Start?", { u: est?.usd_total }))) return;
    setBusy(true); setErr(undefined);
    try { const r = await api("/model-evals", { body: { models, subset, judge_model: j, confirm_real: true } }); onStarted(r.id); setEst(undefined); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  }
  return (
    <Card title={tr("Start a model evaluation")} sub={tr("Same agent build, same tasks, same judge; only the agent's text model changes. Nothing is spent before you confirm.")}
      attrs={{ "data-testid": "model-eval-launch", "data-demo-target": "model-launch" }}>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 mt-2 text-[12.5px]">
        <div>
          <div className="muted mb-1">{tr("Models to compare")}</div>
          <div className="flex flex-wrap gap-1">{o.models.slice(0, 8).map((m: string) => (
            <button key={m} className={`btn btn-sm ${models.includes(m) ? "btn-primary" : ""}`} onClick={() => toggle(m)} data-testid={`me-model-${m}`}>{m}</button>))}</div>
        </div>
        <div>
          <div className="muted mb-1">{tr("Task set")}</div>
          <select className="select w-full" value={subset} onChange={(e) => { setSubset(e.target.value); setEst(undefined); }} data-testid="me-subset">
            {o.subsets.map((x: any) => <option key={x.key} value={x.key} title={x.rule}>{x.label} · {tr("{n} tasks", { n: x.tasks })}</option>)}</select>
          {subset === "core-5" && <div className="faint text-[11px] mt-1">{tr("Five tasks: one task is 20 points. A quick screen, not a verdict.")}</div>}
        </div>
        <div>
          <div className="muted mb-1">{tr("Judge model")}</div>
          <select className="select w-full" value={j} onChange={(e) => { setJudge(e.target.value); setEst(undefined); }} data-testid="me-judge">
            {o.models.filter((m: string) => !models.includes(m)).map((m: string) => <option key={m} value={m}>{m}</option>)}</select>
          <div className="faint text-[11px] mt-1">{tr("The judge is never one of the models under test.")}</div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <button className="btn" onClick={check} disabled={models.length < 2} data-testid="me-estimate">{tr("Show the estimate")}</button>
        {est && <>
          <span className="text-[12.5px]" data-testid="me-estimate-result">{tr("{t} tasks × {m} models · about ${u} · about {min} min", { t: est.tasks, m: est.models.length, u: est.usd_total, min: est.minutes })}</span>
          <button className="btn btn-primary" onClick={go} disabled={busy} data-testid="me-start">{tr("Confirm and start")}</button></>}
        {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{err}</span>}
      </div>
      {est && <div className="faint text-[11px] mt-1">{tr("Estimate basis")}: {est.basis}</div>}
    </Card>
  );
}

const ROWS: [string, string, (r: any) => any, "rate" | "num" | "usd" | "s"][] = [
  ["success_rate", "Success rate", (r) => r.success_rate, "rate"],
  ["avg_quality", "Average quality", (r) => r.avg_quality, "num"],
  ["hard_pass_rate", "Hard-rule pass", (r) => r.hard_pass_rate, "rate"],
  ["latency_p50_s", "Time per task P50", (r) => r.latency_p50_s, "s"],
  ["latency_p95_s", "Time per task P95", (r) => r.latency_p95_s, "s"],
  ["tokens_in_per_task", "Input tokens per task", (r) => r.tokens_in_per_task, "num"],
  ["tokens_out_per_task", "Output tokens per task", (r) => r.tokens_out_per_task, "num"],
  ["calls_per_task", "Model calls per task", (r) => r.calls_per_task, "num"],
  ["usd_per_task_est", "Cost per task (est.)", (r) => r.usd_per_task_est, "usd"],
  ["success_per_usd", "Success per dollar (est.)", (r) => r.success_per_usd, "num"],
];

function Matrix({ id }: { id: string }) {
  const tr = useT();
  const q = useQuery();
  const { data: d, error } = useApi<any>(`/model-evals/${id}`, (x) => (x && (x.status === "running" || x.status === "pending") ? 5000 : false));
  const task = q.get("task");
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  const rows: any[] = d.rows || [];
  const fmt = (v: any, k: string) => v == null ? "–" : k === "rate" ? pct(v, 0) : k === "usd" ? usd(v) : k === "s" ? `${Math.round(v)}s` : typeof v === "number" ? (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : v.toFixed(2)) : v;
  return (
    <>
      <Card title={tr("Comparison")} sub={`${d.name} · ${tr("judge")} ${d.judge_model} · ${tr(d.status)}`} pad={false} attrs={{ "data-testid": "model-matrix" }}>
        <div className="overflow-auto scroll-thin">
          <table className="tbl">
            <thead><tr><th className="stage-col">{tr("Metric")}</th>{rows.map((r) => (
              <th key={r.model} className="text-right"><span className="inline-flex items-center gap-1">{r.model}
                {d.best_value === r.model && <span className="pill text-[10px]" style={{ color: "var(--good)", background: "var(--good-soft)" }}>{tr("Best value")}</span>}
                {d.best_success === r.model && <span className="pill text-[10px]" style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>{tr("Highest success")}</span>}
              </span><div className="faint text-[11px] font-normal">{r.status !== "done" ? `${tr(r.status)} ${r.progress?.done ?? 0}/${r.progress?.total ?? "?"}` : tr("{n} tasks", { n: r.tasks })}</div></th>))}</tr></thead>
            <tbody>
              {ROWS.map(([k, label, get, kind]) => (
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
      <div className="grid gap-3 mt-2" style={{ gridTemplateColumns: `repeat(${Math.max(1, cols.length)}, minmax(0, 1fr))` }}>
        {cols.map((c) => (
          <div key={c.model} className="rounded-lg p-3 space-y-2" style={{ background: "var(--panel-2)" }} data-testid="sbs-col">
            <div className="flex items-center gap-2"><span className="font-semibold text-[13px]">{c.model}</span>{!c.missing && <Verdict success={c.success} small />}
              {!c.missing && <span className="num faint text-[12px] ml-auto">{c.score?.toFixed(2)} · {Math.round(c.latency_s || 0)}s</span>}</div>
            {c.missing ? <div className="faint text-[12px]">{tr("Not run yet")}</div> : <>
              {c.failure && <div className="text-[12px]" style={{ color: "var(--bad)" }}>{tr(c.failure)}: {c.reason}</div>}
              <div className="flex flex-wrap gap-1">{Object.entries<string>(c.stages || {}).map(([k, v]) => (
                <span key={k} className="tag text-[10.5px]" style={{ color: v === "pass" ? "var(--good)" : v === "fail" ? "var(--bad)" : "var(--ink-3)" }}>{tr(STAGE_LABEL[k] || k)}</span>))}</div>
              {c.title && <div className="text-[12.5px]"><span className="faint">{tr("Title")}: </span>{c.title}</div>}
              <div className="space-y-1 max-h-[320px] overflow-auto scroll-thin">{(c.shots || []).map((sh: any) => (
                <div key={sh.id} className="text-[12px]"><span className="mono faint">{sh.id} · {sh.duration}s</span> {sh.action}{sh.line && <div className="muted">「{sh.line}」</div>}</div>))}</div>
              {!c.shots?.length && c.last_message && <div className="text-[12px] muted whitespace-pre-wrap">{c.last_message}</div>}
              <a className="text-[12px] hover:underline" href={`/executions/?id=${c.execution_id}`}>{tr("Open the run")}</a>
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
    <Card title={tr("Connectivity probe")} sub={tr("Which models answer on the agent's key, and how fast one short call is (the video agent's own probe).")} pad={false} attrs={{ "data-testid": "model-probe" }}>
      {!p.data ? <Loading /> : !models.length ? <Empty>{tr("No probe result found in the video agent's data folder.")}</Empty> : (
        <table className="tbl">
          <thead><tr><th>{tr("Model")}</th><th>{tr("Kind")}</th><th>{tr("Answers")}</th><th className="text-right">{tr("One call")}</th></tr></thead>
          <tbody>{models.map(([k, v]) => (
            <tr key={k}><td className="mono">{k}</td><td>{v.kind}</td><td><Verdict success={!!v.available} small /></td><td className="text-right num">{v.elapsed_s != null ? `${v.elapsed_s}s` : "–"}</td></tr>))}</tbody>
        </table>
      )}
    </Card>
  );
}
