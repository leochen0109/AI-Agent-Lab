"use client";
/* Overview (2026-12-08 IA restructure): only the conclusions. One comparison basis (?scope=), four cards (current
   version vs the one before, quality, what needs a person, the dataset in use), the version trend on that basis and
   a short "next steps" list. Counts, category charts and recent runs live on their own pages now. */
import React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Chart, base } from "@/components/Chart";
import { Agent, Card, ErrorBox, Kpi, Loading, PageHead, ReleasePill, ScopeSelect } from "@/components/ui";
import { fx, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { agentName, useFocus } from "@/lib/focus";
import { inScope, useScope } from "@/lib/scope";
import { STAGE_LABEL } from "@/components/Workflow";

export default function Overview() {
  const tr = useT();
  const q = useQuery();
  const router = useRouter();
  const domain = q.get("domain") || "video_agent";
  const milestones = q.get("milestones") === "1";
  const focus = useFocus();
  const { data, error } = useApi<any>(q.ready ? `/overview?domain_id=${domain}&scope=release` : null, 8000);
  const doms = useApi<any[]>("/domains");
  const all: any[] = data?.trend ?? [];
  const releaseId = focus?.release?.version_id;
  const [scope, setScope, avail] = useScope(all, releaseId);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const inBasis = all.filter((p) => inScope(p, scope, releaseId));
  const pts = milestones ? inBasis.filter((p) => p.pinned) : inBasis;
  // "all runs" mixes task sets: the line is then drawn per group, never across them
  const groups: Record<string, any[]> = {};
  for (const p of pts) (groups[p.group || p.dataset_version_id] ||= []).push(p);
  const line = Object.values(groups).sort((a, b) => b.length - a.length)[0] ?? [];
  const cur = line[line.length - 1], prev = line[line.length - 2];
  const k = data.kpi;
  const delta = (a?: number | null, b?: number | null) => (a == null || b == null ? null : Math.round((a - b) * 1000) / 10);
  const dS = delta(cur?.success_rate, prev?.success_rate), dQ = delta(cur?.avg_quality, prev?.avg_quality);
  const sign = (d: number | null, unit: string) => (d == null ? "" : `${d > 0 ? "+" : ""}${d}${unit}`);
  const rel = focus?.release;
  const weakest = cur ? Object.entries<number>(cur.stage_pass_rate || {}).sort((a, b) => a[1] - b[1])[0] : undefined;
  const next: [string, string, string][] = [];
  if (weakest && weakest[1] < 1) next.push([tr("Weakest stage of {v}: {s} ({p} pass)", { v: agentName(focus, cur.label), s: tr(STAGE_LABEL[weakest[0]] || weakest[0]), p: pct(weakest[1], 0) }), `/failures/`, "next-weak-stage"]);
  if (k.pending_reviews) next.push([tr("{n} results wait for a person to confirm", { n: k.pending_reviews }), "/labeling/?tab=review", "next-reviews"]);
  if (cur && cur.success_rate < 1) next.push([tr("Open the failed tasks of {v}", { v: agentName(focus, cur.label) }), `/benchmarks/?id=${cur.run_id}`, "next-failed"]);
  if (!next.length) next.push([tr("Nothing waiting. Run the Core-14 set after the next change."), "/benchmarks/", "next-none"]);

  return (
    <div className="fade-in">
      <PageHead title={tr("Overview")} sub={<span className="flex flex-wrap items-center gap-2">
          <span>{tr("Is the agent getting better, where does it fail first, and what needs doing next?")}</span>{domain === "video_agent" && <ReleasePill />}</span>}
        right={<>
          <select className="select w-auto" data-testid="domain-select" value={domain} onChange={(e) => setQuery({ domain: e.target.value || null }, true)}>
            {(doms.data || []).map((d) => <option key={d.id} value={d.id}>{tr(d.name)}{d.status === "skeleton" ? ` (${tr("skeleton")})` : ""}</option>)}
          </select>
          <Link className="btn btn-primary" href="/benchmarks/">{tr("Compare versions")}</Link></>} />

      <div className="flex flex-wrap items-center gap-3 mb-3">
        <ScopeSelect value={scope} onChange={setScope} available={avail} />
        <label className="inline-flex items-center gap-1.5 text-[12.5px] muted" title={tr("Only runs pinned as milestones on the Benchmarks page")}>
          <input type="checkbox" checked={milestones} data-testid="milestones-only" onChange={(e) => setQuery({ milestones: e.target.checked ? "1" : null }, true)} />
          {tr("Releases only")}</label>
        {scope === "mock" && <span className="pill" style={{ color: "var(--ink-2)", background: "var(--panel-2)" }}>{tr("Simulated data: never evidence about the real agent")}</span>}
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="overview-kpis" data-demo-target="overview-kpis">
        <Kpi label={tr("Current version success")} href={cur ? `/benchmarks/?id=${cur.run_id}` : "/benchmarks/"}
          value={cur ? <span className="inline-flex items-baseline gap-2">{pct(cur.success_rate, 1)}{dS != null && <span className="text-[13px]" style={{ color: dS >= 0 ? "var(--good)" : "var(--bad)" }}>{sign(dS, "%")}</span>}</span> : "–"}
          sub={cur ? `${agentName(focus, cur.label)}${prev ? ` · ${tr("vs {v}", { v: agentName(focus, prev.label) })}` : ""}` : tr("no run on this basis yet")} />
        <Kpi label={tr("Average quality")} value={cur ? <span className="inline-flex items-baseline gap-2">{fx(cur.avg_quality)}{dQ != null && <span className="text-[13px]" style={{ color: dQ >= 0 ? "var(--good)" : "var(--bad)" }}>{sign(dQ / 100, "")}</span>}</span> : "–"}
          sub={tr("weighted rubric score, 0–1")} href={cur ? `/benchmarks/?id=${cur.run_id}` : "/benchmarks/"} />
        <Kpi label={tr("Waiting for a person")} value={k.pending_reviews} tone={k.pending_reviews ? "warn" : undefined} sub={tr("results to confirm or correct")} href="/labeling/?tab=review" />
        <Kpi label={tr("Dataset in use")} value={rel ? <span className="text-[18px]">{rel.label}</span> : k.active_dataset_versions}
          sub={rel ? `${tr(rel.status === "frozen" ? "Frozen" : rel.status)} · ${tr("{n} tasks", { n: rel.sample_count })}${rel.hidden_total ? ` · ${tr("hidden set reviewed {a}/{b}", { a: rel.hidden_reviewed ?? 0, b: rel.hidden_total })}` : ""}` : tr("published or frozen")}
          href={rel ? `/datasets/?v=${rel.version_id}` : "/datasets/"} />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 mt-3">
        <Card title={tr("Version trend")} className="xl:col-span-2" attrs={{ "data-demo-target": "trend-card", "data-testid": "trend-card" }}
          sub={line[0] ? `${line[0].dataset}${line[0].subset_label ? ` · ${line[0].subset_label}` : ""} · ${tr("{n} tasks in set", { n: line[0].task_count ?? line[0].sample_count })} · ${tr("success rate (solid), average quality (dashed)")}${data?.debug_rounds ? ` · ${tr("{n} debug round(s) folded", { n: data.debug_rounds })}` : ""}` : undefined}>
          {line.length === 1 ? <BaselineCard p={line[0]} onOpen={(rid) => router.push(`/benchmarks/?id=${rid}`)} /> : line.length ? (
            <Chart height={260} onClick={(p) => p.data?.run_id && router.push(`/benchmarks/?id=${p.data.run_id}`)} option={(t) => {
              const b = base(t);
              const mk = (key: string, dashed: boolean, c: string) => ({
                name: tr(dashed ? "Average quality" : "Success rate"), type: "line", symbolSize: dashed ? 6 : 9,
                data: line.map((p) => ({ value: p[key], run_id: p.run_id })),
                lineStyle: { width: 2, color: c, type: dashed ? "dashed" : "solid" }, itemStyle: { color: c },
                ...(dashed ? {} : { label: { show: true, formatter: (x: any) => pct(x.value, 0), color: t["ink-2"], fontSize: 11, position: "bottom" } }),
              });
              return { ...b, legend: { ...b.legend }, tooltip: { ...b.tooltip, trigger: "axis", valueFormatter: (v: number) => pct(v) },
                xAxis: { type: "category", data: line.map((p) => agentName(focus, p.label)), ...b.axis },
                yAxis: { type: "value", min: 0, max: 1, ...b.axis, axisLabel: { ...b.axis.axisLabel, formatter: (v: number) => `${v * 100}%` } },
                series: [mk("success_rate", false, t.s1), mk("avg_quality", true, t.s2)] };
            }} />
          ) : <div className="faint text-[13px] py-16 text-center">{tr("No run on this comparison basis yet.")}</div>}
          {scope === "all" && Object.keys(groups).length > 1 && <div className="faint text-[11.5px] mt-1">{tr("Only the task set with the most runs is drawn; pick a comparison basis to see another.")}</div>}
        </Card>
        <Card title={tr("Next steps")} attrs={{ "data-testid": "next-steps", "data-demo-target": "next-steps" }}>
          <ol className="space-y-2 mt-1">
            {next.map(([text, href, id], i) => (
              <li key={id} data-testid={id}><Link href={href} className="flex items-start gap-2 text-[13px] hover:underline">
                <span className="num faint w-4">{i + 1}.</span><span>{text}</span></Link></li>
            ))}
          </ol>
        </Card>
      </div>
    </div>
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
        <Agent label={p.label} /><span className="faint text-[12px] truncate" title={p.name}>{p.display_name || p.name}</span>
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


