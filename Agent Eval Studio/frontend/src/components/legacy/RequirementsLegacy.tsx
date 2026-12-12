// moved from app/requirements/page.tsx on 2026-12-12 (V6 six-page navigation); shown as a tab of the new page
"use client";
import Link from "next/link";
import React, { useState } from "react";
import { Card, Empty, ErrorBox, Field, Icon, Loading, Origin, PageHead, SectionTabs, Status, TASK_TABS, Toast } from "@/components/ui";
import { api, ago, pct, useApi } from "@/lib/api";
import { TagChips } from "@/components/TaxonomyCases";
import { useT } from "@/lib/i18n";

const TEXT_FIELDS: [string, string][] = [["subject", "Subject"], ["setting", "Setting"], ["time_of_day", "Time"], ["action", "Action"], ["style", "Style"], ["operation", "Operation"]];
const FLAGS: [string, string][] = [["subtitles", "Subtitles"], ["narration", "Narration"], ["music", "Music"]];
const ASPECTS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"];

export default function Requirements() {
  const tr = useT();
  const list = useApi<any[]>("/requirements");
  const [text, setText] = useState("");
  const [source, setSource] = useState("real");
  const [variants, setVariants] = useState(true);
  const [edges, setEdges] = useState(false);
  const [preview, setPreview] = useState<any>();
  const [created, setCreated] = useState<any>();        // {title, tasks, similar, note}
  const [editing, setEditing] = useState<any>();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [toast, setToast] = useState<string>();
  const [kind, setKind] = useState<"single" | "multi">("single");

  async function guard(fn: () => Promise<void>) {
    setBusy(true); setErr(undefined);
    try { await fn(); } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  const parse = () => guard(async () => setPreview(await api("/requirements/parse", { body: { text } })));
  const create = (draft: boolean) => guard(async () => {
    const r = await api("/requirements", { body: { text, source, variants, edge_cases: edges, draft } });
    setCreated({ tasks: r.tasks, similar: r.similar });
    setToast(draft ? tr("Saved as a draft. Check what was read from it, then confirm.") : tr("Requirement saved; {n} task(s) generated.", { n: r.tasks.length }));
    setText(""); setPreview(undefined);
    if (draft) setEditing(r.requirement);
    list.reload();
  });
  const confirmIt = (r: any) => guard(async () => {
    const x = await api(`/requirements/${r.id}/confirm`, { body: { variants, edge_cases: edges } });
    setCreated({ tasks: x.tasks, similar: x.similar });
    setEditing(undefined); setToast(tr("Confirmed. Publish it to make its tasks usable.")); list.reload();
  });
  const publish = (r: any) => guard(async () => {
    await api(`/requirements/${r.id}/publish`, { body: {} });
    setCreated(undefined); setToast(tr("Published.")); list.reload();
  });
  const generate = (r: any, method: "template" | "llm") => guard(async () => {
    const x = await api(`/requirements/${r.id}/generate-tasks`, { body: method === "llm" ? { method } : {} });
    const tasks = Array.isArray(x) ? x : x.tasks;
    setCreated({ tasks, similar: [], note: Array.isArray(x) ? "" : x.note, model: !Array.isArray(x) && x.method_used === "llm" });
    setToast(tr("{n} task(s) generated.", { n: tasks.length })); list.reload();
  });

  return (
    <div className="fade-in">
      <SectionTabs items={TASK_TABS} />
      <PageHead title={tr("Requirements")} sub={tr("Real and expert requirements are the source of every task. Each one is parsed, then expanded into tasks, template variants and edge cases.")} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_420px] gap-3 items-start">
        <Card title={tr("Add a requirement")} right={
          <div className="flex gap-1" data-testid="requirement-kind">
            {(["single", "multi"] as const).map((k) => <button key={k} className={`btn btn-sm ${kind === k ? "btn-primary" : ""}`} onClick={() => setKind(k)}>
              {tr(k === "single" ? "Single request" : "Multi-turn edit")}</button>)}
          </div>}>
          {kind === "multi" ? <ConversationForm onDone={(r, tasks, draft) => {
            setCreated({ tasks, similar: [] }); if (draft) setEditing(r);
            setToast(draft ? tr("Saved as a draft. Check the turns and expectations, then confirm.") : tr("Edit conversation saved; its task is ready."));
            list.reload();
          }} /> : <>
          <textarea className="textarea" rows={3} value={text} onChange={(e) => { setText(e.target.value); setPreview(undefined); }} placeholder={tr("e.g. 做一个 12 秒 9:16 的咖啡广告，写实风格，带字幕")} />
          <div className="flex flex-wrap items-end gap-3 mt-3">
            <Field label={tr("Source")}>
              <select className="select w-[180px]" value={source} onChange={(e) => setSource(e.target.value)}>
                <option value="real">{tr("real (from a user)")}</option><option value="expert">{tr("expert (written by us)")}</option><option value="synthetic">{tr("synthetic")}</option>
              </select>
            </Field>
            <label className="flex items-center gap-2 text-[13px] h-8"><input type="checkbox" checked={variants} onChange={(e) => setVariants(e.target.checked)} />{" "}{tr("template variants")}</label>
            <label className="flex items-center gap-2 text-[13px] h-8"><input type="checkbox" checked={edges} onChange={(e) => setEdges(e.target.checked)} />{" "}{tr("edge cases")}</label>
            <div className="ml-auto flex flex-wrap gap-2">
              <button className="btn" disabled={busy || !text.trim()} onClick={parse}>{tr("Parse preview")}</button>
              <button className="btn" disabled={busy || !text.trim()} onClick={() => create(true)}>{tr("Save as draft")}</button>
              <button className="btn btn-primary" disabled={busy || !text.trim()} onClick={() => create(false)}>{busy && <Icon k="run" className="spin" />} {tr("Save & generate tasks")}</button>
            </div>
          </div>
          <ErrorBox error={err} />
          {preview && (
            <div className="mt-4 pt-3 border-t hair fade-in">
              <div className="text-[12px] faint mb-2">{tr("Parsed by")}{" "}<span className="mono">{preview.parser}</span> · {tr("Scenario")} {tr(preview.scenario)}</div>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries<any>(preview.parsed).filter(([, v]) => v !== false && v !== null && v !== "" && !(Array.isArray(v) && !v.length)).map(([k, v]) => (
                  <span key={k} className="tag"><span className="faint mr-1">{tr(k)}</span>{Array.isArray(v) ? v.join(", ") : String(v)}</span>
                ))}
              </div>
              {preview.missing_info.length > 0 && <div className="text-[12.5px] mt-2" style={{ color: "var(--warn)" }}>{tr("Missing: {m}", { m: preview.missing_info.join(", ") })}</div>}
              {preview.ambiguities.map((a: string) => <div key={a} className="text-[12.5px]" style={{ color: "var(--warn)" }}>{tr("Ambiguity: {a}", { a })}</div>)}
              <Similar rows={preview.similar} />
            </div>
          )}
          {created && (
            <div className="mt-4 pt-3 border-t hair" data-testid="generated-tasks">
              <div className="text-[12px] faint mb-1">{tr("Generated tasks")}</div>
              {created.note && <div className="text-[12.5px] mb-1" style={{ color: "var(--warn)" }}>{tr(created.note)}</div>}
              {created.model && <div className="text-[12.5px] mb-1 muted">{tr("Written by the model: each one is a draft until you accept it.")}</div>}
              <Similar rows={created.similar} />
              {created.tasks.map((t: any) => <GeneratedTask key={t.id} task={t} />)}
              {!created.tasks.length && <div className="text-[12.5px] faint">{tr("No new tasks (duplicate fingerprint).")}</div>}
            </div>
          )}
          </>}
          {kind === "multi" && created && <div className="mt-4 pt-3 border-t hair" data-testid="generated-tasks">
            {created.tasks.map((x: any) => <GeneratedTask key={x.id} task={x} />)}</div>}
        </Card>
        <Card title={tr("How tasks are generated")} sub="taskgen-template-v1 · taskgen-llm-v1">
          <ul className="text-[12.5px] space-y-1.5 muted list-disc pl-4">
            <li>{tr("The main task copies the requirement (source as entered).")}</li>
            <li>{tr("Template variants change one slot (aspect 9:16, shorter 5 s, anime style) and are labelled SYNTHETIC.")}</li>
            <li>{tr("Edge cases (0.5 s, conflicting aspect ratios) are labelled EDGE.")}</li>
            <li>{tr("A model can write further candidates; they stay drafts until you accept them. Without a key the templates are used.")}</li>
            <li>{tr("Exact duplicates are removed by text fingerprint; similar tasks are only pointed out, and you decide.")}</li>
            <li>{tr("Tasks from the same requirement share a split group, so they never leak across dev / val / hidden.")}</li>
          </ul>
        </Card>
      </div>
      {editing && editing.parsed?.task_kind === "multi_turn_edit" && <Card className="mt-3" title={tr("Edit draft conversation")}
        sub={tr("Turns and expectations can change until the draft is confirmed.")} right={<button className="btn btn-sm" onClick={() => setEditing(undefined)}>{tr("Close")}</button>}>
        <ConversationForm key={editing.id} requirement={editing} onDone={(r) => { setEditing(r); setToast(tr("Draft saved.")); list.reload(); }} onConfirm={confirmIt} />
      </Card>}
      {editing && editing.parsed?.task_kind !== "multi_turn_edit" && <Editor key={editing.id} requirement={editing} onClose={() => setEditing(undefined)} onSaved={(r) => { setEditing(r); setToast(tr("Draft saved.")); list.reload(); }} onConfirm={confirmIt} />}
      <Card title={tr("All requirements")} sub={tr("{n} total", { n: list.data?.length ?? 0 })} className="mt-3" pad={false}>
        {!list.data ? <Loading /> : !list.data.length ? <Empty>{tr("None yet.")}</Empty> : (
          <div className="overflow-auto scroll-thin">
            <table className="tbl mt-2">
              <thead><tr><th>{tr("Requirement")}</th><th>{tr("Status")}</th><th>{tr("Source")}</th><th className="hidden 2xl:table-cell">{tr("Intent")}</th><th>{tr("Sub-class")}</th><th>{tr("Scenario")}</th><th className="text-right">{tr("Tasks")}</th><th>{tr("Added")}</th><th></th></tr></thead>
              <tbody>
                {list.data.map((r) => (
                  <tr key={r.id}>
                    <td className="max-w-[300px]"><div className="truncate" title={r.text}>{r.hidden ? tr("🔒 hidden") : r.text}</div>{r.missing_info?.length > 0 && <div className="text-[11.5px]" style={{ color: "var(--warn)" }}>{tr("missing: {m}", { m: r.missing_info.join(", ") })}</div>}</td>
                    <td><Status s={r.status} /></td>
                    <td><Origin o={r.origin} /></td>
                    <td className="hidden 2xl:table-cell text-[12.5px] muted max-w-[220px] truncate">{r.hidden ? "" : r.intent}</td>
                    <td className="max-w-[230px]" data-testid="req-tag">{r.tag ? <Link href={`/taxonomy/?node=${encodeURIComponent(r.tag.primary.id)}&case=${r.id}`}><TagChips tag={r.tag} /></Link> : <span className="faint text-[12px]">–</span>}</td>
                    <td className="text-[12.5px]">{tr(r.scenario)}{r.parsed?.task_kind === "multi_turn_edit" && <span className="tag ml-1" data-testid="multi-turn-tag">{tr("{n} turns", { n: r.parsed.conversation?.turns?.length ?? 0 })}</span>}</td>
                    <td className="text-right num"><Link className="underline" href={`/tasks/?tab=tasks&requirement_id=${r.id}`}>{r.task_count}</Link></td>
                    <td className="faint text-[12px] whitespace-nowrap">{ago(r.created_at)}</td>
                    <td className="text-right"><div className="flex flex-wrap justify-end gap-1.5 min-w-[150px]">
                      {!r.hidden && r.status === "draft" && <><button className="btn btn-sm" onClick={() => setEditing(r)}>{tr("Edit")}</button>
                        <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => confirmIt(r)}>{tr("Confirm")}</button></>}
                      {!r.hidden && r.status === "confirmed" && <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => publish(r)}>{tr("Publish")}</button>}
                      {!r.hidden && r.status !== "draft" && <><button className="btn btn-sm" disabled={busy} onClick={() => generate(r, "template")}>{tr("Generate tasks")}</button>
                        <button className="btn btn-sm" disabled={busy} onClick={() => generate(r, "llm")}>{tr("Generate with model")}</button></>}
                    </div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Toast msg={toast} onDone={() => setToast(undefined)} />
    </div>
  );
}

function Similar({ rows }: { rows?: any[] }) {
  const tr = useT();
  if (!rows?.length) return null;
  return (
    <div className="text-[12.5px] my-2" style={{ color: "var(--warn)" }} data-testid="similar-tasks">
      <Icon k="warn" size={12} /> {tr("Similar tasks already exist. Keep the new ones only if they test something different:")}
      {rows.map((x) => <div key={x.task_id} className="pl-4"><Link className="underline" href={`/tasks/?tab=tasks&id=${x.task_id}`}>{x.title}</Link> <span className="num faint">{pct(x.similarity, 0)}</span></div>)}
    </div>
  );
}

/** A generated task with the person's decision on it: drafts can be accepted, anything can be left out. */
function GeneratedTask({ task }: { task: any }) {
  const tr = useT();
  const [status, setStatus] = useState<string>(task.status);
  const [err, setErr] = useState<Error>();
  async function set(next: string) {
    setErr(undefined);
    try { await api(`/tasks/${task.id}`, { method: "PATCH", body: { status: next } }); setStatus(next); } catch (e: any) { setErr(e); }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 py-1 text-[13px]">
      <Origin o={task.origin} />
      <Link href={`/tasks/?tab=tasks&id=${task.id}`} className="hover:underline flex-1 min-w-[200px] truncate">{task.title}</Link>
      <Status s={status} />
      {status === "draft" && <button className="btn btn-sm btn-primary" onClick={() => set("published")}>{tr("Accept task")}</button>}
      {status !== "rejected" && <button className="btn btn-sm" onClick={() => set("rejected")}>{tr("Reject task")}</button>}
      <ErrorBox error={err} />
    </div>
  );
}

function Editor({ requirement, onClose, onSaved, onConfirm }: { requirement: any; onClose: () => void; onSaved: (r: any) => void; onConfirm: (r: any) => void }) {
  const tr = useT();
  const [text, setText] = useState<string>(requirement.text);
  const [changes, setChanges] = useState<Record<string, any>>({});
  const [current, setCurrent] = useState<any>(requirement);
  const [err, setErr] = useState<Error>();
  const p = current.parsed || {};
  const val = (k: string) => (k in changes ? changes[k] : p[k]) ?? "";
  const set = (k: string, v: any) => setChanges({ ...changes, [k]: v });
  const dirty = text !== current.text || Object.keys(changes).length > 0;
  async function save() {
    setErr(undefined);
    try {
      const r = await api(`/requirements/${current.id}`, { method: "PATCH", body: { ...(text !== current.text ? { text } : {}), parsed: changes } });
      setCurrent(r); setText(r.text); setChanges({}); onSaved(r);
    } catch (e: any) { setErr(e); }
  }
  return (
    <Card className="mt-3" title={tr("Edit draft requirement")} sub={tr("Correct what the parser read before confirming.")} right={<button className="btn btn-sm" onClick={onClose}>{tr("Close")}</button>}>
      <div data-testid="requirement-editor">
        <Field label={tr("Requirement")}><textarea className="textarea" rows={2} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-2 mt-2">
          {TEXT_FIELDS.map(([k, l]) => <Field key={k} label={tr(l)}><input className="input" aria-label={tr(l)} value={val(k)} onChange={(e) => set(k, e.target.value)} /></Field>)}
          <Field label={tr("Duration (s)")}><input type="number" min={0} step={0.5} className="input num" aria-label={tr("Duration (s)")} value={val("duration_s")} onChange={(e) => set("duration_s", e.target.value === "" ? null : Number(e.target.value))} /></Field>
          <Field label={tr("Aspect ratio")}>
            <select className="select" aria-label={tr("Aspect ratio")} value={val("aspect_ratio")} onChange={(e) => set("aspect_ratio", e.target.value || null)}>
              <option value="">{tr("(none)")}</option>{ASPECTS.map((a) => <option key={a}>{a}</option>)}
            </select>
          </Field>
          <Field label={tr("Resolution")}><input type="number" min={0} className="input num" aria-label={tr("Resolution")} value={val("resolution")} onChange={(e) => set("resolution", e.target.value === "" ? null : Number(e.target.value))} /></Field>
        </div>
        <div className="flex flex-wrap items-center gap-4 mt-2">
          {FLAGS.map(([k, l]) => <label key={k} className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={!!val(k)} onChange={(e) => set(k, e.target.checked)} />{tr(l)}</label>)}
          <div className="ml-auto flex gap-2">
            <button className="btn" disabled={!dirty || !text.trim()} onClick={save}>{tr("Save changes")}</button>
            <button className="btn btn-primary" disabled={dirty} title={dirty ? tr("Save your changes first.") : ""} onClick={() => onConfirm(current)}>{tr("Confirm")}</button>
          </div>
        </div>
        <ErrorBox error={err} />
      </div>
    </Card>
  );
}


const csv = (s: string) => s.split(/[,，\s]+/).map((x) => x.trim()).filter(Boolean);

/** spec v3 Stage 1: a multi-turn edit requirement (turns, base project, expected tools, expected stale targets).
 *  Expectations use the same declarative shape the workflow rules check. */
function ConversationForm({ requirement, onDone, onConfirm }: { requirement?: any; onDone: (r: any, tasks: any[], draft: boolean) => void; onConfirm?: (r: any) => void }) {
  const tr = useT();
  const c0 = requirement?.parsed?.conversation || {};
  const [title, setTitle] = useState<string>(requirement?.text || "");
  const [turns, setTurns] = useState<string[]>(c0.turns?.length ? c0.turns : [""]);
  const [base, setBase] = useState<string>(typeof c0.base_state_ref === "string" ? c0.base_state_ref : "fixture:edits.base");
  const [req, setReq] = useState<string>((c0.expected_tools?.require || []).join(", "));
  const [forbid, setForbid] = useState<string>((c0.expected_tools?.forbid || ["write_script", "design_anchors", "plan_storyboard"]).join(", "));
  const [stale, setStale] = useState<{ kind: string; id: string; fields: string }[]>((c0.expected_stale || []).map((x: any) => ({ kind: x.shot ? "shot" : "anchor", id: x.shot || x.anchor, fields: (x.fields || []).join(", ") })));
  const [untouched, setUntouched] = useState<string>((c0.untouched || []).join(", "));
  const [changed, setChanged] = useState<{ path: string; contains: string }[]>((c0.changed || []).map((x: any) => ({ path: x.path, contains: x.contains ?? x.equals ?? "" })));
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const conv = () => ({
    turns: turns.map((x) => x.trim()).filter(Boolean), base_state_ref: base,
    expected_tools: { require: csv(req), forbid: csv(forbid) },
    expected_stale: stale.filter((x) => x.id.trim()).map((x) => ({ [x.kind]: x.id.trim(), fields: csv(x.fields) })),
    untouched: csv(untouched), changed: changed.filter((x) => x.path.trim()).map((x) => ({ path: x.path.trim(), contains: x.contains })),
  });
  async function submit(draft: boolean) {
    setBusy(true); setErr(undefined);
    try {
      if (requirement) {
        const r = await api(`/requirements/${requirement.id}`, { method: "PATCH", body: { text: title, conversation: conv() } });
        onDone(r, [], true);
      } else {
        const r = await api("/requirements", { body: { text: title, draft, conversation: conv(), source: "expert" } });
        onDone(r.requirement, r.tasks, draft);
      }
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-2" data-testid="conversation-form">
      <Field label={tr("Title")}><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={tr("e.g. change S02's line, keep the rest")} /></Field>
      <div className="text-[12px] faint">{tr("Turns (the last turn is the edit that is evaluated)")}</div>
      {turns.map((x, i) => (
        <div key={i} className="flex gap-2">
          <span className="faint num text-[12px] pt-2 w-5">{i + 1}</span>
          <input className="input flex-1" aria-label={tr("Turn {n}", { n: i + 1 })} value={x} onChange={(e) => setTurns(turns.map((y, j) => (j === i ? e.target.value : y)))} />
          {turns.length > 1 && <button className="btn btn-sm btn-ghost" onClick={() => setTurns(turns.filter((_, j) => j !== i))}>✕</button>}
        </div>
      ))}
      <button className="btn btn-sm" onClick={() => setTurns([...turns, ""])}>{tr("＋ Turn")}</button>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
        <Field label={tr("Base project")}>
          <select className="select" value={base} onChange={(e) => setBase(e.target.value)}>
            <option value="fixture:edits.base">{tr("V4 fixture base project")}</option><option value="none">{tr("none (start empty)")}</option>
          </select>
        </Field>
        <Field label={tr("Expected tools")}><input className="input mono" value={req} onChange={(e) => setReq(e.target.value)} placeholder="edit_shot" /></Field>
        <Field label={tr("Forbidden tools")}><input className="input mono" value={forbid} onChange={(e) => setForbid(e.target.value)} /></Field>
      </div>
      <div className="text-[12px] faint">{tr("Expected stale (must be redone or marked stale)")}</div>
      {stale.map((x, i) => (
        <div key={i} className="flex gap-2">
          <select className="select w-[100px]" value={x.kind} onChange={(e) => setStale(stale.map((y, j) => (j === i ? { ...y, kind: e.target.value } : y)))}>
            <option value="shot">{tr("shot")}</option><option value="anchor">{tr("anchor")}</option>
          </select>
          <input className="input w-[120px] mono" placeholder="S02" value={x.id} onChange={(e) => setStale(stale.map((y, j) => (j === i ? { ...y, id: e.target.value } : y)))} />
          <input className="input flex-1 mono" placeholder="audio, video" value={x.fields} onChange={(e) => setStale(stale.map((y, j) => (j === i ? { ...y, fields: e.target.value } : y)))} />
          <button className="btn btn-sm btn-ghost" onClick={() => setStale(stale.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <button className="btn btn-sm" onClick={() => setStale([...stale, { kind: "shot", id: "", fields: "audio, video" }])}>{tr("＋ Stale target")}</button>
      <div className="text-[12px] faint">{tr("Expected changes")}</div>
      {changed.map((x, i) => (
        <div key={i} className="flex gap-2">
          <input className="input w-[220px] mono" placeholder="shot:S02.dialogue" value={x.path} onChange={(e) => setChanged(changed.map((y, j) => (j === i ? { ...y, path: e.target.value } : y)))} />
          <input className="input flex-1" placeholder={tr("contains")} value={x.contains} onChange={(e) => setChanged(changed.map((y, j) => (j === i ? { ...y, contains: e.target.value } : y)))} />
          <button className="btn btn-sm btn-ghost" onClick={() => setChanged(changed.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <button className="btn btn-sm" onClick={() => setChanged([...changed, { path: "", contains: "" }])}>{tr("＋ Expected change")}</button>
      <Field label={tr("Shots that must stay untouched")}><input className="input mono" value={untouched} onChange={(e) => setUntouched(e.target.value)} placeholder="S01, S03" /></Field>
      <div className="flex flex-wrap gap-2 justify-end">
        {requirement ? <>
          <button className="btn" disabled={busy || !turns.some((x) => x.trim())} onClick={() => submit(true)}>{tr("Save changes")}</button>
          {onConfirm && <button className="btn btn-primary" disabled={busy} onClick={() => onConfirm(requirement)}>{tr("Confirm")}</button>}
        </> : <>
          <button className="btn" disabled={busy || !turns.some((x) => x.trim())} onClick={() => submit(true)}>{tr("Save as draft")}</button>
          <button className="btn btn-primary" disabled={busy || !turns.some((x) => x.trim())} onClick={() => submit(false)}>{tr("Save & create task")}</button>
        </>}
      </div>
      <ErrorBox error={err} />
    </div>
  );
}
