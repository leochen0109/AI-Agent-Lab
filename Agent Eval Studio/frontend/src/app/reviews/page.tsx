"use client";
import Link from "next/link";
import React, { useEffect, useMemo, useState } from "react";
import { Agent, Card, Empty, ErrorBox, Field, Icon, LegacyToggle, Loading, Origin, PageHead, Score, Tabs, Toast, useJudgeLabel, Verdict, Video } from "@/components/ui";
import { api, ago, fx, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { maskText, useT } from "@/lib/i18n";
import { useShowLegacy } from "@/lib/focus";
import { STAGE_LABEL, WorkflowPreview } from "@/components/Workflow";

const REASON: Record<string, string> = {
  low_confidence: "Judge confidence < 0.7", judge_conflict: "Judges disagree by ≥ 0.5", hidden_set_gate: "Entering the hidden test set",
  unknown_failure: "Failure could not be classified", insufficient_evidence: "> 30% of weight is N/A", spot_check: "10% random spot check",
  unstable_verdict: "Repeated scoring disagreed on the verdict",
};
const FAILS = ["", "Intent Understanding", "Planning", "Tool Usage", "Execution", "Quality", "Constraint Violation", "Delivery"];

export default function Reviews() {
  const tr = useT();
  const q = useQuery();
  const id = q.get("id");
  const [status, setStatus] = useState<"open" | "done">("open");
  const queue = useApi<any[]>(`/reviews?status=${status}`, 8000);
  // real-data first: real agent runs lead the queue; mock simulator items are listed only when asked for (?src=all)
  const hasReal = !!queue.data?.some((r) => r.mode === "real");
  const src = q.get("src") || (hasReal ? "real" : "all");
  // 2026-12-08 cleanup: the queue shows the release in focus; legacy V4 items (imported V4 reports, earlier builds,
  // the film run) stay in the database and come back with "Legacy V4"
  const [showLegacy, setShowLegacy] = useShowLegacy();
  const legacyCount = (queue.data || []).filter((r) => r.legacy && (src === "all" || r.mode === "real")).length;
  const items = (queue.data || []).filter((r) => (src === "all" || r.mode === "real") && (showLegacy || !r.legacy || r.execution_id === id))
    .sort((a, b) => Number(b.mode === "real") - Number(a.mode === "real") || Number(!!a.legacy) - Number(!!b.legacy));
  useEffect(() => {
    if (q.ready && !id && items.length) setQuery({ id: items[0].execution_id }, true);
  }, [id, queue.data, q.ready, src]); // eslint-disable-line

  return (
    <div className="fade-in">
      <PageHead title={tr("Human QA & Review")} sub={tr("Human review of routed executions, stage by stage. Confirm or correct the AI verdicts; the human verdict becomes the final result (VERIFIED).")} />
      <Calibration />
      <div className="grid grid-cols-1 lg:grid-cols-[300px_minmax(0,1fr)] gap-3 items-start" data-testid="reviews-layout">
        <Card pad={false} attrs={{ "data-demo-target": "review-queue" }} title={<span className="whitespace-nowrap" data-testid="reviews-tabs"><Tabs value={status} onChange={setStatus} items={[["open", status === "open" && queue.data ? tr("Queue · {n}", { n: items.length }) : tr("Queue")], ["done", "Reviewed"]]} /></span>}>
          {(hasReal || legacyCount > 0 || showLegacy) && (
            <div className="flex items-center gap-2 px-4 py-2 mt-2 border-b hair text-[12px]" data-testid="reviews-source-bar">
              <span className="faint whitespace-nowrap">{tr("Source")}</span>
              <span className="ml-auto inline-flex items-center gap-1.5">
                <LegacyToggle count={legacyCount} on={showLegacy} set={setShowLegacy} testId="reviews-legacy" />
                {hasReal && <select className="select w-auto text-[12px]" value={src} data-testid="reviews-source" aria-label={tr("Source")}
                  onChange={(e) => setQuery({ src: e.target.value === "real" ? null : e.target.value }, true)}>
                  <option value="real">{tr("Real only")}</option><option value="all">{tr("Mock + real")}</option></select>}
              </span>
            </div>
          )}
          <div className="max-h-[calc(100vh-200px)] overflow-auto scroll-thin py-1 mt-2">
            {!queue.data ? <Loading /> : !items.length ? <Empty>{tr(status === "open" ? "Queue is empty. 🎉" : "Nothing reviewed yet.")}</Empty> :
              items.map((r) => (
                <button key={r.id} onClick={() => setQuery({ id: r.execution_id })} className="w-full text-left px-4 py-2.5 border-b hair hover:bg-[var(--panel-2)]"
                  style={r.execution_id === id ? { background: "var(--accent-soft)" } : undefined}>
                  <div className="flex items-center gap-2 text-[12.5px]">
                    <Agent label={r.agent} /><Origin o={r.mode === "real" ? "real" : "mock"} />
                    <span className="ml-auto"><Verdict success={r.final?.success} verdict={r.final?.verdict} small /></span>
                  </div>
                  <div className="text-[13px] truncate mt-1">{maskText(r.title)}</div>
                  <div className="flex flex-wrap gap-1 mt-1">{r.reasons.map((x: string) => <span key={x} className="tag" style={{ color: "var(--warn)" }}>{tr(x)}</span>)}</div>
                </button>
              ))}
          </div>
        </Card>
        {id ? <ReviewPane key={id} id={id} onDone={() => queue.reload()} /> : <Card><Empty>{tr("Select an item.")}</Empty></Card>}
      </div>
      <Agreement />
    </div>
  );
}

function ReviewPane({ id, onDone }: { id: string; onDone: () => void }) {
  const tr = useT();
  const { data: plain, error, reload: reloadPlain } = useApi<any>(`/executions/${id}`);
  const [opened, setOpened] = useState<any>();          // the unmasked copy, only after a recorded hidden-review open
  const [openError, setOpenError] = useState<Error>();
  const d = opened || plain;
  const [scores, setScores] = useState<Record<string, number | null>>({});
  const [notes, setNotes] = useState("");
  const [cat, setCat] = useState<string | null>(null);
  const [who, setWho] = useState("reviewer");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string>();
  const ann = d?.annotations?.[d.annotations.length - 1];
  // spec v3 §5 Stage 5: workflow runs are reviewed stage by stage; media is demonstration evidence only
  // hidden samples: /stages stays masked (403); once unlocked, the logged /hidden-review open carries the stage verdicts
  const stagesApi = useApi<any>(plain && !plain.hidden ? `/executions/${id}/stages` : null);
  const stages = { data: opened ? opened.stages : stagesApi.data, reload: () => { if (!opened) stagesApi.reload(); } };   // an opened sample is re-read by reload() below
  const stageRows = (stages.data?.stages || []).filter((x: any) => x.status === "pass" || x.status === "fail");
  // what the agent produced (script, anchors, shots, tools): the same masking rule as the stages above
  const wfApi = useApi<any>(plain && !plain.hidden && plain.output?.workflow ? `/executions/${id}/workflow` : null);
  const wf = opened ? opened.workflow : wfApi.data;
  const stageFirst = stageRows.length > 0;
  const [stageOv, setStageOv] = useState<Record<string, { verdict: string; reason: string }>>({});

  async function openHidden() {
    setOpenError(undefined);
    try {
      try { localStorage.setItem("ldps-reviewer", who); } catch {}
      setOpened(await api(`/hidden-review/${id}?reviewer=${encodeURIComponent(who.trim())}`));
    } catch (e: any) { setOpenError(e); }
  }
  const reload = () => (opened ? openHidden() : reloadPlain());
  useEffect(() => { try { setWho(localStorage.getItem("ldps-reviewer") || "reviewer"); } catch {} }, []);

  const preview = useMemo(() => {
    if (!ann) return null;
    let num = 0, den = 0, hard = true;
    for (const r of ann.results) {
      const s = r.code in scores ? scores[r.code] : r.score;
      if (s === null || s === undefined) continue;
      num += r.weight * s; den += r.weight;
      if (r.type === "hard" && s < 1) hard = false;
    }
    const w = den ? num / den : 0;
    return { w, hard, success: d.status === "succeeded" && hard && w >= 0.7 };
  }, [ann, scores, d?.status]);

  if (error) return <ErrorBox error={error} />;
  if (!d) return <Card><Loading /></Card>;
  if (d.hidden && !opened) return (
    <Card title={tr("🔒 hidden test sample")} sub={tr("Its content is masked everywhere else. Opening it here is recorded with your name.")}>
      <div className="flex flex-wrap items-end gap-2">
        <Field label={tr("Reviewer")}><input className="input w-[220px]" value={who} onChange={(e) => setWho(e.target.value)} /></Field>
        <button className="btn btn-primary" disabled={!who.trim()} onClick={openHidden}>{tr("Open for review")}</button>
      </div>
      <ErrorBox error={openError} />
    </Card>
  );
  const video = d.artifacts.find((a: any) => a.kind === "video");
  const reasons: string[] = ann?.review_reasons || [];
  const changed = Object.keys(scores).length > 0 || Object.keys(stageOv).length > 0;

  async function submit(decision: "confirm" | "override" | "reject_sample") {
    setBusy(true);
    try {
      localStorage.setItem("ldps-reviewer", who);
      if (opened && who.trim() !== opened.opened_by) { setToast(tr("Review under the name you opened the sample with: {n}", { n: opened.opened_by })); return; }
      const overrides = decision === "override" ? Object.entries(scores).map(([code, score]) => ({ code, score, reason: notes })) : [];
      const stage_overrides = decision === "override" ? Object.entries(stageOv).map(([stage, v]) => ({ stage, verdict: v.verdict, reason: v.reason || notes })) : [];
      const res = await api(`/reviews/${id}`, { body: { reviewer: who, decision, overrides, stage_overrides, notes, failure_category: cat } });
      setStageOv({}); stages.reload();
      const n = (res?.refreshed_runs || []).length;          // spec v5.0 S5-3: finished benchmarks follow the review
      setToast(tr(decision === "confirm" ? "AI verdict confirmed." : decision === "override" ? "Override saved; the human verdict is now final." : "Sample rejected.")
        + (n ? " " + tr("{n} finished benchmark(s) updated.", { n }) : ""));
      reload(); onDone();
    } catch (e: any) { setToast(e.message); } finally { setBusy(false); }
  }

  return (
    <div className="grid grid-cols-1 2xl:grid-cols-[minmax(0,1fr)_400px] gap-3 items-start min-w-0" data-testid="review-pane">
      <div className="space-y-3 min-w-0">
        <Card title={d.task?.title} sub={<span className="flex items-center gap-2 mt-1"><Agent label={d.agent.label} /><Origin o={d.origin} /><span>{d.context} · {ago(d.created_at)}</span>
          <Link className="underline ml-1" href={`/executions/?id=${id}`}>{tr("trace")}</Link></span>}>
          {video ? (stageFirst ? <details className="rounded-lg" data-testid="demo-video" style={{ border: "1px dashed var(--line-strong)" }}>
            <summary className="px-3 py-2 text-[12.5px] faint cursor-pointer">{tr("Demonstration Artifact — Not Scored")}</summary>
            <div className="p-2"><Video artifact={video} /></div></details> : <Video artifact={video} />)
            : (stageFirst || d.media_mode === "mock" || d.output?.workflow)
              ? <div className="text-[12px] faint" data-testid="media-mocked">{tr("Media is mocked for this workflow run: the stages are scored, there is no video to review.")}</div>
              : <Video artifact={video} />}
          <div className="mt-3 text-[13px] rounded-lg p-3" style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}>
            <div className="faint text-[11.5px] mb-0.5">{tr("Requirement")}</div>{d.input?.prompt}
          </div>
        </Card>
        {wf && <WorkflowPreview key={`${id}:${opened ? "open" : "plain"}`} v={wf} />}
        {stageFirst && (
          <Card attrs={{ "data-demo-target": "stage-review" }} title={tr("Stage verdicts")} sub={tr("Pass or fail a whole workflow stage. The first failing stage becomes the failure category; the AI record is kept.")}>
            <div className="space-y-2" data-testid="stage-review">
              {stageRows.map((s: any) => {
                const ov = stageOv[s.id];
                const cur = ov?.verdict || s.status;
                return (
                  <div key={s.id} className="rounded-lg p-2.5" style={{ border: "1px solid var(--line)", background: ov ? "var(--accent-soft)" : "var(--panel)" }}>
                    <div className="flex items-center gap-2 text-[12.5px]">
                      <span className="font-medium">{tr(s.name)}</span>
                      <span className="faint text-[11px]">{tr(s.by === "human" ? "human: {r}" : "rules", { r: s.human_reason || "" })}</span>
                      {stages.data?.first_failing_stage === s.id && <span className="tag" style={{ color: "var(--bad)" }}>{tr("first failure")}</span>}
                      <span className="ml-auto flex gap-1">
                        {(["pass", "fail"] as const).map((v) => (
                          <button key={v} className="btn btn-sm" style={cur === v ? { background: v === "pass" ? "var(--good)" : "var(--bad)", color: "white", borderColor: "transparent" } : undefined}
                            onClick={() => setStageOv((o) => { const n = { ...o }; if (v === s.status) delete n[s.id]; else n[s.id] = { verdict: v, reason: o[s.id]?.reason || "" }; return n; })}>
                            {tr(v)}</button>
                        ))}
                      </span>
                    </div>
                    {s.issues?.filter((i: any) => i.hard).slice(0, 3).map((i: any, k: number) => <div key={k} className="text-[11.5px] faint mt-0.5">[{i.where}] {tr(i.message)}</div>)}
                    {ov && <input className="input mt-1.5" placeholder={tr("Why? (required to fail a stage)")} value={ov.reason}
                      onChange={(e) => setStageOv((o) => ({ ...o, [s.id]: { ...o[s.id], reason: e.target.value } }))} />}
                  </div>
                );
              })}
            </div>
          </Card>
        )}
        {reasons.length > 0 && (
          <div className="card p-3 text-[12.5px] flex flex-wrap gap-x-4 gap-y-1" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
            <b className="font-semibold">{tr("Why this is here:")}</b>{reasons.map((r) => <span key={r}><Icon k="warn" size={11} /> {tr(REASON[r] || r)}</span>)}
          </div>
        )}
      </div>

      <Card title={tr("Score sheet")} sub={ann ? tr("AI: {j} · {v}", { j: ann.judge, v: ann.scoring_version }) : ""} className="xl:sticky xl:top-4">
        {!ann ? <Empty>{tr("Not evaluated.")}</Empty> : (
          <>
            <div className="space-y-2.5">
              {ann.results.map((r: any) => {
                const cur = r.code in scores ? scores[r.code] : r.score;
                const opts: (number | null)[] = r.type === "hard" ? [1, 0, null] : [1, 0.75, 0.5, 0.25, 0, null];
                return (
                  <div key={r.code} className="rounded-lg p-2.5" style={{ border: "1px solid var(--line)", background: r.code in scores ? "var(--accent-soft)" : "var(--panel)" }}>
                    <div className="flex items-center gap-2 text-[12.5px]">
                      <span className="font-medium">{tr(r.dimension)}</span>
                      <span className="faint text-[10.5px]">{tr(r.type.toUpperCase())} · w{fx(r.weight, 0)}</span>
                      <span className="ml-auto faint text-[11.5px]">{tr("AI {s} · c{c}", { s: r.na ? "N/A" : fx(r.score), c: fx(r.confidence, 2) })}</span>
                    </div>
                    <div className="text-[11.5px] faint mt-0.5">{tr(r.evidence)}</div>
                    <div className="flex gap-1 mt-1.5">
                      {opts.map((o) => (
                        <button key={String(o)} onClick={() => setScores((s) => {
                          const n = { ...s };
                          if (o === r.score || (o === null && r.na)) delete n[r.code]; else n[r.code] = o;
                          return n;
                        })} className="btn btn-sm num" style={cur === o ? { background: "var(--accent)", color: "var(--accent-ink)", borderColor: "var(--accent)" } : undefined}>
                          {o === null ? "N/A" : r.type === "hard" ? tr(o === 1 ? "pass" : "fail") : o}
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="mt-3 flex items-center gap-2 text-[12.5px]">
              <span className="faint">{tr("Result if submitted:")}</span>
              {preview && <><Verdict success={preview.success} /><Score v={preview.w} /></>}
            </div>
            <div className="grid grid-cols-2 gap-2 mt-3">
              <Field label={tr("Reviewer")}><input className="input" value={who} onChange={(e) => setWho(e.target.value)} /></Field>
              <Field label={tr("Failure category")}>
                <select className="select" value={cat ?? ""} onChange={(e) => setCat(e.target.value || null)}>
                  <option value="">{tr("(auto)")}</option>{FAILS.filter(Boolean).map((f) => <option key={f} value={f}>{tr(f)}</option>)}
                </select>
              </Field>
            </div>
            <div className="mt-2"><Field label={tr("Notes")}><textarea className="textarea" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder={tr("What did you see?")} /></Field></div>
            <div className="flex flex-wrap gap-2 mt-3">
              <button className="btn btn-primary" disabled={busy || changed} onClick={() => submit("confirm")} title={changed ? tr("You changed scores: use Save override") : ""}>{tr("✓ Confirm AI verdict")}</button>
              <button className="btn" disabled={busy || !changed} onClick={() => submit("override")}>{tr("Save override")}</button>
              <button className="btn" disabled={busy} onClick={() => submit("reject_sample")} style={{ color: "var(--bad)" }}>{tr("Reject sample")}</button>
            </div>
            {d.reviews.length > 0 && (
              <div className="mt-4 pt-3 border-t hair space-y-1.5">
                {d.reviews.map((r: any) => (
                  <div key={r.id} className="text-[12px] flex items-center gap-2"><Origin o="human_verified" /><span className="font-medium">{r.reviewer}</span><span className="faint">{tr(r.decision)}</span><Verdict success={r.final_success} small /><span className="num">{fx(r.final_score)}</span><span className="faint ml-auto">{ago(r.created_at)}</span></div>
                ))}
              </div>
            )}
          </>
        )}
      </Card>
      <Toast msg={toast} onDone={() => setToast(undefined)} />
    </div>
  );
}

/** spec v5.2 E52-1: the AI-vs-human calibration on real runs, above the queue, so it is the first thing a reviewer sees. */
function Calibration() {
  const tr = useT();
  const { data } = useApi<any>("/judge-agreement", 15000);
  if (!data?.summary) return null;
  const s = data.summary;
  const status = !s.conclusive
    ? { text: tr("not conclusive: {n} of {m} reviews", { n: s.real_n, m: data.min_samples }), color: "var(--ink-2)", bg: "var(--panel-2)" }
    : s.meets_target ? { text: tr("meets the target"), color: "var(--good)", bg: "var(--good-soft)" }
      : { text: tr("below the target"), color: "var(--bad)", bg: "var(--bad-soft)" };
  const stat = (label: string, value: React.ReactNode, testid: string, tone?: string, hint?: string) => (
    <div className="px-4 py-2.5 min-w-[120px]" data-testid={testid} title={hint ? tr(hint) : undefined}>
      <div className="text-[11.5px] faint">{label}</div>
      <div className="num text-[20px] font-semibold" style={tone ? { color: tone } : undefined}>{value}</div>
    </div>
  );
  return (
    <div className="card impact-hero mb-3 flex flex-wrap items-stretch" data-testid="calibration-card" data-demo-target="calibration">
      <div className="pl-6 pr-4 py-2.5 min-w-[220px]">
        <div className="text-[11px] uppercase tracking-[.06em] font-semibold" style={{ color: "var(--accent)" }}>{tr("Judge calibration")}</div>
        <div className="text-[12px] muted mt-0.5">{tr("AI verdict vs the human reference, real runs only")}</div>
        <span className="pill mt-1.5 inline-flex" data-testid="calibration-status" style={{ color: status.color, background: status.bg }}>{status.text}</span>
      </div>
      {stat(tr("Human-verified reviews"), s.real_n, "calibration-n")}
      {stat(tr("Agreement"), s.real_agreement == null ? "–" : pct(s.real_agreement, 0), "calibration-agreement",
        s.real_agreement == null ? undefined : s.real_agreement >= data.target ? "var(--good)" : "var(--bad)")}
      {stat(tr("False positives"), s.real_fp, "calibration-fp", s.real_fp ? "var(--bad)" : undefined, "AI passed it, the human failed it (too lenient)")}
      {stat(tr("False negatives"), s.real_fn, "calibration-fn", s.real_fn ? "var(--warn)" : undefined, "AI failed it, the human passed it (too strict)")}
      {stat(tr("Target"), <span className="text-[14px]">≥ {pct(data.target, 0)} · n ≥ {data.min_samples}</span>, "calibration-target")}
      {data.stage_disagreements?.length > 0 && (
        <div className="px-4 py-2.5 flex-1 min-w-[200px]" data-testid="calibration-stages">
          <div className="text-[11.5px] faint">{tr("Stages people overrode most")}</div>
          <div className="flex flex-wrap gap-1 mt-1">{data.stage_disagreements.map((x: any) => (
            <span key={x.stage} className="tag">{tr(STAGE_LABEL[x.stage] || x.stage)} <span className="num faint">{x.count}</span></span>))}</div>
        </div>
      )}
    </div>
  );
}

function Agreement() {
  const tr = useT();
  const judge = useJudgeLabel();
  const { data } = useApi<any>("/judge-agreement", 15000);
  if (!data) return null;
  return (
    <Card className="mt-3" pad={false} title={tr("AI vs human agreement")}
      sub={tr("Per judge version; the human review is the reference. Target {t} on real runs, conclusive from {n} samples.", { t: pct(data.target, 0), n: data.min_samples })}>
      {!data.rows.length ? <Empty>{tr("No human reviews yet.")}</Empty> : (
        <table className="tbl mt-2">
          <thead><tr><th>{tr("Judge")}</th><th>{tr("Text judge")}</th><th>{tr("Data")}</th><th className="text-right">{tr("Reviews")}</th><th className="text-right">{tr("Verdict agreement")}</th><th>{tr("Mean score difference")}</th><th>{tr("Conclusion")}</th></tr></thead>
          <tbody>
            {data.rows.map((r: any) => (
              <tr key={r.judge_version + r.origin}>
                <td className="mono text-[11.5px]">{r.kind === "workflow" ? r.rules_version : judge(r.judge_version)}</td>
                <td className="mono text-[11.5px]" data-testid="text-judge-version">{r.text_judge_version || <span className="faint">{tr(r.kind === "domain" ? "rules only" : "–")}</span>}</td>
                <td><Origin o={r.origin} /></td>
                <td className="text-right num">{r.n}{r.no_verdict > 0 && <div className="faint text-[11.5px]">{tr("+{n} without an AI verdict, not counted", { n: r.no_verdict })}</div>}</td>
                <td className="text-right num">{r.agreement == null ? "–" : pct(r.agreement, 0)}</td>
                <td className="text-[12px] muted">{Object.entries<number>(r.score_diff).map(([k, v]) => `${tr(k)} ${fx(v)}`).join(" · ") || "–"}</td>
                <td className="text-[12.5px]">{!r.conclusive ? <span className="faint">{tr(r.origin === "real" ? "too few samples to conclude" : "mock runs never decide")}</span>
                  : <span style={{ color: r.meets_target ? "var(--good)" : "var(--bad)" }}>{tr(r.meets_target ? "meets the target" : "below the target")}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
