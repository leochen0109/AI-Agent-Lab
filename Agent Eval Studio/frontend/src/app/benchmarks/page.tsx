"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useMemo, useState } from "react";
import { Chart, agentHex, base, heatInk } from "@/components/Chart";
import { Agent, Card, Empty, ErrorBox, HeatCell, Icon, Kpi, Loading, ScopeSelect, Origin, PageHead, Score, Source, Status, Tabs, Toast, Verdict, useJudgeLabel } from "@/components/ui";
import { API, agentFamily, api, ago, fx, pct, secs, setQuery, short, usd, useApi, useQuery } from "@/lib/api";
import { maskText, useLang, useT } from "@/lib/i18n";
import { agentName, useFocus } from "@/lib/focus";
import { inScope, useScope } from "@/lib/scope";
import { WorkflowWorkspace } from "@/components/WorkflowParts";
import { RolloutExportButton } from "@/components/RolloutExport";

export default function Benchmarks() {
  const q = useQuery();
  const id = q.get("id");
  const domain = q.get("domain") || "video_agent";
  const runs = useApi<any[]>(q.ready ? `/benchmarks?domain_id=${domain}` : null, (d) => (d?.some((r) => r.status === "running" || r.status === "pending") ? 1500 : 10000));
  if (runs.error) return <ErrorBox error={runs.error} />;
  if (!runs.data || !q.ready) return <Loading />;
  return id ? <RunDetail id={id} /> : <Compare key={domain} runs={runs.data} ids={q.get("ids")} domain={domain} milestones={q.get("milestones") === "1"} reload={runs.reload} />;
}

/** spec v5.2 E52-3: download the comparison as a report. Plain links: the browser downloads the server's attachment. */
function ExportReport({ ids, lang }: { ids: string[]; lang: string }) {
  const tr = useT();
  const href = (f: string) => `${API}/api/benchmarks/report?ids=${ids.join(",")}&format=${f}&lang=${lang === "zh" ? "zh" : "en"}`;
  const off = !ids.length;
  return (
    <span className="inline-flex items-center gap-1" data-testid="export-report">
      <span className="faint text-[12px]">{tr("Export report")}</span>
      {([["md", "Markdown (.md)"], ["html", "HTML (.html)"]] as const).map(([f, l]) => off
        ? <button key={f} className="btn btn-sm" disabled data-testid={`export-${f}`}>{l}</button>
        : <a key={f} className="btn btn-sm" href={href(f)} download data-testid={`export-${f}`}>{l}</a>)}
    </span>
  );
}

/** A run from the real agent (live, workflow or imported report), as opposed to the deterministic mock simulator. */
export const isRealRun = (r: any) => Object.keys(r?.execution_source_summary?.sources || {}).some((s) => ["live_workflow", "live_full", "imported_report"].includes(s));

function pickDefault(runs: any[]): string[] {
  // real agent runs first: the page opens on real evidence whenever there is a dataset with two real runs
  const realDone = runs.filter((r) => r.status === "done" && isRealRun(r));
  const per: Record<string, number> = {};
  for (const r of realDone) per[gk(r)] = (per[gk(r)] || 0) + 1;
  if (realDone.some((r) => per[gk(r)] >= 2)) return pickFrom(realDone);
  return pickFrom(runs.filter((r) => r.status === "done"));
}

/** Cost per task for the charts: the reported cost, else the token-based estimate; null when neither exists (Mock, old reports). */
export const costOf = (m: any): { v: number | null; est: boolean } => {
  const rep = Number(m?.cost_per_task_usd || 0);
  if (rep > 0) return { v: rep, est: false };
  const e = m?.cost_per_task_est_usd;
  return e ? { v: Number(e), est: true } : { v: null, est: false };
};
const costText = (m: any) => { const c = costOf(m); return c.v === null ? "–" : `${c.est ? "≈ " : ""}${usd(c.v)}`; };
/** 2026-12-08: intermediate debugging rounds are marked on the run (config.debug_round) and stay out of the default views. */
const isDebug = (r: any) => !!r?.config?.debug_round;
const FAMILY_ORDER = ["V1", "V2", "V3", "REAL", "WF", "CODE-V1", "CODE-V2"];

/** Same caliber (2026-12-08): runs compare by default only within one dataset version AND one task subset. */
const gk = (r: any) => r.group || r.dataset_version_id;

function pickFrom(done: any[]): string[] {
  if (!done.length) return [];
  // newest first: the newest dataset version with two or more finished runs, so the page opens on a real comparison;
  // only when no dataset has two runs, the newest run's dataset
  const count: Record<string, number> = {};
  for (const r of done) count[gk(r)] = (count[gk(r)] || 0) + 1;
  // the standard Core-14 set first when it has two runs, then the newest group with two or more
  const core = done.find((r) => String(gk(r)).endsWith("|core-14") && count[gk(r)] >= 2);
  const dv = gk(core || done.find((r) => count[gk(r)] >= 2) || done[0]);
  const latest: Record<string, any> = {};
  for (const r of done.filter((r) => gk(r) === dv)) if (!latest[r.label]) latest[r.label] = r;
  const order = ["V1", "V2", "V3", "REAL", "CODE-V1", "CODE-V2"];
  return Object.values(latest).sort((a: any, b: any) => order.indexOf(agentFamily(a.label)) - order.indexOf(agentFamily(b.label))).map((r: any) => r.id);
}

/** spec v3 Stage 7: the summary cards follow the same filters as the per-task table (server-side filtered_metrics). */
function useFilteredMetrics(ids: string[], f: { category: string; difficulty: string; origin: string }) {
  const [out, setOut] = useState<Record<string, any>>({});
  const key = ids.join(",") + "|" + JSON.stringify(f);
  useEffect(() => {
    if (!f.category && !f.difficulty && !f.origin) { setOut({}); return; }
    let live = true;
    const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][]).toString();
    Promise.all(ids.map((rid) => api(`/benchmarks/${rid}?${qs}`).then((d: any) => [rid, d.filtered_metrics] as const)))
      .then((rows) => { if (live) setOut(Object.fromEntries(rows)); }).catch(() => {});
    return () => { live = false; };
  }, [key]); // eslint-disable-line
  return out;
}

function Compare({ runs: allRuns, ids, domain, milestones, reload }: { runs: any[]; ids: string | null; domain: string; milestones: boolean; reload: () => void }) {
  // spec v5.1 UI51-1: Milestones only narrows the list; ticked runs and the comparison below are unaffected
  // real-data first: when this domain has real agent runs, finished mock simulator runs are listed only on request (?mock=1)
  const q = useQuery();
  // 2026-12-08 IA: one comparison basis (?scope=) instead of the legacy / mock / subset switches; a ticked run or one
  // that needs action stays listed whatever the basis
  const focus = useFocus();
  const nm = (l: string) => agentName(focus, l);
  const [scope, setScope, avail] = useScope(allRuns.filter((r) => r.status === "done"), focus?.release?.version_id);
  const ticked0 = ids ? ids.split(",") : [];
  const focusRuns = allRuns.filter((r) => inScope(r, scope, focus?.release?.version_id) || ticked0.includes(r.id) || r.status !== "done");
  const hasReal = allRuns.some(isRealRun);
  const showMock = true;                                  // the basis decides (Simulated data), not a separate switch
  const mockCount = allRuns.filter((r) => !isRealRun(r)).length;
  const ticked = ids ? ids.split(",") : [];
  const showDebug = q.get("debug") === "1";
  const debugRuns = focusRuns.filter((r) => isDebug(r) && r.status === "done");
  const runs = (milestones ? focusRuns.filter((r) => r.config?.pinned) : focusRuns).filter((r) => showDebug || !isDebug(r) || ticked.includes(r.id) || r.status !== "done").filter((r) => showMock || isRealRun(r) || ticked.includes(r.id) || r.status !== "done");  // runs that need action stay listed
  const [expand, setExpand] = useState(false);
  const { lang } = useLang();
  const [resumeErr, setResumeErr] = useState<Error>();
  async function resumeRun(rid: string) {
    setResumeErr(undefined);
    try { await api(`/benchmarks/${rid}/resume`, { body: {} }); reload(); } catch (e: any) { setResumeErr(e); }
  }
  const doms = useApi<any[]>("/domains");
  const tr = useT();
  const router = useRouter();
  const sel = ids ? ids.split(",") : pickDefault(focusRuns.filter((r) => !isDebug(r)));
  const cmp = useApi<any>(sel.length ? `/benchmarks/compare?ids=${sel.join(",")}` : null);
  const [only, setOnly] = useState<"all" | "diff" | "regress">("diff");
  const [filters, setFilters] = useState<{ category: string; difficulty: string; origin: string }>({ category: "", difficulty: "", origin: "" });
  const judge = useJudgeLabel();
  const toggle = (rid: string) => {
    const n = sel.includes(rid) ? sel.filter((x) => x !== rid) : [...sel, rid];
    setQuery({ ids: n.join(",") || null }, true);
  };
  const c = cmp.data;
  const labels: string[] = c?.labels || [];
  const R = c?.runs || [];
  const cats: string[] = useMemo(() => [...new Set<string>(R.flatMap((r: any) => Object.keys(r.metrics?.category_success || {})))].sort(), [R]);
  // taxonomy matches either level: a category or one of its subcategories
  const pool: any[] = useMemo(() => (c?.tasks || []).filter((t: any) =>
    (!filters.category || t.parent_category === filters.category || t.subcategory === filters.category) &&
    (!filters.difficulty || t.difficulty === filters.difficulty) && (!filters.origin || t.origin === filters.origin)), [c, filters]);
  const filtered = !!(filters.category || filters.difficulty || filters.origin);
  const fm = useFilteredMetrics(sel, filters);
  const rows = useMemo(() => {
    return pool.filter((t: any) => {
      const v = labels.map((l) => t.scores[l]?.success);
      if (only === "diff") return new Set(v.filter((x) => x !== undefined)).size > 1;
      if (only === "regress") return v.some((x, i) => i > 0 && v[i - 1] === true && x === false);
      return true;
    });
  }, [pool, only, labels]);
  const uniq = (key: string) => [...new Set<string>((c?.tasks || []).map((t: any) => t[key]).filter(Boolean))].sort();

  return (
    <div className="fade-in">
      <PageHead title={tr("Benchmark Comparison")} sub={tr("Agent versions on the same frozen dataset, rubric, judges and scoring version. Differences are attributable to the agent.")} right={<>
        <select className="select w-auto" data-testid="bench-domain" value={domain} onChange={(e) => setQuery({ domain: e.target.value, ids: null }, true)}>
          {(doms.data || []).map((d) => <option key={d.id} value={d.id}>{tr(d.name)}</option>)}
        </select>
        <ExportReport ids={sel} lang={lang} />
        <Link className="btn" href="/datasets/">{tr("Run a new benchmark")}</Link></>} />
      <ErrorBox error={resumeErr} />

      <Card title={tr("Runs")} sub={tr("Tick runs to compare (default: latest run of each version on the newest dataset version)")} pad={false}
        right={<div className="flex items-center gap-1">
          <div className="flex gap-1" data-testid="bench-milestones">
            {[true, false].map((on) => (
              <button key={String(on)} className={`btn btn-sm ${milestones === on ? "btn-primary" : ""}`} data-testid={on ? "bench-milestones-only" : "bench-milestones-all"}
                onClick={() => setQuery({ milestones: on ? "1" : null }, true)}>
                {tr(on ? "Milestones only" : "All runs")} <span className="faint num">{on ? focusRuns.filter((r) => r.config?.pinned).length : focusRuns.length}</span></button>
            ))}
          </div>

          <ScopeSelect value={scope} onChange={(s) => setQuery({ scope: s, ids: null }, true)} available={avail} testId="bench-scope" />
          {debugRuns.length > 0 && <button className={`btn btn-sm ${showDebug ? "btn-primary" : ""}`} data-testid="bench-debug-toggle"
            title={tr("Intermediate rounds from fixing the agent: kept for the record, left out of trends and default comparisons")}
            onClick={() => setQuery({ debug: showDebug ? null : "1" }, true)}>{tr("Debug rounds")} <span className="faint num">{debugRuns.length}</span></button>}
          <button className="btn btn-sm btn-ghost" data-testid="runs-expand" onClick={() => setExpand(!expand)}>{tr(expand ? "Collapse" : "Expand")}</button>
        </div>}>
        <div className={`${expand ? "max-h-[640px]" : "max-h-[168px]"} overflow-auto scroll-thin mt-2`} data-testid="runs-table">
          <table className="tbl">
            <thead><tr><th></th><th>{tr("Run")}</th><th>{tr("Agent")}</th><th>{tr("Dataset")}</th><th>{tr("Status")}</th><th>{tr("Success")}</th><th>{tr("Quality")}</th><th>{tr("Regression")}</th><th>{tr("Versions")}</th><th>{tr("When")}</th></tr></thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} className="click" onClick={() => router.push(`/benchmarks/?id=${r.id}`)}>
                  <td onClick={(e) => e.stopPropagation()}><input type="checkbox" disabled={r.status !== "done"} checked={sel.includes(r.id)} onChange={() => toggle(r.id)} /></td>
                  <td className="font-medium" title={r.name}>{r.display_name || r.name}{isDebug(r) && <span className="tag ml-1.5" title={tr("Debug round: an intermediate attempt while fixing the agent")}>{tr("debug")}</span>}</td>
                  <td><Agent label={r.label} keyName={r.agent_key} /></td>
                  <td className="text-[12px] muted whitespace-nowrap" data-testid="run-dataset" title={r.dataset_version_id}>{r.dataset || r.dataset_version_id.slice(-6)}{r.subset_label ? ` · ${r.subset_label}` : ""}</td>
                  <td><span className="inline-flex items-center gap-1.5">{r.status === "running" ? <Progress p={r.progress} /> : <Status s={r.status} />}
                    {(r.status === "cancelled" || r.status === "failed") && <button className="btn btn-sm" data-testid="resume-run"
                      onClick={(e) => { e.stopPropagation(); resumeRun(r.id); }}>{tr("Resume")}</button>}</span></td>
                  <td className="num">{pct(r.metrics?.success_rate)}</td>
                  <td className="num">{fx(r.metrics?.avg_quality)}</td>
                  <td className="num" style={{ color: r.metrics?.regression_rate ? "var(--bad)" : undefined }}>{r.metrics?.regression_rate === undefined ? "–" : pct(r.metrics.regression_rate)}</td>
                  <td className="text-[11.5px] faint whitespace-nowrap" title={`${r.rubric_version} · ${r.judge_version} · ${r.scoring_version}`}>{judge(r.judge_version)}</td>
                  <td className="faint text-[12px]">{ago(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!runs.length && <Empty>{tr(milestones && allRuns.length ? "No milestone yet: pin a run on its page, or show all runs." : "No benchmark runs yet. Seed data or run one from the Dataset Manager.")}</Empty>}
        </div>
      </Card>

      {!sel.length ? null : !c ? <Loading /> : (
        <>
          {c.warnings?.length > 0 && (
            <div className="card p-3 mt-3 text-[12.5px]" data-testid="compare-warnings" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
              {c.warnings.map((w: any) => (
                <div key={w.type} data-warning={w.type}><Icon k="warn" size={12} /> {tr(w.message)}{" "}
                  {w.type === "capability_gap"
                    ? <span>{tr("provided: {a} · not provided: {b}", { a: (w.provided || []).join(", "), b: (w.not_provided || []).join(", ") })}</span>
                    : <span className="mono">{w.values.map((v: string) => (w.type === "judge_version" ? judge(v) : short(v))).join(" | ")}</span>}</div>
              ))}
            </div>
          )}
          {c.stage_matrix?.length > 0 && (
            <Card className="mt-3" pad={false} attrs={{ "data-demo-target": "stage-matrix" }} title={tr("Stage-by-stage comparison")} sub={tr("Hard-rule pass rate per workflow stage, oldest release on the left · first-failure counts in brackets")}>
              <div className="overflow-auto scroll-thin">
              <table className="tbl" data-testid="stage-matrix">
                <thead><tr><th className="stage-col">{tr("Stage")}</th>{c.labels.map((l: string, i: number) => <th key={l} className="text-right"><span className="inline-flex items-center gap-1" title={l}>{nm(l)}{Object.keys(c.runs[i]?.execution_source_summary?.sources || {}).map((s) => <Source key={s} s={s} />)}</span></th>)}</tr></thead>
                <tbody>
                  {c.stage_matrix.map((row: any) => (
                    <tr key={row.stage}><td className="stage-col">{tr(row.name || row.stage)}</td>
                      {c.labels.map((l: string) => <HeatCell key={l} v={row.rates[l]}>{pct(row.rates[l], 0)}<span className="text-[11px] ml-1" style={{ opacity: .7, fontWeight: 400 }}>{row.first_fail[l] ? `(${row.first_fail[l]})` : ""}</span></HeatCell>)}</tr>
                  ))}
                </tbody>
              </table>
              </div>
            </Card>
          )}
          <div className="grid gap-3 mt-3" style={{ gridTemplateColumns: `repeat(auto-fit, minmax(${R.length > 3 ? 300 : 240}px, 1fr))` }}>
            {R.map((r: any) => { const m = (filtered && fm[r.id]) || r.metrics; return (
              <div key={r.id} className="card p-4" data-testid="run-kpis" data-demo-target="run-kpis">
                <div className="flex items-center gap-2"><Agent label={r.label} /><span className="faint text-[12px] truncate" title={r.name}>{allRuns.find((x) => x.id === r.id)?.display_name || r.name}</span><Link href={`/benchmarks/?id=${r.id}`} className="ml-auto faint text-[12px] hover:underline">{tr("details →")}</Link></div>
                {filtered && fm[r.id] && <div className="text-[11.5px] mt-1" style={{ color: "var(--accent)" }} data-testid="kpis-filtered">{tr("Filtered: {n} of {t} tasks", { n: fm[r.id].tasks, t: r.metrics.tasks })}</div>}
                <div className={`grid gap-2 mt-3 ${R.length > 3 ? "grid-cols-2" : "grid-cols-3"}`}>
                  <Metric l={tr("Success")} v={m.tasks === 0 ? "–" : pct(m.success_rate, 1)} />
                  <Metric l={tr("Quality")} v={fx(m.avg_quality)} />
                  <Metric l={tr("Hard pass")} v={pct(m.hard_pass_rate, 0)} />
                  <Metric l={tr("Latency")} v={secs(m.avg_latency_s)} />
                  <Metric l={tr("Cost / task")} v={costText(m.cost_per_task_est_usd !== undefined || m.cost_per_task_usd ? m : r.metrics)} />
                  <Metric l={tr("Regression")} v={r.metrics.regression_rate === undefined ? "–" : pct(r.metrics.regression_rate)} bad={!!r.metrics.regression_rate} />
                </div>
              </div>
            ); })}
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 mt-3">
            <Card title={tr("Version metrics")} sub={tr("Higher is better · same dataset, rubric, judges")}>
              <Chart height={260} option={(t) => {
                const b = base(t);
                const ms: [string, string][] = [["success_rate", "Success rate"], ["hard_pass_rate", "Hard-constraint pass"], ["avg_quality", "Avg quality"]];
                return {
                  ...b, legend: { ...b.legend, data: labels.map(nm) },
                  tooltip: { ...b.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => pct(v) },
                  xAxis: { type: "category", data: ms.map((m) => tr(m[1])), ...b.axis },
                  yAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
                  series: R.map((r: any) => ({ name: nm(r.label), type: "bar", barGap: "8%", barMaxWidth: 26, itemStyle: { color: agentHex(t, r.label), borderRadius: [4, 4, 0, 0], borderColor: t.panel, borderWidth: 1 },
                    data: ms.map((m) => r.metrics[m[0]]), label: { show: R.length <= 3, position: "top", fontSize: 10.5, color: t["ink-2"], formatter: (p: any) => pct(p.value, 0) } })),
                };
              }} />
            </Card>
            <Card title={tr("Version trend")} sub={tr("Success rate across releases on the same dataset version and the same task set; debug rounds are left out")}>
              <Chart height={260} onClick={(p) => p.data?.id && router.push(`/benchmarks/?id=${p.data.id}`)} option={(t) => {
                const b = base(t);
                const g = R[0] ? (allRuns.find((x) => x.id === R[0].id) ? gk(allRuns.find((x) => x.id === R[0].id)) : R[0].dataset_version_id) : null;
                const inG = allRuns.filter((r) => r.status === "done" && gk(r) === g && !isDebug(r));
                const pinned = inG.filter((r) => r.config?.pinned);
                const fam = (r: any) => { const i = FAMILY_ORDER.indexOf(agentFamily(r.label)); return i < 0 ? 99 : i; };
                const hist = (pinned.length >= 2 ? pinned : inG).slice().sort((a, b) => fam(a) - fam(b) || a.created_at - b.created_at);
                return {
                  ...b, tooltip: { ...b.tooltip, trigger: "axis", valueFormatter: (v: number) => pct(v) }, legend: { ...b.legend, data: [tr("Success rate"), tr("Regression rate")] },
                  xAxis: { type: "category", data: hist.map((r) => `${r.display_name ? String(r.display_name).split(" · ")[0] : nm(r.label)}${isRealRun(r) ? "" : `\n${tr("simulated")}`}`), ...b.axis },
                  yAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
                  series: [
                    { name: tr("Success rate"), type: "line", data: hist.map((r) => ({ value: r.metrics.success_rate, id: r.id })), lineStyle: { width: 2, color: t.s1 }, itemStyle: { color: t.s1 }, symbolSize: 9 },
                    { name: tr("Regression rate"), type: "line", data: hist.map((r) => ({ value: r.metrics.regression_rate ?? null, id: r.id })), lineStyle: { width: 2, color: t.bad, type: "dashed" }, itemStyle: { color: t.bad }, symbolSize: 8 },
                  ],
                };
              }} />
            </Card>
            <Card title={tr("Category × version")} sub={tr("Success rate per task category · click a cell for its executions")}>
              <Chart height={Math.max(220, cats.length * 34 + 60)} onClick={(p) => router.push(`/failures/?agent=${labels[p.value[0]]}`)} option={(t) => {
                const b = base(t);
                const data: any[] = [];
                R.forEach((r: any, i: number) => cats.forEach((cname, j) => {
                  const v = r.metrics.category_success?.[cname];
                  if (v !== undefined) data.push({ value: [i, j, v, r.metrics.category_counts?.[cname]], label: { color: heatInk(t, v) } });
                }));
                return {
                  ...b, grid: { ...b.grid, top: 8, bottom: 40 },
                  tooltip: { ...b.tooltip, formatter: (p: any) => tr("{l} · {c}<br/><b>{p}</b> success ({n} tasks)", { l: nm(labels[p.value[0]]), c: tr(cats[p.value[1]]), p: pct(p.value[2], 0), n: p.value[3] }) },
                  xAxis: { type: "category", data: labels.map(nm), ...b.axis, splitArea: { show: false } },
                  yAxis: { type: "category", data: cats.map((c) => tr(c)), ...b.axis },
                  visualMap: { min: 0, max: 1, dimension: 2, orient: "horizontal", left: "center", bottom: 0, itemWidth: 10, itemHeight: 120, text: ["100%", "0%"], textStyle: { color: t["ink-2"], fontSize: 11 },
                    inRange: { color: [t["seq-0"], t["seq-1"], t["seq-2"], t["seq-3"], t["seq-4"]] } },
                  series: [{ type: "heatmap", data, itemStyle: { borderColor: t.panel, borderWidth: 2, borderRadius: 4 },
                    label: { show: true, formatter: (p: any) => pct(p.value[2], 0), fontSize: 11 } }],
                };
              }} />
            </Card>
            <Card title={tr("Quality vs cost")} sub={tr("One point per version · bubble size = average latency")}>
              <Chart height={Math.max(220, cats.length * 34 + 60)} onClick={(p) => p.data?.[3] && router.push(`/benchmarks/?id=${p.data[3]}`)} option={(t) => {
                const b = base(t);
                // 2026-12-08: runs with no cost data (Mock, old imported reports) sit in their own strip left of the axis,
                // never on the $0 line; bubble size spans the shown runs' min..max latency
                const cs = R.map((r: any) => costOf(r.metrics));
                const maxC = Math.max(0.01, ...cs.map((c: any) => c.v || 0));
                const lat = R.map((r: any) => Number(r.metrics.avg_latency_s || 0));
                const lo = Math.min(...lat), hi = Math.max(...lat);
                const size = (l: number) => 16 + (hi > lo ? ((l - lo) / (hi - lo)) * 26 : 8);
                const stripMin = -maxC * 0.32, stripMax = -maxC * 0.06;
                let nIdx = 0;
                const nNo = cs.filter((c: any) => c.v === null).length;
                const xOf = (c: any) => c.v !== null ? c.v : stripMin + (stripMax - stripMin) * ((nIdx++ + 0.5) / Math.max(1, nNo));
                return {
                  ...b, grid: { ...b.grid, top: 30, right: 30 }, legend: { ...b.legend, data: labels.map(nm) },
                  tooltip: { ...b.tooltip, trigger: "item", formatter: (p: any) => tr("{s}<br/>quality {q} · cost {c} / task<br/>latency {l} · success {r}", { s: p.seriesName, q: fx(p.data[1]), c: p.data[5] === null ? tr("no cost data") : `${p.data[6] ? "≈ " : ""}${usd(p.data[5])}`, l: secs(p.data[2]), r: pct(p.data[4]) }) },
                  xAxis: { type: "value", name: tr("cost per task (USD, estimated from tokens)"), nameLocation: "middle", nameGap: 26, ...b.axis, min: nNo ? stripMin * 1.1 : 0, max: maxC * 1.15,
                    axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => (v < 0 ? "" : usd(v)) } },
                  yAxis: { type: "value", name: tr("avg quality"), min: 0, max: 1, ...b.axis },
                  series: R.map((r: any, i: number) => ({
                    name: nm(r.label), type: "scatter",
                    itemStyle: { color: agentHex(t, r.label), opacity: 0.7, borderColor: t.panel, borderWidth: 2 },
                    symbolSize: (d: any) => size(d[2] || 0),
                    label: { show: true, position: (["right", "left", "top", "bottom"] as const)[i % 4], formatter: nm(r.label), color: t.ink, fontSize: 11 },
                    labelLayout: { hideOverlap: true, moveOverlap: "shiftY" },
                    ...(i === 0 && nNo ? { markArea: { silent: true, itemStyle: { color: t["panel-2"] || "rgba(128,128,128,.08)" },
                      label: { show: true, position: "insideTop", formatter: tr("no cost data"), color: t["ink-3"] || t.ink, fontSize: 11 },
                      data: [[{ xAxis: stripMin * 1.1 }, { xAxis: stripMax * 0.4 }]] } } : {}),
                    data: [[xOf(cs[i]), r.metrics.avg_quality, r.metrics.avg_latency_s, r.id, r.metrics.success_rate, cs[i].v, cs[i].est]],
                  })),
                };
              }} />
            </Card>
          </div>

          <Card className="mt-3" pad={false} title={tr("Per-task score differences")} sub={tr("Regressions are tasks that passed on the previous version and fail on the next")}
            right={<Tabs value={only} onChange={setOnly} items={[["diff", "Changed"], ["regress", "Regressions"], ["all", "All"]]} />}>
            <div className="flex flex-wrap items-center gap-2 px-4 pt-3" data-testid="compare-filters">
              <select className="select w-auto" aria-label={tr("Category")} value={filters.category} onChange={(e) => setFilters({ ...filters, category: e.target.value })}>
                <option value="">{tr("All categories")}</option>
                {uniq("parent_category").map((x) => <option key={"p" + x} value={x}>{tr(x)}</option>)}
                {uniq("subcategory").map((x) => <option key={x} value={x}>{"　" + tr(x)}</option>)}
              </select>
              <select className="select w-auto" aria-label={tr("Difficulty")} value={filters.difficulty} onChange={(e) => setFilters({ ...filters, difficulty: e.target.value })}>
                <option value="">{tr("Any difficulty")}</option>{uniq("difficulty").map((x) => <option key={x} value={x}>{tr(x)}</option>)}
              </select>
              <select className="select w-auto" aria-label={tr("Source")} value={filters.origin} onChange={(e) => setFilters({ ...filters, origin: e.target.value })}>
                <option value="">{tr("Any source")}</option>{uniq("origin").map((x) => <option key={x} value={x}>{tr(x)}</option>)}
              </select>
              <span className="text-[12px] faint">{tr("{n} tasks", { n: pool.length })}</span>
              {filtered && labels.map((l) => {
                const scored = pool.map((t: any) => t.scores[l]).filter(Boolean);
                return scored.length > 0 && (
                  <span key={l} className="tag">{l}: {tr("success {s} · quality {q} (on {n})", { s: pct(scored.filter((x: any) => x.success).length / scored.length, 0), q: fx(scored.reduce((a: number, x: any) => a + x.score, 0) / scored.length), n: scored.length })}</span>
                );
              })}
            </div>
            <div className="overflow-auto scroll-thin max-h-[520px] mt-2">
              <table className="tbl">
                <thead><tr><th>{tr("Task")}</th><th>{tr("Category")}</th><th>{tr("Split")}</th>{labels.map((l) => <th key={l}><Agent label={l} /></th>)}</tr></thead>
                <tbody>
                  {rows.map((t: any) => (
                    <tr key={t.task_id}>
                      <td className="max-w-[360px] truncate" title={t.title}>{maskText(t.title)}</td>
                      <td className="text-[12.5px] muted">{tr(t.subcategory)}</td>
                      <td><span className="tag">{tr(t.split)}</span></td>
                      {labels.map((l, i) => {
                        const s = t.scores[l];
                        const prev = i > 0 ? t.scores[labels[i - 1]] : null;
                        const reg = prev && prev.success && s && !s.success;
                        return (
                          <td key={l} style={reg ? { background: "var(--bad-soft)" } : undefined}>
                            {s ? (
                              <Link href={`/executions/?id=${s.execution_id}`} className="flex items-center gap-2">
                                <Verdict success={s.success} small /><span className="num text-[12.5px]">{fx(s.score)}</span>
                                {reg && <span className="text-[11px] font-semibold" style={{ color: "var(--bad)" }}>{tr("regressed")}</span>}
                                {!s.success && !reg && <span className="faint text-[11px] truncate max-w-[120px]">{tr(s.failure_category || "")}</span>}
                              </Link>
                            ) : <span className="faint">–</span>}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
              {!rows.length && <Empty>{tr("No tasks in this view.")}</Empty>}
            </div>
          </Card>
        </>
      )}
      {domain === "video_agent" && <div className="mt-3" data-testid="bench-stages"><WorkflowWorkspace sections={["stages"]} /></div>}
    </div>
  );
}

function Metric({ l, v, bad }: { l: string; v: React.ReactNode; bad?: boolean }) {
  const tr = useT();
  return <div><div className="text-[11px] faint">{l}</div><div className="text-[16px] font-semibold num" style={{ color: bad ? "var(--bad)" : undefined }}>{v}</div></div>;
}

function Progress({ p }: { p: any }) {
  const tr = useT();
  const f = p?.total ? p.done / p.total : 0;
  return (
    <span className="inline-flex items-center gap-2 text-[12px]">
      <Icon k="run" className="spin" size={12} />
      <span className="w-20 h-1.5 rounded-full" style={{ background: "var(--line)" }}><span className="block h-full rounded-full" style={{ width: `${f * 100}%`, background: "var(--accent)" }} /></span>
      <span className="num faint">{p?.done ?? 0}/{p?.total ?? "?"}</span>
    </span>
  );
}

function RunDetail({ id }: { id: string }) {
  const tr = useT();
  const router = useRouter();
  const { data: r, error, setData, reload } = useApi<any>(`/benchmarks/${id}`, (d) => (d && (d.status === "running" || d.status === "pending") ? 1500 : false));
  const [toast, setToast] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState<any>();
  const [err, setErr] = useState<Error>();
  const judge = useJudgeLabel();
  if (error) return <ErrorBox error={error} />;
  if (!r) return <Loading />;
  const m = r.metrics || {};
  async function suggest() {
    setBusy(true);
    try {
      const recs = await api<any[]>("/improvements/suggest", { body: { benchmark_run_id: id } });
      setToast(tr("{n} improvement proposal(s) created.", { n: recs.length }));
      router.push("/improvements/");
    } catch (e: any) { setToast(e.message); } finally { setBusy(false); }
  }
  const fails = Object.entries<number>(m.failure_categories || {});
  const live = r.status === "running" || r.status === "pending";
  const failed = r.results.filter((x: any) => !x.success).length;
  async function cancel() {
    setErr(undefined);
    try {
      const res = await api(`/benchmarks/${id}/cancel`, { body: {} });
      setToast(tr(res.status === "cancelled" ? "Cancelled." : "Cancel requested: the run stops at its next step."));
    } catch (e: any) { setErr(e); }
  }
  async function pin() {
    setErr(undefined);
    try {
      const res = await api(`/benchmarks/${id}/pin`, { body: {} });
      setData({ ...r, config: { ...(r.config || {}), pinned: res.pinned } });
    } catch (e: any) { setErr(e); }
  }
  async function regressions() {
    setErr(undefined);
    try { setAdded(await api(`/benchmarks/${id}/regressions`, { body: {} })); } catch (e: any) { setErr(e); }
  }
  return (
    <div className="fade-in">
      <div className="text-[12.5px] mb-1"><Link href="/benchmarks/" className="muted hover:underline">{tr("Benchmarks")}</Link><span className="faint"> / {r.id}</span></div>
      <PageHead title={r.name} sub={<span className="flex flex-wrap items-center gap-2"><Agent label={r.agent.label} /><span className="mono faint text-[12px]">{r.agent.key}</span>
        <Status s={r.status} /><span className="tag mono">{tr("dataset v{v} ({s})", { v: r.dataset_version.version, s: tr(r.dataset_version.status) })}</span>
        <span className="tag mono">{r.rubric_version}</span><span className="tag mono">{judge(r.judge_version)}</span><span className="tag mono">{r.scoring_version}</span><span className="tag">{tr("splits: {s}", { s: r.splits.map((x: string) => tr(x)).join(", ") })}</span></span>}
        right={<>
          <RolloutExportButton runId={r.id} testId="run-rollout-export" />
          <button className={`btn ${r.config?.pinned ? "btn-primary" : ""}`} data-testid="pin-milestone" onClick={pin}
            title={tr("Milestones are shown on the Overview trend when Milestones only is on")}>
            {r.config?.pinned ? `★ ${tr("Milestone")}` : `☆ ${tr("Pin as milestone")}`}</button>
          {r.baseline_run_id && <Link className="btn" href={`/benchmarks/?ids=${r.baseline_run_id},${r.id}`}>{tr("Compare with baseline")}</Link>}
          {live && <button className="btn" onClick={cancel} style={{ color: "var(--bad)" }}>{tr("Cancel benchmark")}</button>}
          {(r.status === "cancelled" || r.status === "failed") && <button className="btn btn-primary" data-testid="resume-run-detail" onClick={async () => {
            setErr(undefined);
            try { await api(`/benchmarks/${id}/resume`, { body: {} }); setToast(tr("Resumed: only the samples without a result run.")); reload(); } catch (e: any) { setErr(e); }
          }}>{tr("Resume")}</button>}
          {!live && failed > 0 && <button className="btn" onClick={regressions} disabled={!!added}>{tr("Add {n} failed task(s) as regression samples", { n: failed })}</button>}
          <button className="btn btn-primary" disabled={busy || r.status !== "done"} onClick={suggest}>{tr("Suggest improvements")}</button>
        </>} />
      {live && <div className="card p-4 mb-3 flex items-center gap-3"><Progress p={r.progress} /><span className="faint text-[13px]">{tr("Executing and scoring every sample…")}</span></div>}
      {!live && r.status !== "done" && (
        <div className="card p-3 mb-3 text-[13px]" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
          {tr("This benchmark did not finish ({s}). The numbers below cover only the samples that completed.", { s: tr(r.status) })}
          {m.error && <div className="mt-1">{m.error}</div>}
          {m.skipped_tasks?.length > 0 && <div className="mt-1">{tr("{n} sample(s) not run.", { n: m.skipped_tasks.length })}</div>}
        </div>
      )}
      {m.failed_tasks?.length > 0 && (
        <div className="card p-3 mb-3 text-[13px]" data-testid="failed-tasks" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
          {tr("{n} sample(s) raised an error and were skipped; the rest ran. Resume the run later to retry them.", { n: m.failed_tasks.length })}
          <div className="mt-1 mono text-[11.5px]">{m.failed_tasks.slice(0, 5).map((f: any) => `${short(f.task_id)}: ${f.error}`).join(" · ")}</div>
        </div>
      )}
      <ErrorBox error={err} />
      {added && (
        <div className="card p-3 mb-3 text-[13px]" data-testid="regressions-added">
          {tr("{n} regression sample(s) added in a new draft version v{v}.", { n: added.added_as_regression, v: added.version })}{" "}
          <Link className="underline" href={`/datasets/?v=${added.dataset_version_id}`}>{tr("Open it →")}</Link>
        </div>
      )}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3" data-demo-target="run-detail-kpis">
        <Kpi label={tr("Success rate")} value={pct(m.success_rate)} />
        <Kpi label={tr("Avg quality")} value={fx(m.avg_quality)} />
        <Kpi label={tr("Hard-constraint pass")} value={pct(m.hard_pass_rate)} />
        <Kpi label={tr("Avg latency")} value={secs(m.avg_latency_s)} />
        <Kpi label={tr("Cost per task")} value={costText(m)} sub={costOf(m).est ? tr("estimated from tokens") : costOf(m).v === null ? tr("no cost data") : undefined} />
        <Kpi label={tr("Regression rate")} value={m.regression_rate === undefined ? "–" : pct(m.regression_rate)} tone={m.regression_rate ? "bad" : undefined}
          sub={m.regressed_tasks ? tr("{a} regressed · {b} improved", { a: m.regressed_tasks.length, b: m.improved_tasks.length }) : tr("no baseline")} />
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 mt-3">
        <Card title={tr("By split")} sub={tr("hidden = held-out test")} attrs={{ "data-demo-target": "run-by-split" }}>
          <Chart height={200} option={(t) => {
            const b = base(t); const e = Object.entries<number>(m.by_split || {}).map(([k, v]) => [tr(k), v] as [string, number]);
            return { ...b, grid: { ...b.grid, top: 8 }, tooltip: { ...b.tooltip, trigger: "item", valueFormatter: (v: number) => pct(v) },
              xAxis: { type: "category", data: e.map((x) => x[0]), ...b.axis }, yAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
              series: [{ type: "bar", data: e.map((x) => x[1]), barWidth: 28, itemStyle: { color: agentHex(t, r.agent.label), borderRadius: [4, 4, 0, 0] }, label: { show: true, position: "top", formatter: (p: any) => pct(p.value, 0), color: t["ink-2"], fontSize: 11 } }] };
          }} />
        </Card>
        <Card title={tr("By difficulty")}>
          <Chart height={200} option={(t) => {
            const b = base(t); const e = ["easy", "medium", "hard"].filter((k) => k in (m.difficulty_success || {})).map((k) => [tr(k), m.difficulty_success[k]] as [string, number]);
            return { ...b, grid: { ...b.grid, top: 8 }, tooltip: { ...b.tooltip, trigger: "item", valueFormatter: (v: number) => pct(v) },
              xAxis: { type: "category", data: e.map((x) => x[0]), ...b.axis }, yAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
              series: [{ type: "bar", data: e.map((x) => x[1]), barWidth: 28, itemStyle: { color: agentHex(t, r.agent.label), borderRadius: [4, 4, 0, 0] }, label: { show: true, position: "top", formatter: (p: any) => pct(p.value, 0), color: t["ink-2"], fontSize: 11 } }] };
          }} />
        </Card>
        <Card title={tr("Failure categories")} sub={tr("click to drill down")} attrs={{ "data-demo-target": "run-failures" }}>
          {fails.length ? <Chart height={200} onClick={(p) => router.push(`/executions/?agent=${r.agent.label}&failure=${encodeURIComponent(p.name)}`)} option={(t) => {
            const b = base(t);
            return { ...b, grid: { ...b.grid, top: 4 }, tooltip: { ...b.tooltip, trigger: "item" }, xAxis: { type: "value", minInterval: 1, ...b.axis }, yAxis: { type: "category", data: fails.map((f) => f[0]), ...b.axis },
              series: [{ type: "bar", data: fails.map((f) => f[1]), barWidth: 12, itemStyle: { color: t.bad, borderRadius: [0, 4, 4, 0] }, label: { show: true, position: "right", color: t["ink-2"], fontSize: 11 } }] };
          }} /> : <Empty>{tr("No failures.")}</Empty>}
        </Card>
      </div>
      <Card title={tr("Results ({n})", { n: r.results.length })} className="mt-3" pad={false} attrs={{ "data-demo-target": "run-results" }}>
        <div className="overflow-auto scroll-thin max-h-[560px] mt-2">
          <table className="tbl">
            <thead><tr><th>{tr("Task")}</th><th>{tr("Category")}</th><th>{tr("Split")}</th><th>{tr("Source")}</th><th>{tr("Verdict")}</th><th>{tr("Score")}</th><th>{tr("Failure")}</th><th></th><th className="text-right">{tr("Latency")}</th></tr></thead>
            <tbody>
              {r.results.map((x: any) => {
                const reg = m.regressed_tasks?.includes(x.task_id);
                const imp = m.improved_tasks?.includes(x.task_id);
                return (
                  <tr key={x.id} className="click" onClick={() => router.push(`/executions/?id=${x.execution_id}`)} style={reg ? { background: "var(--bad-soft)" } : undefined}>
                    <td className="max-w-[360px] truncate">{maskText(x.title)}</td><td className="text-[12.5px] muted">{tr(x.subcategory)}</td><td><span className="tag">{tr(x.split)}</span></td>
                    <td><Origin o={x.origin} /></td><td><Verdict success={x.success} /></td><td><Score v={x.weighted_score} /></td>
                    <td className="text-[12.5px] muted">{x.failure_category ? tr(x.failure_category) : "–"}</td>
                    <td className="text-[11.5px] font-semibold">{reg ? <span style={{ color: "var(--bad)" }}>{tr("▼ regressed")}</span> : imp ? <span style={{ color: "var(--good)" }}>{tr("▲ fixed")}</span> : ""}</td>
                    <td className="text-right num">{secs(x.latency_s)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <Toast msg={toast} onDone={() => setToast(undefined)} />
    </div>
  );
}
