"use client";
/* Workflow evaluation views (spec v2.1): stage verdicts, shots with their issues, and the per-shot text review. */
import React, { useEffect, useState } from "react";
import { api, pct, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Card, Empty, ErrorBox, Icon, Loading } from "./ui";

export const STAGE_ORDER = ["intake", "script", "anchors", "storyboard", "prompts", "tools", "assembly", "edit"];
export const STAGE_LABEL: Record<string, string> = {
  intake: "Intake", script: "Script", anchors: "Anchors", storyboard: "Storyboard", prompts: "Prompts", tools: "Tool Calls",
  assembly: "Assembly", edit: "Edit Consistency", state: "Shot state (V4)", semantic: "Semantic (text)",
};

export function useReviewer(): [string, (v: string) => void] {
  const [who, setWho] = useState("");
  useEffect(() => { try { setWho(localStorage.getItem("ldps-reviewer") || ""); } catch {} }, []);
  return [who, (v: string) => { setWho(v); try { localStorage.setItem("ldps-reviewer", v); } catch {} }];
}

function StageChip({ st }: { st: any }) {
  const tr = useT();
  const tone = st.na ? "var(--ink-3)" : st.passed ? "var(--good)" : st.type === "soft" ? "var(--warn)" : "var(--bad)";
  const word = st.na ? (st.stage === "semantic" ? "not run" : "n/a") : st.type === "soft" ? pct(st.score, 0) : st.passed ? "pass" : "fail";
  return (
    <div className="rounded-lg p-2.5" style={{ border: "1px solid var(--line)", background: "var(--panel-2)" }} data-stage={st.stage}>
      <div className="flex items-center gap-1.5 text-[12.5px] font-medium">
        <span className="w-2 h-2 rounded-full" style={{ background: tone }} />
        <span className="flex-1">{tr(STAGE_LABEL[st.stage] || st.stage)}</span>
        <span className="text-[11.5px]" style={{ color: tone }}>{tr(word)}</span>
      </div>
      <div className="text-[11.5px] faint mt-1 line-clamp-3" title={st.evidence}>{tr(st.evidence || "")}</div>
    </div>
  );
}

export function ShotText({ sh }: { sh: any }) {
  const tr = useT();
  const rows: [string, any][] = [
    ["Shot", [sh.shot_size, sh.angle, sh.movement, sh.duration != null ? `${sh.duration}s` : ""].filter(Boolean).join(" · ")],
    ["Refs", [sh.scene, ...(sh.characters || []), ...(sh.props || [])].filter(Boolean).join("、")],
    ["Action", sh.action], ["Beats", (sh.beats || []).join(" → ")],
    ["Start state", sh.start_state], ["End state", sh.end_state],
    ["Dialogue", sh.dialogue ? `${sh.speaker || "?"}：${sh.dialogue}` : ""], ["Narration", sh.narration],
    ["Image prompt", sh.image_prompt], ["End image prompt", sh.end_image_prompt], ["Video prompt", sh.video_prompt],
  ];
  return (
    <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1 text-[12.5px]">
      {rows.filter(([, v]) => v).map(([k, v]) => (
        <React.Fragment key={k}><dt className="faint">{tr(k)}</dt><dd className="whitespace-pre-wrap break-words">{v}</dd></React.Fragment>
      ))}
    </dl>
  );
}

export function ShotReviewButtons({ executionId, shotId, review, onDone }: { executionId: string; shotId: string; review?: any; onDone: () => void }) {
  const tr = useT();
  const [who, setWho] = useReviewer();
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string>();
  async function send(verdict: "ok" | "not_ok") {
    setErr(undefined);
    try {
      await api(`/executions/${executionId}/shots/${shotId}/review`, { body: { reviewer: who, verdict, reason } });
      setReason("");
      onDone();
    } catch (e: any) { setErr(e.message); }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 mt-2">
      {review && <span className="tag" style={{ color: review.verdict === "ok" ? "var(--good)" : "var(--bad)" }}>
        {tr(review.verdict === "ok" ? "OK" : "Not OK")} · {review.reviewer}{review.reason ? `: ${review.reason}` : ""}</span>}
      <input className="input" style={{ width: 120 }} placeholder={tr("Your name")} value={who} onChange={(e) => setWho(e.target.value)} aria-label={tr("Your name")} />
      <input className="input flex-1 min-w-[160px]" placeholder={tr("Reason (required for Not OK)")} value={reason} onChange={(e) => setReason(e.target.value)} />
      <button className="btn btn-sm" onClick={() => send("ok")} data-review="ok">{tr("OK")}</button>
      <button className="btn btn-sm" onClick={() => send("not_ok")} data-review="not_ok">{tr("Not OK")}</button>
      {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{tr(err)}</span>}
    </div>
  );
}

function judgeLine(j: any, agent: boolean) {
  if (!j) return null;
  const bits: string[] = [];
  const acts = (j.actions || []).length, ch = (j.state_changes || []).length;
  if (acts > 2 || ch > 1) bits.push(`${acts} actions, ${ch} changes`);
  if ((agent ? j.first_frame_is_start : j.first_frame_ok) === false) bits.push("first frame is not the start state");
  if (j.video_prompt_ok === false) bits.push("video prompt is not only the change");
  if ((agent ? j.prompt_matches_shot : j.matches_shot) === false) bits.push("prompt does not match the shot");
  for (const c of (agent ? j.ref_contradictions : j.reference_conflicts) || []) bits.push(`reference ${c.anchor}: ${c.why}`);
  return bits;
}

export function WorkflowPanel({ executionId }: { executionId: string }) {
  const tr = useT();
  const { data: v, error, reload } = useApi<any>(`/executions/${executionId}/workflow`);
  const [msg, setMsg] = useState<string>();
  const [open, setOpen] = useState<string | null>(null);
  if (error) return <ErrorBox error={error} />;
  if (!v) return <Loading />;
  async function runJudge() {
    if (!confirm(tr("This calls the paid text judge once for this run. Continue?"))) return;
    try {
      const r = await api(`/executions/${executionId}/text-judge`, { body: { confirm_paid: true } });
      const n = r.refreshed_runs?.length || 0, k = r.skipped_runs?.length || 0;
      setMsg(tr("Text judge finished.") + (n ? " " + tr("{n} benchmark run(s) updated.", { n }) : "")
        + (k ? " " + tr("{n} run(s) pinned to another judge version were left unchanged.", { n: k }) : ""));
      reload();
    }
    catch (e: any) { setMsg(e.message); }
  }
  const sem = v.stages.find((s: any) => s.stage === "semantic");
  return (
    <Card title={tr("Workflow stages")} sub={<span>{tr(v.kind === "edit" ? "Edit conversation" : "Request")} · {v.source} · <span className="mono">{v.judge_version}</span></span>}
      right={sem && <button className="btn btn-sm" onClick={runJudge} title={tr("Paid call")}>{tr(sem.na ? "Run text judge (paid)" : "Run text judge again (paid)")}</button>}>
      {msg && <div className="text-[12.5px] mb-2 muted">{msg}</div>}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-5 gap-2 mb-3" data-testid="wf-stages">
        {v.stages.map((st: any) => <StageChip key={st.stage} st={st} />)}
      </div>
      {v.agent_judge_note && <div className="text-[11.5px] faint mb-2">{tr("Agent judge column: the agent's own LLM judge from its report, shown for reference and never used for a verdict.")}</div>}
      {v.kind === "edit" ? (
        <div className="text-[12.5px] space-y-1">
          <div><span className="faint">{tr("Tools")}: </span>{v.tools.map((t: any) => `${t.name}:${t.status}`).join(", ") || tr("(none)")}</div>
          {v.stages.flatMap((s: any) => s.issues).map((i: any, k: number) => <div key={k} style={{ color: i.hard ? "var(--bad)" : "var(--ink-2)" }}>[{i.where}] {i.message}</div>)}
          {v.last_message && <div className="faint">{tr("Reply")}: {v.last_message}</div>}
        </div>
      ) : !v.shots.length ? <Empty>{tr("No storyboard in this run.")}</Empty> : (
        <table className="tbl text-[12.5px]">
          <thead><tr><th>{tr("Shot")}</th><th>{tr("Action")}</th><th>{tr("Rule issues")}</th><th>{tr("Text judge")}</th><th>{tr("Agent judge")}</th><th>{tr("Review")}</th></tr></thead>
          <tbody>
            {v.shots.map((sh: any) => {
              const hard = sh.issues.filter((i: any) => i.hard);
              const tj = judgeLine(sh.text_judge, false), aj = judgeLine(sh.agent_judge, true);
              return (
                <React.Fragment key={sh.id}>
                  <tr className="click" onClick={() => setOpen(open === sh.id ? null : sh.id)}>
                    <td className="mono">{sh.id}</td>
                    <td className="max-w-[340px] truncate" title={sh.action}>{sh.action}</td>
                    <td style={{ color: hard.length ? "var(--bad)" : "var(--good)" }}>{hard.length ? hard.map((i: any) => i.message).join("；") : tr("none")}</td>
                    <td>{tj === null ? <span className="faint">{tr("not run")}</span> : tj.length ? <span style={{ color: "var(--warn)" }}>{tj.join("; ")}</span> : <Icon k="ok" />}</td>
                    <td>{aj === null ? <span className="faint">–</span> : aj.length ? <span className="faint">{aj.join("; ")}</span> : <span className="faint">ok</span>}</td>
                    <td>{sh.review ? tr(sh.review.verdict === "ok" ? "OK" : "Not OK") : <span className="faint">–</span>}</td>
                  </tr>
                  {open === sh.id && <tr><td colSpan={6}><ShotText sh={sh} />
                    {sh.issues.length > 0 && <ul className="mt-2 text-[12px]">{sh.issues.map((i: any, k: number) => <li key={k} style={{ color: i.hard ? "var(--bad)" : "var(--ink-2)" }}>{i.hard ? "✗" : "·"} {i.message}</li>)}</ul>}
                    <ShotReviewButtons executionId={executionId} shotId={sh.id} review={sh.review} onDone={reload} /></td></tr>}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}
