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

/** One judgeLine() bit in the UI language. */
function judgeText(x: string, tr: (k: string, v?: Record<string, any>) => string): string {
  const m = /^(\d+) actions, (\d+) changes$/.exec(x);
  if (m) return tr("{a} actions, {c} changes", { a: m[1], c: m[2] });
  const r = /^reference ([^:]+): (.*)$/.exec(x);
  if (r) return tr("reference {a}: {w}", { a: r[1], w: r[2] });
  return tr(x);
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

/** What the agent actually produced in one workflow run, for a reviewer deciding stage pass / fail on one screen:
 *  script, anchors, storyboard shots (duration, lines, prompts) with rule and text-judge issues, tool calls / edit.
 *  Takes the /executions/{id}/workflow payload, or the one carried by a logged hidden-review open. Read-only. */
export function WorkflowPreview({ v }: { v: any }) {
  const tr = useT();
  if (!v) return null;
  const shots: any[] = v.shots || [];
  const total = shots.reduce((a, s) => a + (Number(s.duration) || 0), 0);
  const target = v.target_s || v.settings?.target_duration;
  const stageIssues = (v.stages || []).flatMap((st: any) => [
    ...(st.issues || []).map((i: any) => ({ stage: st.stage, where: i.where, message: i.message, hard: i.hard, by: "rules" })),
    ...(st.problems || []).map((p: any) => ({ stage: Array.isArray(p) ? p[0] : st.stage, where: "", message: Array.isArray(p) ? p[1] : (p?.message || JSON.stringify(p)), hard: false, by: "text judge" })),
  ]);
  const scenes: any[] = v.script?.scenes || [];
  const Section = ({ id, title, count, open, children }: { id: string; title: string; count?: React.ReactNode; open?: boolean; children: React.ReactNode }) => (
    <details className="rounded-lg" open={open} data-testid={`wf-preview-${id}`} style={{ border: "1px solid var(--line)" }}>
      <summary className="px-3 py-2 text-[12.5px] font-medium cursor-pointer flex items-center gap-2">{tr(title)}{count !== undefined && <span className="faint num font-normal">{count}</span>}</summary>
      <div className="px-3 pb-3 text-[12.5px] min-w-0">{children}</div>
    </details>
  );
  return (
    <Card title={tr("Workflow output preview")} attrs={{ "data-testid": "wf-preview" }}
      sub={<span>{tr(v.kind === "edit" ? "Edit conversation" : "Request")} · {[v.settings?.aspect, target ? `${tr("target")} ${target}s` : "", shots.length ? `${shots.length} ${tr("shots")} · ${Math.round(total * 10) / 10}s` : "", v.settings?.style_name].filter(Boolean).join(" · ")}</span>}>
      <div className="space-y-2">
        {stageIssues.length > 0 && (
          <Section id="issues" title="AI and text-judge issues" count={stageIssues.length} open>
            <ul className="space-y-0.5">{stageIssues.map((i: any, k: number) => (
              <li key={k} style={{ color: i.hard ? "var(--bad)" : "var(--ink-2)" }}>{i.hard ? "✗" : "·"} <span className="faint">[{tr(STAGE_LABEL[i.stage] || i.stage)}{i.where ? ` · ${i.where}` : ""} · {tr(i.by)}]</span> {i.message}</li>))}</ul>
          </Section>
        )}
        {v.script && (
          <Section id="script" title="Script" count={scenes.length ? `${scenes.length} ${tr("scenes")}` : undefined}>
            {v.script.title && <div className="font-semibold">{v.script.title}</div>}
            {v.script.logline && <div className="muted mt-0.5">{v.script.logline}</div>}
            {(v.script.genre || v.script.tone) && <div className="faint mt-0.5">{[v.script.genre, v.script.tone].filter(Boolean).join(" · ")}</div>}
            <ol className="mt-2 space-y-1.5">{scenes.map((sc: any) => (
              <li key={sc.id}><div className="font-medium">{sc.heading || sc.location || sc.id}</div>
                {sc.summary && <div className="muted">{sc.summary}</div>}
                {(sc.lines || []).length > 0 && <ul className="mt-0.5 pl-3">{sc.lines.map((l: any, k: number) => (
                  <li key={k} className="break-words"><span className="faint">{l.type === "dialogue" ? `${l.speaker || "?"}：` : l.type === "narration" ? `${tr("Narration")}：` : ""}</span>{l.text}</li>))}</ul>}
              </li>))}</ol>
          </Section>
        )}
        {(v.anchors || []).length > 0 && (
          <Section id="anchors" title="Character and scene anchors" count={v.anchors.length}>
            <ul className="space-y-1">{v.anchors.map((a: any) => (
              <li key={a.id} className="break-words"><span className="tag mr-1">{tr(a.type)}</span><span className="font-medium">{a.name}</span>
                {a.voice && <span className="faint"> · {tr("voice")} {a.voice}</span>}
                {(a.visual_prompt || a.description) && <div className="muted">{a.visual_prompt || a.description}</div>}</li>))}</ul>
          </Section>
        )}
        {shots.length > 0 && (
          <Section id="shots" title="Storyboard shots" count={shots.length} open>
            <div className="space-y-1.5">{shots.map((sh: any) => {
              const tj = judgeLine(sh.text_judge, false) || [];
              const bad = (sh.issues || []).some((i: any) => i.hard);
              return (
                <details key={sh.id} className="rounded-md" open={bad || tj.length > 0} data-testid="wf-preview-shot"
                  style={{ border: "1px solid var(--line)", background: bad ? "var(--bad-soft)" : "var(--panel)" }}>
                  <summary className="px-2.5 py-1.5 cursor-pointer flex items-center gap-2 min-w-0">
                    <span className="mono shrink-0">{sh.id}</span><span className="num faint shrink-0">{sh.duration != null ? `${sh.duration}s` : "–"}</span>
                    <span className="truncate min-w-0">{sh.action}</span>
                    {(sh.issues || []).length > 0 && <span className="ml-auto shrink-0 text-[11px]" style={{ color: bad ? "var(--bad)" : "var(--warn)" }}>{tr("{n} issue(s)", { n: sh.issues.length })}</span>}
                  </summary>
                  <div className="px-2.5 pb-2"><ShotText sh={sh} />
                    {(sh.issues || []).length > 0 && <ul className="mt-1.5 text-[12px]">{sh.issues.map((i: any, k: number) => <li key={k} style={{ color: i.hard ? "var(--bad)" : "var(--ink-2)" }}>{i.hard ? "✗" : "·"} {i.message}</li>)}</ul>}
                    {tj.length > 0 && <div className="mt-1 text-[12px]" style={{ color: "var(--warn)" }}>{tr("Text judge")}: {tj.map((x) => judgeText(x, tr)).join("; ")}</div>}
                  </div>
                </details>
              );
            })}</div>
          </Section>
        )}
        {((v.tools || []).length > 0 || v.edit || v.last_message) && (
          <Section id="tools" title="Edit and tool calls" count={(v.tools || []).length || undefined}>
            <ul className="space-y-0.5">{(v.tools || []).map((t: any, k: number) => (
              <li key={k} className="break-words"><span className="mono">{t.name}</span> <span style={{ color: t.status === "done" ? "var(--good)" : "var(--bad)" }}>{tr(t.status)}</span>
                {t.args && Object.keys(t.args).length > 0 && <span className="faint mono text-[11.5px]"> {JSON.stringify(t.args).slice(0, 160)}</span>}
                {t.error && <span style={{ color: "var(--bad)" }}> {t.error}</span>}</li>))}</ul>
            {v.last_message && <div className="mt-2"><div className="faint text-[11.5px]">{tr("Agent reply")}</div>
              <div className="whitespace-pre-wrap break-words max-h-[220px] overflow-auto scroll-thin">{v.last_message}</div></div>}
          </Section>
        )}
      </div>
    </Card>
  );
}
