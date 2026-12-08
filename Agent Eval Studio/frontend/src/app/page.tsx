"use client";
import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Chart, base, agentHex } from "@/components/Chart";
import { Agent, Card, ErrorBox, Kpi, LegacyToggle, Loading, ReleasePill, Origin, PageHead, Score, Source, Verdict } from "@/components/ui";
import { ago, fx, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { agentName, useFocus, useShowLegacy } from "@/lib/focus";
import { maskText, useT } from "@/lib/i18n";
import { STAGE_LABEL } from "@/components/Workflow";

export default function Overview() {
  const tr = useT();
  const q = useQuery();
  const domain = q.get("domain") || "video_agent";            // Video Agent stays the default domain (spec v3 §1.1)
  const milestones = q.get("milestones") === "1";            // spec v5.0 S5-2: a view filter kept in the URL for demo links
  // 2026-12-08 cleanup: the page opens on the active frozen release; "Legacy V4" adds the V4 fixture history back
  const [showLegacy, setShowLegacy] = useShowLegacy();
  const focus = useFocus();
  const { data, error } = useApi<any>(q.ready ? `/overview?domain_id=${domain}${milestones ? "&milestones_only=true" : ""}${showLegacy ? "" : "&scope=release"}` : null, 8000);
  const doms = useApi<any[]>("/domains");
  const router = useRouter();
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const k = data.kpi;
  const lb = k.latest_benchmark;
  const cats: [string, string, number][] = Object.entries<any>(data.categories).flatMap(([p, subs]) => Object.entries<number>(subs).map(([c, n]) => [p, c, n] as [string, string, number]));
  cats.sort((a, b) => a[2] - b[2]);
  const fails = Object.entries<number>(data.failures).sort((a, b) => a[1] - b[1]);

  return (
    <div className="fade-in">
      <PageHead title={tr("Overview")} sub={<span className="flex flex-wrap items-center gap-2">
          <span>{tr("Is the agent's workflow getting better, where does it first fail, and what should we fix next?")}</span>
          {domain === "video_agent" && <ReleasePill />}
          {domain === "video_agent" && <LegacyToggle count={focus?.legacy?.run_ids?.length ?? 0} on={showLegacy} set={setShowLegacy} />}</span>}
        right={<>
          <select className="select w-auto" data-testid="domain-select" value={domain} onChange={(e) => setQuery({ domain: e.target.value || null }, true)}>
            {(doms.data || []).map((d) => <option key={d.id} value={d.id}>{tr(d.name)}{d.status === "skeleton" ? ` (${tr("skeleton")})` : ""}</option>)}
          </select>
          <Link className="btn" href="/benchmarks/">{tr("Compare versions")}</Link><Link className="btn btn-primary" href="/playground/">{tr("▶ Run live evaluation")}</Link></>} />
      {data.by_execution_source && Object.keys(data.by_execution_source).length > 0 && (
        <div className="flex flex-wrap items-center gap-2 mb-3 text-[12.5px]" data-testid="source-mix" data-demo-target="source-mix">
          <span className="faint">{tr("Scored executions by source")}:</span>
          {Object.entries<number>(data.by_execution_source).map(([s, n]) => <span key={s} className="inline-flex items-center gap-1"><Source s={s} /><span className="num">{n}</span></span>)}
          <span className="faint">· {tr("MOCK runs are demo and test data, never evidence about the real agent.")}</span>
        </div>
      )}

      {data.workflow_impact && <ImpactStrip w={data.workflow_impact} onOpen={(rid) => router.push(`/benchmarks/?id=${rid}`)} />}

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Kpi label={tr("Total tasks")} value={k.total_tasks} sub={tr("from requirements, variants & edge cases")} href="/tasks/" />
        <Kpi label={tr("Total executions")} value={k.total_executions} sub={tr("{r} real · {m} mock", { r: k.real_executions, m: k.total_executions - k.real_executions })} href="/executions/" />
        <Kpi label={tr("Task success rate")} value={pct(k.task_success_rate)} sub={tr("final verdict, human review wins")} href="/failures/" />
        <Kpi label={tr("Average quality score")} value={fx(k.avg_quality)} sub={tr("weighted rubric score, 0–1")} href="/executions/" />
        <Kpi label={tr("Pending human reviews")} value={k.pending_reviews} tone={k.pending_reviews ? "warn" : undefined} sub={tr("routed by review-policy-v2")} href="/reviews/" />
        <Kpi label={tr("Active dataset versions")} value={k.active_dataset_versions} sub={tr("published or frozen")} href="/datasets/" />
        <Kpi label={tr("Latest benchmark")} value={lb ? <span className="inline-flex items-center gap-2"><span className="text-[15px]"><Agent label={lb.label} /></span><span>{pct(lb.success_rate, 0)}</span></span> : "–"} sub={lb ? lb.name : tr("no runs yet")} href={lb ? `/benchmarks/?id=${lb.run_id}` : "/benchmarks/"} />
        <Kpi label={tr("Real agent executions")} value={k.real_executions} tone={k.real_executions ? "good" : undefined} sub={tr("万镜 Agent (REAL label)")} href="/executions/?mode=real" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 mt-3">
        <TrendCard data={data} milestones={milestones} releaseId={focus?.release?.version_id} onOpen={(rid) => router.push(`/benchmarks/?id=${rid}`)} />
        <Card title={tr("Failure categories")} sub={tr("All executions, click to drill down")}>
          {fails.length ? (
            <Chart height={250} onClick={(p) => router.push(`/executions/?failure=${encodeURIComponent(fails[p.dataIndex][0])}`)} option={(t) => {
              const b = base(t);
              return {
                ...b, grid: { ...b.grid, top: 4 },
                tooltip: { ...b.tooltip, trigger: "item" },
                xAxis: { type: "value", ...b.axis, minInterval: 1 },
                yAxis: { type: "category", data: fails.map((f) => tr(f[0])), ...b.axis },
                series: [{ type: "bar", data: fails.map((f) => f[1]), barWidth: 14, itemStyle: { color: t.bad, borderRadius: [0, 4, 4, 0] },
                  label: { show: true, position: "right", color: t["ink-2"], fontSize: 11 } }],
              };
            }} />
          ) : <div className="faint text-[13px] py-16 text-center">{tr("No failures recorded.")}</div>}
        </Card>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 mt-3">
        <Card title={tr("Task category distribution")} sub={tr("Taxonomy tax-v1 · click a bar to open those tasks")}>
          <Chart height={Math.max(220, cats.length * 26 + 20)} onClick={(p) => router.push(`/tasks/?category=${encodeURIComponent(cats[p.dataIndex][1])}`)} option={(t) => {
            const b = base(t);
            return {
              ...b, grid: { ...b.grid, top: 4 },
              tooltip: { ...b.tooltip, trigger: "item", formatter: (p: any) => `${tr(cats[p.dataIndex][0])} / <b>${p.name}</b>: ${p.value}` },
              xAxis: { type: "value", ...b.axis, minInterval: 1 },
              yAxis: { type: "category", data: cats.map((c) => tr(c[1])), ...b.axis },
              series: [{ type: "bar", data: cats.map((c) => c[2]), barWidth: 12, itemStyle: { color: t.s1, borderRadius: [0, 4, 4, 0] },
                label: { show: true, position: "right", color: t["ink-2"], fontSize: 11 } }],
            };
          }} />
        </Card>
        <Card title={tr("Recent executions")} sub={tr("Live: Playground, benchmarks, imports")} className="xl:col-span-2" pad={false}>
          <div className="overflow-auto max-h-[340px] scroll-thin mt-2">
            <table className="tbl">
              <thead><tr><th>{tr("Task")}</th><th>{tr("Agent")}</th><th>{tr("Data")}</th><th>{tr("Score")}</th><th>{tr("Verdict")}</th><th>{tr("Failure")}</th><th>{tr("When")}</th></tr></thead>
              <tbody>
                {data.recent.map((r: any) => (
                  <tr key={r.execution_id} className="click" onClick={() => router.push(`/executions/?id=${r.execution_id}`)}>
                    <td className="max-w-[320px] truncate" title={r.title}>{maskText(r.title)}<div className="faint text-[11.5px]">{tr(r.category)} · {tr(r.difficulty)}</div></td>
                    <td><Agent label={r.agent} /></td>
                    <td><Origin o={r.verified ? "human_verified" : r.origin} /></td>
                    <td><Score v={r.score} /></td>
                    <td><Verdict success={r.success} /></td>
                    <td className="muted text-[12.5px] whitespace-nowrap">{r.failure_category ? tr(r.failure_category) : "–"}</td>
                    <td className="faint text-[12px] whitespace-nowrap">{ago(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}


/** spec v4 overview fix: real workflow runs and the mock simulator are separate series, never one connected line.
 *  v5.2.x: inside a series each dataset version is its own tab, so two datasets never share an axis (a harder release
 *  suite would otherwise read as a drop). A dataset with one run shows a baseline scorecard instead of a lone dot. */
function TrendCard({ data, milestones, releaseId, onOpen }: { data: any; milestones: boolean; releaseId?: string; onOpen: (runId: string) => void }) {
  const tr = useT();
  const focus = useFocus();
  const wf: any[] = data.workflow_trend ?? [];
  const mock: any[] = data.mock_trend ?? (data.workflow_trend ? [] : data.trend ?? []);
  const [pick, setPick] = useState<"workflow" | "mock" | null>(null);
  const [dsPick, setDsPick] = useState<string | null>(null);
  const kind = pick ?? (wf.length ? "workflow" : "mock");
  const pts = kind === "workflow" ? wf : mock;
  // dataset groups in release order of their first run; the default tab is the one with the most runs (a real trend
  // first), ties going to the dataset run most recently
  const groups: { id: string; pts: any[] }[] = [];
  for (const p of pts) {
    const id = p.group || p.dataset_version_id || p.dataset || "";        // same caliber: a subset is its own group
    let g = groups.find((x) => x.id === id);
    if (!g) groups.push((g = { id, pts: [] }));
    g.pts.push(p);
  }
  const latest = (g: { pts: any[] }) => Math.max(...g.pts.map((p) => p.created_at || 0));
  // the active frozen release is the default tab when it is in the series (2026-12-08 cleanup)
  // default tab: the standard Core-14 set, then the active frozen release, then the group with the most runs
  const best = groups.find((g) => g.pts[0]?.subset === "core-14") ?? groups.find((g) => releaseId && g.id === releaseId)
    ?? [...groups].sort((a, b) => b.pts.length - a.pts.length || latest(b) - latest(a))[0];
  const active = groups.find((g) => g.id === dsPick) ?? best;
  const activePts: any[] = active?.pts ?? [];
  const label = kind === "workflow" ? tr("Real Workflow: live and imported runs (real LLM, mocked media)") : tr("Mock Demo: deterministic simulator, never evidence about the real agent");
  return (
    <Card title={tr("Agent version trend")} className="xl:col-span-2" attrs={{ "data-demo-target": "trend-card" }}
      sub={<span className="flex flex-wrap items-center gap-2"><span>{tr("Benchmark success rate (solid) and average quality (dashed), in release order")}</span>
        <span className="pill" data-testid="trend-active" style={kind === "workflow" ? { color: "var(--good)", background: "var(--good-soft)" } : { color: "var(--ink-2)", background: "var(--panel-2)" }}>{label}</span></span>}
      right={<div className="flex flex-wrap gap-2 justify-end">
        <div className="flex gap-1" data-testid="milestone-toggle">
          {[true, false].map((on) => (
            <button key={String(on)} className={`btn btn-sm ${milestones === on ? "btn-primary" : ""}`} data-testid={on ? "milestones-only" : "milestones-all"}
              onClick={() => setQuery({ milestones: on ? "1" : null }, true)}
              title={on ? tr("Only runs pinned as milestones on the Benchmarks page") : tr("Every finished run, nothing is hidden or deleted")}>
              {tr(on ? "Milestones only" : "All runs")}{on && <span className="faint num"> {data.pinned_count ?? 0}</span>}</button>
          ))}
        </div>
        <div className="flex gap-1" data-testid="trend-switch">
        {(["workflow", "mock"] as const).map((k) => (
          <button key={k} className={`btn btn-sm ${kind === k ? "btn-primary" : ""}`} onClick={() => { setPick(k); setDsPick(null); }}>
            {tr(k === "workflow" ? "Real Workflow" : "Mock Demo")} <span className="faint num">{(k === "workflow" ? wf : mock).length}</span></button>
        ))}
        </div>
      </div>}>
      {groups.length >= 2 && (
        <div className="flex flex-wrap gap-1.5 mb-2" data-testid="trend-dataset-tabs" role="tablist">
          {groups.map((g) => {
            const p0 = g.pts[0], on = g.id === active?.id;
            return (
              <button key={g.id} role="tab" aria-selected={on} data-testid="trend-dataset-tab" data-dataset={g.id}
                className={`btn btn-sm ${on ? "btn-primary" : ""}`} onClick={() => setDsPick(g.id)} title={p0.dataset}>
                <span className="truncate max-w-[260px]">{p0.dataset || tr("dataset")}{p0.subset_label ? ` · ${p0.subset_label}` : ""}</span>
                <span className="pill text-[10.5px]" style={on ? { background: "rgba(255,255,255,.2)", color: "inherit" } : { background: "var(--panel-2)", color: "var(--ink-2)" }}>
                  {tr(p0.subset ? "same tasks, subset" : p0.dataset_tier === "regression" ? "regression set" : "release set")}</span>
                {(p0.task_count ?? p0.sample_count) != null && <span className="num" style={{ opacity: .75 }}>· {tr("{n} tasks in set", { n: p0.task_count ?? p0.sample_count })}</span>}
                <span className="num" style={{ opacity: .75 }}>({g.pts.length})</span>
              </button>
            );
          })}
        </div>
      )}
      {activePts.length === 1 ? <BaselineCard p={activePts[0]} onOpen={onOpen} /> : activePts.length ? (
        <Chart height={250} onClick={(p) => p.data?.run_id && onOpen(p.data.run_id)} option={(t) => {
          const b = base(t);
          const line = (key: string, dashed: boolean, c: string) => ({
            name: tr(dashed ? "Average quality" : "Success rate"), type: "line", connectNulls: false, symbolSize: dashed ? 6 : 9,
            data: activePts.map((p) => ({ value: p[key], run_id: p.run_id })),
            lineStyle: { width: 2, color: c, type: dashed ? "dashed" : "solid" }, itemStyle: { color: c },
            ...(dashed ? {} : { label: { show: true, formatter: (q: any) => pct(q.value, 0), color: t["ink-2"], fontSize: 11, position: "bottom" } }),
          });
          return {
            ...b, legend: { ...b.legend },
            tooltip: { ...b.tooltip, trigger: "axis", valueFormatter: (v: number) => pct(v) },
            xAxis: { type: "category", data: activePts.map((p) => agentName(focus, p.label)), ...b.axis },
            yAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
            series: [line("success_rate", false, t.s1), line("avg_quality", true, t.s2)],
          };
        }} />
      ) : <div className="faint text-[13px] py-16 text-center">{milestones
        ? tr("No milestone in this series yet: pin runs on a benchmark's page, or switch to All runs.")
        : tr(kind === "workflow" ? "No real workflow benchmark yet: import a report or run WF-LIVE." : "Run a benchmark to see the trend.")}</div>}
    </Card>
  );
}

/** A dataset with a single run: its scorecard and stage (or split) breakdown, until a second run makes a trend. */
function BaselineCard({ p, onOpen }: { p: any; onOpen: (runId: string) => void }) {
  const tr = useT();
  const stages = Object.entries<number>(p.stage_pass_rate || {});
  const splits = Object.entries<number>(p.by_split || {}).sort(([a], [b]) => ["dev", "val", "hidden"].indexOf(a) - ["dev", "val", "hidden"].indexOf(b));
  const bars: [string, number][] = stages.length ? stages.map(([k, v]) => [tr(STAGE_LABEL[k] || k), v]) : splits.map(([k, v]) => [tr(k), v]);
  const tile = (l: string, v: React.ReactNode, testid: string) => (
    <div className="rounded-lg px-3 py-2" style={{ background: "var(--panel-2)" }} data-testid={testid}>
      <div className="text-[11px] faint">{l}</div><div className="num text-[17px] font-semibold">{v}</div></div>);
  return (
    <div data-testid="trend-baseline" className="cursor-pointer" role="link" tabIndex={0} onClick={() => onOpen(p.run_id)}
      onKeyDown={(e) => { if (e.key === "Enter") onOpen(p.run_id); }} title={tr("Open this benchmark")}>
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <span className="pill" data-testid="trend-baseline-badge" style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>
          {tr(p.dataset_tier === "regression" ? "First run on this regression set" : "First release-tier baseline")} · {tr("a trend line appears after the next run")}</span>
        <Agent label={p.label} /><span className="faint text-[12px] truncate">{p.name}</span>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-3">
        <div>
          <div className="grid grid-cols-3 gap-2">
            {tile(tr("Success rate"), pct(p.success_rate, 1), "baseline-success")}
            {tile(tr("Average quality"), p.avg_quality == null ? "–" : pct(p.avg_quality, 1), "baseline-quality")}
            {tile(tr("Shots clean"), pct(p.shots_clean_rate, 1), "baseline-shots")}
            {tile(tr("Edit consistency"), p.edits ? `${p.edits_passed ?? 0}/${p.edits}` : "–", "baseline-edits")}
            {tile(tr("Unknown refs"), p.unknown_refs ?? "–", "baseline-unknown")}
            {tile(tr("Hard pass"), pct(p.hard_pass_rate, 0), "baseline-hard")}
          </div>
          {splits.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 mt-2 text-[12px]" data-testid="baseline-splits">
              <span className="faint">{tr("Success by split")}:</span>
              {splits.map(([k, v]) => <span key={k} className="pill num" style={{ background: "var(--panel-2)", color: "var(--ink-2)" }}>{tr(k)} {pct(v, 0)}</span>)}
            </div>
          )}
        </div>
        {bars.length > 0 && (
          <Chart height={Math.max(150, bars.length * 22 + 20)} option={(t) => {
            const b = base(t);
            const rows = [...bars].reverse();
            return {
              ...b, grid: { ...b.grid, top: 4, left: 4, right: 36, containLabel: true },
              tooltip: { ...b.tooltip, trigger: "item", valueFormatter: (v: number) => pct(v, 0) },
              xAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
              yAxis: { type: "category", data: rows.map((r) => r[0]), ...b.axis },
              series: [{ type: "bar", barWidth: 10, data: rows.map((r) => ({ value: r[1], itemStyle: { color: r[1] >= 0.9999 ? t.good : r[1] >= 0.7 ? t.warn : t.bad, borderRadius: [0, 4, 4, 0] } })),
                label: { show: true, position: "right", formatter: (q: any) => pct(q.value, 0), color: t["ink-2"], fontSize: 11 } }],
            };
          }} />
        )}
      </div>
    </div>
  );
}


/** spec v5.0 S5-2 + v5.1 UI51-3: the headline workflow leap, earliest vs latest real workflow run in release order,
 *  styled as the page's hero (soft accent surface, left accent bar, bold delta pills). */
function ImpactStrip({ w, onOpen }: { w: any; onOpen: (runId: string) => void }) {
  const tr = useT();
  const a = w.baseline, b = w.latest;
  const edits = (x: any) => (x.edits ? `${x.edits_passed}/${x.edits}` : "–");
  const better = (x: number | null, y: number | null, lowerIsBetter = false) =>
    x == null || y == null || x === y ? null : lowerIsBetter ? y < x : y > x;
  const pill = (text: string | null, good: boolean | null, testid: string) => text === null ? null : (
    <span className="delta-pill" data-testid={testid}
      style={good === null ? { background: "var(--panel-2)", color: "var(--ink-2)" } : good ? { background: "var(--good-soft)", color: "var(--good)" } : { background: "var(--bad-soft)", color: "var(--bad)" }}>{text}</span>);
  const sign = (n: number) => (n > 0 ? `+${n}` : `${n}`);
  const dShots = a.shots_clean_rate != null && b.shots_clean_rate != null ? Math.round((b.shots_clean_rate - a.shots_clean_rate) * 100) : null;
  const dUnknown = a.unknown_refs != null && b.unknown_refs != null ? b.unknown_refs - a.unknown_refs : null;
  const dEdits = a.edits && b.edits ? b.edits_passed - a.edits_passed : null;
  const cell = (label: string, from: string, to: string, good: boolean | null, delta: React.ReactNode, testid: string) => (
    <div className="flex-1 min-w-[170px] px-5 py-3" data-testid={testid}>
      <div className="text-[11.5px] faint">{label}</div>
      <div className="num text-[20px] font-semibold flex items-baseline gap-1.5 mt-0.5">
        <span className="muted text-[14px] font-normal">{from}</span><span className="faint text-[13px]">→</span>
        <span style={{ color: good === null ? undefined : good ? "var(--good)" : "var(--bad)" }}>{to}</span>
        <span className="ml-1 self-center">{delta}</span>
      </div>
    </div>
  );
  return (
    <div className="card impact-hero mb-3 flex flex-wrap items-stretch" data-testid="impact-strip" data-demo-target="impact-strip">
      <div className="pl-6 pr-4 py-3 min-w-[220px]">
        <div className="text-[11px] uppercase tracking-[.06em] font-semibold" style={{ color: "var(--accent)" }}>{tr("Workflow impact")}</div>
        <div className="text-[12.5px] flex items-center gap-1.5 mt-1">
          <button className="hover:underline" onClick={() => onOpen(a.run_id)}><Agent label={a.label} /></button><span className="faint">→</span>
          <button className="hover:underline" onClick={() => onOpen(b.run_id)}><Agent label={b.label} /></button>
        </div>
        {!w.same_dataset && <div className="text-[11px] faint mt-1">{tr("different datasets: compare with care")}</div>}
      </div>
      {cell(tr("Shots clean"), pct(a.shots_clean_rate, 0), pct(b.shots_clean_rate, 0), better(a.shots_clean_rate, b.shots_clean_rate),
        pill(dShots === null ? null : `${sign(dShots)}%`, dShots === null ? null : better(a.shots_clean_rate, b.shots_clean_rate), "delta-shots"), "impact-shots")}
      {cell(tr("Unknown refs"), String(a.unknown_refs ?? "–"), String(b.unknown_refs ?? "–"), better(a.unknown_refs, b.unknown_refs, true),
        pill(dUnknown === null ? null : sign(dUnknown), dUnknown === null ? null : better(a.unknown_refs, b.unknown_refs, true), "delta-unknown"), "impact-unknown")}
      {cell(tr("Edit consistency"), edits(a), edits(b), better(a.edit_consistency, b.edit_consistency),
        pill(dEdits === null ? null : `${sign(dEdits)}/${b.edits}`, dEdits === null ? null : better(a.edit_consistency, b.edit_consistency), "delta-edits"), "impact-edits")}
    </div>
  );
}
