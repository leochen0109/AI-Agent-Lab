"use client";
/* Workflow evaluation (spec v2.1, layout v5.1 UI51-4): stage comparison first, then fixtures and reports from the video
   agent, then shot spot review. */
import Link from "next/link";
import React, { useMemo, useState } from "react";
import { Agent, Card, Empty, ErrorBox, HeatCell, Icon, KV, LegacyToggle, Loading, PageHead, ReleasePill } from "@/components/ui";
import { ShotReviewButtons, ShotText, STAGE_LABEL, STAGE_ORDER } from "@/components/Workflow";
import { API, api, pct, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { agentName, useFocus, useShowLegacy } from "@/lib/focus";
import { ModelSelector } from "@/components/ModelSelector";

export default function WorkflowPage() {
  const tr = useT();
  const st = useApi<any>("/workflow/status");
  const runs = useApi<any[]>("/benchmarks", 8000);
  const [msg, setMsg] = useState<string>();
  const [busy, setBusy] = useState<string>();
  // the video agent's workflow runs only (other Domain Packs report stage metrics too, under their own pages)
  // 2026-12-08 cleanup: the release in focus first; legacy V4 runs (V4 fixtures, imported V4 reports) behind "Legacy V4"
  const [showLegacy, setShowLegacy] = useShowLegacy();
  const focus = useFocus();
  const allWf = useMemo(() => (runs.data || []).filter((r) => r.metrics?.workflow && (r.domain_id || "video_agent") === "video_agent"), [runs.data]);
  const legacyCount = allWf.filter((r) => r.legacy).length;
  const wfRuns = useMemo(() => allWf.filter((r) => showLegacy || !r.legacy), [allWf, showLegacy]);
  // one dataset version at a time (an 18-task regression set and a 54-task release set never share columns); the
  // default tab is the dataset with the most runs, ties going to the one run most recently (same rule as Overview)
  const groups = useMemo(() => {
    const out: { id: string; dataset: string; tier: string; runs: any[] }[] = [];
    for (const r of wfRuns) {
      const id = r.group || r.dataset_version_id;                  // a task subset is its own column group
      let g = out.find((x) => x.id === id);
      if (!g) out.push((g = { id, dataset: (r.dataset || r.dataset_version_id.slice(-6)) + (r.subset_label ? ` · ${r.subset_label}` : ""), tier: "", runs: [] }));
      g.runs.push(r);
    }
    return out;
  }, [wfRuns]);
  const [dsPick, setDsPick] = useState<string | null>(null);
  const newest = (g: { runs: any[] }) => Math.max(...g.runs.map((r) => r.created_at || 0));
  const best = groups.find((g) => g.id.endsWith("|core-14")) ?? groups.find((g) => g.id === focus?.release?.version_id)
    ?? [...groups].sort((a, b) => b.runs.length - a.runs.length || newest(b) - newest(a))[0];
  const group = groups.find((g) => g.id === dsPick) ?? best;
  const dsRuns: any[] = group?.runs ?? [];
  const [picked, setPicked] = useState<Record<string, string[]>>({});
  // default: the dataset's pinned milestones (baseline → … → latest); without any, its 4 newest runs
  const pinned = dsRuns.filter((r) => r.config?.pinned).map((r) => r.id);
  const chosen = (group && picked[group.id]) ?? (pinned.length ? pinned : dsRuns.slice(0, 4).map((r) => r.id));
  const setChosen = (ids: string[]) => group && setPicked({ ...picked, [group.id]: ids });
  const [spotRun, setSpotRun] = useState<string>("");
  const [allReports, setAllReports] = useState(false);
  // newest first by the report's own start time; the top 5 by default (spec v5.1 UI51-4)
  const reports: any[] = useMemo(() => [...(st.data?.reports || [])].sort((a, b) => String(b.started || "").localeCompare(String(a.started || ""))), [st.data]);
  const shownReports = allReports ? reports : reports.slice(0, 5);
  // columns in release order, oldest on the left (same rule as the Benchmarks stage matrix)
  const byRelease = (rs: any[]) => [...rs].sort((a, b) => (a.released_at || 0) - (b.released_at || 0) || a.created_at - b.created_at);

  async function act(key: string, fn: () => Promise<string>) {
    setBusy(key); setMsg(undefined);
    try { setMsg(await fn()); st.reload(); runs.reload(); } catch (e: any) { setMsg(e.message); } finally { setBusy(undefined); }
  }
  const s = st.data;
  return (
    <div className="fade-in space-y-3">
      <PageHead title={tr("Workflow")} sub={<span className="flex flex-wrap items-center gap-2"><span>{tr("Evaluates what the video agent writes and calls (script, anchors, storyboard, prompts, tool calls), not how the video model draws. V5 workflow contract.")}</span><ReleasePill />
          <LegacyToggle count={legacyCount} on={showLegacy} set={setShowLegacy} testId="workflow-legacy" /></span>} />
      <ErrorBox error={st.error} />
      {msg && <div className="card p-3 text-[13px]">{tr(msg)}</div>}
      {!s ? <Loading /> : (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
          <Card title={tr("Fixtures")} sub={tr("The agent's own test cases: eval/requests.json and eval/edits.json")}
            right={<button className="btn btn-sm" disabled={!s.fixtures_found || !!busy} data-action="import-fixtures"
              onClick={() => act("fx", async () => { const r = await api("/workflow/fixtures/import", { body: {} }); return tr("Fixtures: {n} tasks, dataset version v{v} ({c} new).", { n: r.tasks, v: r.version, c: r.created }); })}>
              {tr("Import / update fixtures")}</button>}>
            <KV rows={[["Agent folder", <span key="a" className="mono text-[12px]" data-testid="agent-dir" title={s.agent_dir}>{s.agent_dir_display || s.agent_dir}</span>],
              ["Fixtures found", s.fixtures_found ? tr("yes") : tr("no: set LDPS_VIDEO_AGENT_DIR")],
              ["Dataset", s.dataset ? <Link key="d" className="hover:underline" href="/datasets/">{`v${s.dataset.version} · ${s.dataset.samples} ${tr("samples")} · ${tr(s.dataset.status)}`}</Link> : tr("not imported yet")]]} />
          </Card>
          <Card title={tr("Live runs and text judge")} sub={tr("Live runs always use mock media (globally, or per project when the agent supports it); they and the text judge call a paid language model.")}>
            <KV rows={[["Video agent", s.live.ok ? `${tr("reachable")} · ${tr("media")} ${s.live.media_mode} · ${s.live.version_tag}` : tr("not reachable")],
              ["Live workflow runs", s.live.runnable ? tr("possible (agent WF-LIVE)") : tr(s.live.ok ? "not possible: the agent is in real media mode and cannot mock media per project" : "not possible: the agent is not reachable")],
              ["Media for live runs", <span key="m" data-testid="live-media-scope">{s.live.media_scope === "project"
                ? <span className="pill" style={{ color: "var(--good)", background: "var(--good-soft)" }} title={tr("Each WF-LIVE project is created with media_mode=mock; the agent's global setting stays real and is never changed. The run stops if the project does not report mock.")}>
                    {tr("project-level mock (global: {g})", { g: s.live.media_mode })}</span>
                : s.live.media_scope === "global" ? tr("global mock") : <span className="faint">–</span>}</span>],
              ["Text judge", <span key="tj" className="inline-flex flex-wrap items-center gap-2"><ModelSelector role="text_judge_model" compact onChange={() => st.reload()} />
                <span className="faint text-[12px]">{s.text_judge.available ? tr("key found") : tr("no key / offline")}</span></span>],
              ["Judge version", <span key="v" className="mono text-[12px]">{s.text_judge.version}</span>]]} />
          </Card>
        </div>
      )}

      <Card title={tr("Stage comparison")} sub={tr("Share of runs where each stage passes its hard rules. N/A stages are left out. Semantic results need the text judge.")} pad={false}
        attrs={{ "data-testid": "stage-comparison", "data-demo-target": "stage-comparison" }}>
        {!wfRuns.length ? <Empty>{tr("Import a report or run a benchmark on the fixtures to compare.")}</Empty> : (
          <div className="overflow-auto scroll-thin">
            {groups.length >= 2 && (
              <div className="flex flex-wrap gap-1.5 px-4 pt-2" data-testid="stage-dataset-tabs" role="tablist">
                {groups.map((g) => (
                  <button key={g.id} role="tab" aria-selected={g.id === group?.id} data-testid="stage-dataset-tab" data-dataset={g.id}
                    className={`btn btn-sm ${g.id === group?.id ? "btn-primary" : ""}`} onClick={() => setDsPick(g.id)}>
                    <span className="truncate max-w-[260px]">{g.dataset}</span><span className="num" style={{ opacity: .75 }}>({g.runs.length})</span>
                  </button>
                ))}
              </div>
            )}
            <div className="flex flex-wrap gap-2 px-4 py-2" data-testid="stage-run-picker">
              {byRelease(dsRuns).map((r) => (
                <label key={r.id} className="tag cursor-pointer">
                  <input type="checkbox" className="mr-1" checked={chosen.includes(r.id)}
                    onChange={(e) => setChosen(e.target.checked ? [...chosen, r.id] : chosen.filter((x) => x !== r.id))} /><span title={r.label}>{agentName(focus, r.label)}</span>
                  {r.config?.pinned && <span className="ml-1" title={tr("Milestone")} style={{ color: "var(--accent)" }}>★</span>}
                </label>
              ))}
            </div>
            <StageTable runs={byRelease(dsRuns.filter((r) => chosen.includes(r.id)))} />
          </div>
        )}
      </Card>

      <Card attrs={{ "data-testid": "reports-card" }} right={reports.length > 5 ? <button className="btn btn-sm" data-testid="reports-toggle" onClick={() => setAllReports(!allReports)}>
          {allReports ? tr("Show latest 5") : tr("Show all ({n})", { n: reports.length })}</button> : undefined} title={tr("Agent evaluation reports")} sub={tr("reports/*/eval_<label>.json written by the agent's runner (real LLM, mocked media). Importing re-checks them with this platform's own rules; it calls no model.")} pad={false}>
        {!s ? <Loading /> : !reports.length ? <Empty>{tr("No reports found in the agent folder.")}</Empty> : (
          <table className="tbl">
            <thead><tr><th>{tr("Label")}</th><th>{tr("Started")}</th><th className="text-right">{tr("Requests")}</th><th className="text-right">{tr("Edits")}</th><th className="text-right">{tr("LLM calls")}</th><th>{tr("Agent's own summary")}</th><th></th></tr></thead>
            <tbody>
              {shownReports.map((r: any) => (
                <tr key={r.file}>
                  <td className="mono">{r.label}</td><td className="faint text-[12px]">{r.started}</td>
                  <td className="text-right num">{r.requests}</td><td className="text-right num">{r.edits}</td><td className="text-right num">{r.usage?.calls ?? "–"}</td>
                  <td className="faint text-[12px]">{r.summary?.shots_passing_rules != null ? tr("{a}/{b} shots pass its rules · edits {e}/{f}", { a: r.summary.shots_passing_rules, b: r.summary.shots, e: r.summary.edits_passed, f: r.summary.edits_run }) : ""}</td>
                  <td className="text-right">{r.imported_run_id ? <Link className="btn btn-sm" href={`/benchmarks/?id=${r.imported_run_id}`}>{tr("Open run")}</Link>
                    : <button className="btn btn-sm" disabled={!!busy} data-import={r.label} onClick={() => act(r.file, async () => { const x = await api("/workflow/reports/import", { body: { file: r.file } }); return tr("Imported {l}: {n} runs.", { l: r.label, n: x.metrics?.tasks ?? 0 }); })}>{busy === r.file ? tr("Importing…") : tr("Import")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title={tr("Spot review")} sub={tr("Text only: is each shot's storyboard and prompt acceptable? Shared with the video agent's V4 spot review.")}
        right={<select className="select w-auto" value={spotRun} onChange={(e) => setSpotRun(e.target.value)} aria-label={tr("Run to review")}>
          <option value="">{tr("Choose a run")}</option>{wfRuns.map((r) => <option key={r.id} value={r.id}>{agentName(focus, r.label)} · {r.name}</option>)}</select>}>
        {spotRun ? <Spot runId={spotRun} /> : <Empty>{tr("Choose a run to review its sample of shots.")}</Empty>}
      </Card>
    </div>
  );
}

function StageTable({ runs }: { runs: any[] }) {
  const tr = useT();
  const cell = (v: number | undefined | null) => <HeatCell v={v}>{v == null ? "–" : pct(v, 0)}</HeatCell>;
  return (
    <table className="tbl" data-testid="stage-table">
      <thead><tr><th className="stage-col">{tr("Metric")}</th>{runs.map((r) => <th key={r.id} className="text-right"><Agent label={r.label} keyName={r.agent_key} /></th>)}</tr></thead>
      <tbody>
        {STAGE_ORDER.map((k) => <tr key={k}><td className="stage-col">{tr(STAGE_LABEL[k])}</td>{runs.map((r) => <React.Fragment key={r.id}>{cell(r.metrics.workflow.stage_pass_rate?.[k])}</React.Fragment>)}</tr>)}
        <tr><td>{tr("Shots passing all hard rules")}</td>{runs.map((r) => <td key={r.id} className="text-right num">{r.metrics.workflow.shots_clean}/{r.metrics.workflow.shots}</td>)}</tr>
        <tr><td>{tr("Unknown references")}</td>{runs.map((r) => <td key={r.id} className="text-right num" style={{ color: r.metrics.workflow.unknown_refs ? "var(--bad)" : "var(--good)" }}>{r.metrics.workflow.unknown_refs}</td>)}</tr>
        <tr><td>{tr("Edit conversations passed")}</td>{runs.map((r) => <td key={r.id} className="text-right num">{r.metrics.workflow.edits_passed}/{r.metrics.workflow.edits}</td>)}</tr>
        <tr><td>{tr("Success (rules + text judge)")}</td>{runs.map((r) => <React.Fragment key={r.id}>{cell(r.metrics.success_rate)}</React.Fragment>)}</tr>
        <tr><td>{tr("Waiting for the text judge")}</td>{runs.map((r) => <td key={r.id} className="text-right num faint">{r.metrics.workflow.text_judge_pending}</td>)}</tr>
        <tr><td>{tr("First failing stage")}</td>{runs.map((r) => <td key={r.id} className="text-right text-[12px] faint">{Object.entries(r.metrics.workflow.first_failing_stage || {}).map(([k, v]) => `${tr(k)} ${v}`).join(" · ") || "–"}</td>)}</tr>
      </tbody>
    </table>
  );
}

function Spot({ runId }: { runId: string }) {
  const tr = useT();
  const { data: d, error, reload } = useApi<any>(`/workflow/spot-review?run_id=${runId}`);
  const [i, setI] = useState(0);
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  if (!d.items.length) return <Empty>{tr("No shots to review in this run.")}</Empty>;
  const it = d.items[Math.min(i, d.items.length - 1)];
  const ag = (a: any) => (a.n ? `${pct(a.agreement, 0)} (${a.n})` : "–");
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 text-[12.5px] mb-3">
        <span>{tr("Sample")}: {d.source}</span>
        <span className="num">{tr("Reviewed {r}/{n} · OK {ok} · target {t} of {of}", { r: d.reviewed, n: d.size, ok: d.ok, t: d.target, of: d.target_of })}</span>
        {d.meets_target != null && <span style={{ color: d.meets_target ? "var(--good)" : "var(--bad)" }}>{tr(d.meets_target ? "meets target" : "below target")}</span>}
        <span className="faint">{tr("Agreement with you: text judge {a} · agent's judge {b}", { a: ag(d.text_judge_agreement), b: ag(d.agent_judge_agreement) })}</span>
        <a className="btn btn-sm ml-auto" href={`${API}/api/workflow/spot-review/export?run_id=${runId}`} target="_blank" rel="noreferrer">{tr("Export verdicts")}</a>
      </div>
      <div className="flex flex-wrap gap-1 mb-3">
        {d.items.map((x: any, k: number) => (
          <button key={k} className="w-7 h-7 rounded text-[11px] num" onClick={() => setI(k)} title={`${x.fixture_id} ${x.shot_id}`}
            style={{ border: k === i ? "2px solid var(--accent)" : "1px solid var(--line)", background: x.review ? (x.review.verdict === "ok" ? "var(--good-soft)" : "var(--bad-soft)") : "var(--panel)" }}>{k + 1}</button>
        ))}
      </div>
      <div className="rounded-lg p-3" style={{ border: "1px solid var(--line)" }} data-testid="spot-item">
        <div className="text-[13px] font-medium mb-2">{k1(i, d.items.length)} · {it.fixture_id} {it.shot_id}
          {it.rule_issues.length > 0 && <span className="ml-2 text-[12px]" style={{ color: "var(--bad)" }}><Icon k="bad" /> {it.rule_issues.map((x: any) => x.message).join("；")}</span>}</div>
        <ShotText sh={it.shot} />
        <ShotReviewButtons executionId={it.execution_id} shotId={it.shot_id} review={it.review} onDone={() => { reload(); if (i < d.items.length - 1) setI(i + 1); }} />
      </div>
    </div>
  );
}

const k1 = (i: number, n: number) => `${i + 1} / ${n}`;
