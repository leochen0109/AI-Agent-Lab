// moved from app/labeling/page.tsx on 2026-12-12 (V6 six-page navigation); shown as a tab of the new page
"use client";
/* Data labeling (2026-12-08). One workspace for structured labels on tasks, gold references and stage outputs, plus
   the result review (former Human QA) and the shot spot review. AI pre-labels come from data that already exists;
   a person confirms (Enter) or corrects them. Keys: 1-9 pick an option of the first field, Enter saves, J / K move,
   S skips, E jumps to the reason. Hidden test tasks never appear here. */
import React, { useEffect, useMemo, useRef, useState } from "react";
import { API, api, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Card, Empty, ErrorBox, Loading, PageHead, Toast } from "@/components/ui";
import { AiCat, sameVcat, VcatEditor, vcatName, vcatOf, VcatValue } from "@/components/VideoCatFields";
import { STAGE_LABEL } from "@/components/Workflow";

const TABS: [string, string][] = [["task", "Task samples"], ["reference", "Gold references"], ["stage", "Stage quality"]];
const STATES: [string, string][] = [["pending", "To label"], ["done", "Labeled"], ["disputed", "Disputed"], ["seeded", "AI pre-label (auto-adopted)"]];
const FIELD_LABEL: Record<string, string> = { category: "Category", difficulty: "Difficulty", keep: "Keep in set", ambiguous: "Ambiguous",
  gold_ok: "Good enough as reference", verdict: "Stage verdict", score: "Quality (1-5)" };

export default function Labeling() {
  const tr = useT();
  const q = useQuery();
  const tab = TABS.find(([key]) => key === q.get("ltab"))?.[0] || "task";
  const [who, setWho] = useState("");
  useEffect(() => { try { setWho(localStorage.getItem("ldps-labeler") || ""); } catch {} }, []);
  const agree = useApi<any>("/labeling/agreement", 15000);
  const a = agree.data;
  const ax = useApi<any>("/line/category/agreement", 15000);
  const x2 = ax.data;
  return (
    <div className="fade-in">
      <PageHead title={tr("Data labeling")} sub={tr("Label tasks, gold references and stage outputs. The AI suggestion comes from existing data; you confirm or correct it.")}
        right={<div className="flex flex-wrap items-center justify-end gap-2">
          {a && a.hidden_review?.n > 0 && <span className="pill" data-testid="label-hidden-agreement" title={tr("Hidden-set reviews by a person that confirmed the reference result")}
            style={{ color: "var(--good)", background: "var(--good-soft)" }}>{tr("Hidden-set review agreement {c}/{n}", { c: a.hidden_review.confirmed, n: a.hidden_review.n })}</span>}
          {a && a.labeled === 0 && a.seeded > 0 && <span className="pill" data-testid="label-human-none" title={tr("Seeded labels are AI pre-labels adopted automatically and are not counted")}
            style={{ color: "var(--muted)" }}>{tr("Human agreement: no human labels yet")}</span>}
          {a && a.labeled > 0 && <span className="pill" data-testid="label-agreement" title={tr("Share of your labels that match the AI suggestion")}
            style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>{tr("Human agreement {p} · {n} labels", { p: pct(a.overall, 0), n: a.labeled })}</span>}
          {x2 && x2.labeled > 0 && <span className="pill" data-testid="vcat-agreement" title={tr("Share of human-labeled tasks whose main leaf matches the model (tax-video-v1)")}
            style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>{tr("Category agreement {p} · {n} labeled", { p: pct(x2.overall, 0), n: x2.labeled })}</span>}
          <input className="input min-w-[110px] max-w-[150px] shrink-0" placeholder={tr("Your name")} aria-label={tr("Your name")} value={who} data-testid="labeler-name"
            onChange={(e) => { setWho(e.target.value); try { localStorage.setItem("ldps-labeler", e.target.value); } catch {} }} />
        </div>} />
      {<LabelWorkspace key={tab} targetType={tab} who={who} onSaved={() => { agree.reload(); ax.reload(); }} />}
    </div>
  );
}

/** A new queue: tasks or gold references of one dataset version, or the stages of one finished benchmark run. */
function NewQueue({ targetType: initialType, who, compact, onDone }: { targetType: string; who: string; compact?: boolean; onDone: (id: string) => void }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const [src, setSrc] = useState("");
  const [err, setErr] = useState<Error>();
  const [targetType,setType] = useState(initialType);
  const stage = targetType === "stage";
  const ds = useApi<any[]>(open && !stage ? "/datasets?domain_id=video_agent" : null);
  const runs = useApi<any[]>(open && stage ? "/benchmarks?domain_id=video_agent" : null);
  const opts: [string, string][] = stage
    ? (runs.data || []).filter((r) => r.status === "done").map((r) => [r.id, r.display_name || r.name])
    : (ds.data || []).flatMap((d) => (d.versions || []).map((v: any) => [v.id, `${d.name} · v${v.version}`] as [string, string]));
  useEffect(() => {
    if (open && !stage && ds.data) {
      const v = ds.data.find(d => d.name === "V6 后训练数据集（正式）")?.versions
        ?.filter((v:any) => v.status === "published").sort((a:any,b:any) => b.version-a.version)[0];
      if (v) setSrc(v.id);
    }
  }, [ds.data, open, stage, targetType]);
  if (!open) return <button className={`btn btn-sm ${compact ? "" : "btn-primary"}`} data-testid="label-new-queue" onClick={() => setOpen(true)}>+ {tr("New queue")}</button>;
  async function create() {
    setErr(undefined);
    try {
      const name = opts.find((o) => o[0] === src)?.[1] || src;
      const r = await api("/labeling/queues", { body: { name, target_type: targetType, created_by: who || "anonymous",
        filter: stage ? { run_id: src } : { dataset_version_id: src } } });
      setOpen(false); onDone(r.id);
    } catch (e: any) { setErr(e); }
  }
  return (
    <span className="inline-flex items-center gap-1.5" data-testid="label-new-queue-form">
      <select className="select w-auto" aria-label="标注对象" value={targetType} onChange={e=>{setType(e.target.value);setSrc("")}}>
        {TABS.map(([k,label])=><option key={k} value={k}>{tr(label)}</option>)}
      </select>
      <select className="select w-auto max-w-[260px]" value={src} onChange={(e) => setSrc(e.target.value)} data-testid="label-new-queue-source"
        aria-label={tr(stage ? "Benchmark run" : "Dataset version")}>
        <option value="">{tr(stage ? "Pick a finished benchmark run" : "Pick a dataset version")}</option>
        {opts.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
      </select>
      <button className="btn btn-sm btn-primary" disabled={!src} onClick={create} data-testid="label-new-queue-create">{tr("Create")}</button>
      <button className="btn btn-sm btn-ghost" onClick={() => setOpen(false)}>{tr("Cancel")}</button>
      {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{err.message}</span>}
    </span>
  );
}

function LabelWorkspace({ targetType: preferred, who, onSaved }: { targetType: string; who: string; onSaved: () => void }) {
  const tr = useT();
  const q = useQuery();
  const queues = useApi<any[]>("/labeling/queues");
  const mine = (queues.data || []).filter((x) => TABS.some(([k])=>k===x.target_type));
  const history = (x:any) => /Release|Core-14/i.test(x.name);
  const version = (x:any) => Number(x.name.match(/V6 后训练数据集.*v(\d+)/)?.[1] || 0);
  mine.sort((a,b) => version(b)-version(a) || Number(history(a))-Number(history(b)));
  const selected = mine.find(x=>x.id===q.get("queue")) || mine.find(x=>x.target_type===preferred) || mine[0];
  const targetType = selected?.target_type || preferred;
  const queueId = selected?.id;
  const state = q.get("state") || "pending";
  const list = useApi<any[]>(queueId ? `/labeling/items?queue=${queueId}` : null);
  const all = list.data || [];
  const low = targetType==="task" && q.get("lowconf") === "1";
  const lowCount = all.filter((i) => i.vcat?.needs_review && i.state === state).length;
  // low-confidence categories come first; "only low confidence" narrows the list to them
  const shown = all.filter((i) => i.state === state && (!low || i.vcat?.needs_review))
    .map((i, n) => ({ i, n })).sort((a, b) => (+!!b.i.vcat?.needs_review - +!!a.i.vcat?.needs_review) || a.n - b.n).map((x) => x.i);
  const itemKey = q.get("item") || shown[0]?.key;
  const item = shown.find((i) => i.key === itemKey) || all.find((i) => i.key === q.get("item")) || shown[0];
  const queue = mine.find((x) => x.id === queueId);
  const [toast, setToast] = useState<string>();
  const [err, setErr] = useState<Error>();
  if (queues.error) return <ErrorBox error={queues.error} />;
  if (!queues.data) return <Loading />;
  if (!mine.length) return <Card><Empty>{tr("No labeling queue for this kind of object yet.")}</Empty>
    <div className="flex justify-center pb-3"><NewQueue key={targetType} targetType={targetType} who={who} onDone={(id) => { queues.reload(); setQuery({ queue: id, item: null }); }} /></div></Card>;
  const counts = Object.fromEntries(STATES.map(([k]) => [k, all.filter((i) => i.state === k).length]));
  const move = (d: number) => {
    const i = shown.findIndex((x) => x.key === item?.key);
    const n = shown[Math.min(shown.length - 1, Math.max(0, i + d))];
    if (n) setQuery({ item: n.key }, true);
  };
  async function apply() {
    setErr(undefined);
    try {
      const r = await api("/labels/apply", { body: { queue: queueId, created_by: who, only_agreed: false } });
      setToast(tr("New draft dataset version with {n} tasks: publish it on the Dataset versions page.", { n: r.samples }));
    } catch (e: any) { setErr(e); }
  }
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3" data-demo-target="label-toolbar">
        <select className="select w-auto" value={queueId} data-testid="label-queue" onChange={(e) => setQuery({ queue: e.target.value, item: null, lowconf:null, ltab:null })}>
          {[false,true].map(old => <optgroup key={String(old)} label={old ? "历史" : "当前"}>
            {mine.filter(x => history(x) === old).map(x => <option key={x.id} value={x.id}>{tr(TABS.find(([k])=>k===x.target_type)![1])} · {tr(x.name)} · {x.total}</option>)}
          </optgroup>)}
        </select>
        <NewQueue key={targetType} targetType={targetType} who={who} compact onDone={(id) => { queues.reload(); setQuery({ queue: id, item: null }); }} />
        <div className="flex gap-1" data-testid="label-states">
          {STATES.map(([k, label]) => <button key={k} className={`btn btn-sm ${state === k ? "btn-primary" : ""}`} data-testid={`label-state-${k}`}
            onClick={() => setQuery({ state: k, item: null })}>{tr(label)} <span className="faint num">{counts[k] ?? 0}</span></button>)}
        </div>
        {targetType === "task" && <label className="inline-flex items-center gap-1 text-[12.5px]" data-testid="label-lowconf-wrap"
          title={tr("Show only tasks whose category the model gave with low confidence")}>
          <input className="peer sr-only" type="checkbox" checked={low} onChange={(e) => setQuery({ lowconf: e.target.checked ? "1" : null, item: null })} data-testid="label-lowconf" />
          <span className="rounded-full px-2 py-1 cursor-pointer bg-[var(--panel-2)] peer-focus-visible:ring-2 peer-checked:bg-[var(--accent-soft)] peer-checked:text-[var(--accent)]">{low ? "✓ " : ""}{tr("Low confidence only")}</span> <span className="faint num">{lowCount}</span></label>}
        <span className="ml-auto inline-flex items-center gap-1">
          <a className="btn btn-sm" href={`${API}/api/labels/export?queue=${queueId}&format=json`} download data-testid="label-export-json">JSON</a>
          <a className="btn btn-sm" href={`${API}/api/labels/export?queue=${queueId}&format=csv`} download data-testid="label-export-csv">CSV</a>
          {targetType === "task" && <button className="btn btn-sm" onClick={apply} disabled={!who} data-testid="label-apply"
            title={tr("Tasks you kept become a new draft dataset version; frozen versions never change")}>{tr("Add to a new dataset version")}</button>}
        </span>
      </div>
      <ErrorBox error={err} />
      <Toast msg={toast} onDone={() => setToast(undefined)} />
      <div className="grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)_minmax(400px,440px)] gap-3 items-start" data-testid="label-layout">
        <Card pad={false} title={tr(queue?.name || "")}>
          <div className="max-h-[calc(100vh-260px)] overflow-auto scroll-thin py-1 mt-2" data-testid="label-list">
            {state === "seeded" && <div className="faint text-[11.5px] px-4 py-2" data-testid="seed-note">{tr("These labels are the AI pre-label adopted automatically (demo-seed), not human labels. Open one and label it to replace it with your own.")}</div>}
            {!list.data ? <Loading /> : !shown.length ? <Empty>{tr(state === "pending" ? "Everything in this queue is labeled." : "Nothing here.")}</Empty> :
              shown.map((i) => (
                <button key={i.key} onClick={() => setQuery({ item: i.key }, true)} data-testid="label-item"
                  className="w-full text-left px-4 py-2 border-b hair hover:bg-[var(--panel-2)]" style={i.key === item?.key ? { background: "var(--accent-soft)" } : undefined}>
                  <div className="text-[12.5px] break-words" style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }} title={i.title}>{i.title}</div>
                  <div className="faint text-[11.5px] flex flex-wrap gap-x-2 mt-0.5"><span>{tr(i.split)}</span>
                    <span>{i.vcat ? vcatName(i.vcat.current) : tr(i.category)}</span>
                    {i.vcat?.needs_review && <span style={{ color: "var(--warn)" }} data-testid="label-item-lowconf">{tr("needs review")}</span>}
                    {i.stage && <span>{tr(STAGE_LABEL[i.stage] || i.stage)}</span>}</div>
                </button>
              ))}
          </div>
        </Card>
        {item ? <>
          <Context item={item} />
          <LabelForm key={queueId+item.key} item={item} fields={queue?.fields || []} who={who} queueId={queueId}
            onSaved={() => { list.reload(); queues.reload(); onSaved(); move(1); }} onMove={move} />
        </> : <Card className="lg:col-span-2"><Empty>{tr("Select an item.")}</Empty></Card>}
      </div>
    </div>
  );
}

function Context({ item }: { item: any }) {
  const tr = useT();
  const c = useApi<any>(`/labeling/context?target_type=${item.target_type}&target_id=${item.target_id}&stage=${item.stage || ""}`);
  return (
    <Card title={item.title} sub={<span className="flex flex-wrap gap-2"><span className="tag">{tr(item.split)}</span><span className="tag">{item.vcat ? vcatName(item.vcat.current) : tr(item.category)}</span>
      <span className="tag">{tr(item.difficulty)}</span>{item.stage && <span className="tag">{tr(STAGE_LABEL[item.stage] || item.stage)}</span>}
      {item.execution_id && <a className="tag hover:underline" href={`/executions/?id=${item.execution_id}`}>{tr("Open the run")}</a>}</span>}>
      <div className="space-y-2 max-h-[calc(100vh-300px)] overflow-auto scroll-thin mt-2" data-testid="label-context">
        {!c.data ? <Loading /> : (c.data.blocks || []).filter((b: any) => b.text).map((b: any, i: number) => (
          <div key={i} className="rounded-lg px-3 py-2" style={{ background: "var(--panel-2)" }}>
            <div className="text-[11.5px] faint mb-0.5">{tr(b.title)}</div><div className="text-[13px] whitespace-pre-wrap">{b.text}</div>
          </div>
        ))}
      </div>
    </Card>
  );
}

function LabelForm({ item, fields, who, queueId, onSaved, onMove }: { item: any; fields: [string, string][]; who: string; queueId?: string; onSaved: () => void; onMove: (d: number) => void }) {
  const tr = useT();
  const vc = item.vcat;                                               // the task's tax-video-v1 category (task queues only)
  const opts6 = useApi<any>(vc ? "/line/category/options" : null);
  const start = useMemo(() => Object.fromEntries(fields.map(([f]) => [f, item.human?.[f] ?? item.ai?.[f] ?? ""])), [item, fields]);
  const aiCat: VcatValue | null = vc ? vcatOf(vc.ai) : null;
  const startCat: VcatValue | null = vc ? vcatOf(vc.current) : null;
  const [vals, setVals] = useState<Record<string, string>>(start);
  const [tv, setTv] = useState<VcatValue | null>(startCat);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string>();
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  const opts = (f: string, kind: string) => kind.startsWith("choice:") ? kind.slice(7).split(",") : [];
  const labelChanged = fields.some(([f]) => item.ai?.[f] != null && String(vals[f]) !== String(item.ai[f]));
  const taxChanged = !!(tv && aiCat && !sameVcat(tv, aiCat));
  const changed = labelChanged || taxChanged;
  async function save() {
    setErr(undefined);
    if (!who.trim()) { setErr(tr("Enter your name at the top first.")); return; }
    if (changed && !reason.trim()) { setErr(tr("You changed the AI label: add a short reason.")); reasonRef.current?.focus(); return; }
    const values = Object.fromEntries(Object.entries(vals).filter(([, v]) => v !== ""));
    try {
      await api("/labels", { body: { target_type: item.target_type, target_id: item.target_id, stage: item.stage || "", values, labeler: who, reason, queue_id: queueId } });
      if (vc && tv && tv.main_sub) await api(`/line/tasks/${vc.task_id}/category`, { method: "PUT", body: { ...tv, reviewer: who,
        note: reason.trim() || (taxChanged ? "人工改判" : "人工确认模型分类") } });
      onSaved();
    } catch (e: any) { setErr(e.message); }
  }
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "TEXTAREA" || t.tagName === "INPUT" || t.tagName === "SELECT")) return;
      const [f0, k0] = fields[0] || [];
      const o = f0 ? opts(f0, k0) : [];
      if (/^[1-9]$/.test(e.key) && o[+e.key - 1]) { setVals((v) => ({ ...v, [f0]: o[+e.key - 1] })); e.preventDefault(); }
      else if (e.key === "Enter") { save(); e.preventDefault(); }
      else if (e.key === "j" || e.key === "s") onMove(1);
      else if (e.key === "k") onMove(-1);
      else if (e.key === "e") { reasonRef.current?.focus(); e.preventDefault(); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });
  return (
    <Card title={tr("Label")} attrs={{ "data-testid": "label-form", "data-demo-target": "label-form" }}>
      <div className="rounded-lg px-3 py-2 mt-2 text-[12.5px]" style={{ background: "var(--accent-soft)" }} data-testid="label-ai" data-demo-target="label-ai">
        <div className="font-medium" style={{ color: "var(--accent)" }}>{tr("AI suggestion")}</div>
        <div className="muted mt-0.5">{tr(item.ai_reason || "")}</div>
        {vc && <div className="mt-2 pt-2 border-t hair"><AiCat ai={vc.ai} /></div>}
      </div>
      <div className="space-y-3 mt-3">
        {vc && tv && opts6.data && (
          <div className="rounded-lg border hair px-3 py-3" data-testid="vcat-section" data-demo-target="vcat-section">
            <div className="text-[12.5px] font-medium mb-2">{tr("Category (tax-video-v1)")}
              {vc.human && <span className="faint text-[11.5px] ml-2" data-testid="vcat-by">{tr("Labeled by")} {vc.reviewer}</span>}</div>
            <VcatEditor value={tv} onChange={setTv} options={opts6.data} ai={vc.ai} />
          </div>
        )}
        <div className="grid gap-x-4 gap-y-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
          {fields.map(([f, kind]) => (
            <div key={f}>
              <div className="text-[12px] muted mb-1">{tr(FIELD_LABEL[f] || f)}</div>
              <div className="flex flex-wrap gap-1">
                {opts(f, kind).map((o: string, i: number) => (
                  <button key={o} className={`btn btn-sm ${String(vals[f]) === String(o) ? "btn-primary" : ""}`} data-testid={`label-${f}-${o}`}
                    onClick={() => setVals({ ...vals, [f]: o })} title={f === fields[0][0] ? `${i + 1}` : undefined}>
                    {tr(o)}{String(item.ai?.[f]) === String(o) && <span className="ml-1 text-[10px]" style={{ opacity: .7 }}>AI</span>}</button>
                ))}
              </div>
            </div>
          ))}
        </div>
        <textarea ref={reasonRef} className="input w-full h-16 text-[12.5px]" placeholder={tr("Reason (needed when you change the AI label)")} value={reason}
          onChange={(e) => setReason(e.target.value)} data-testid="label-reason" />
        {err && <div className="text-[12px]" style={{ color: "var(--bad)" }}>{err}</div>}
        <div className="flex items-center gap-2">
          <button className="btn btn-primary" onClick={save} data-testid="label-save">{tr(changed ? "Save correction" : "Confirm AI label")} ⏎</button>
          <button className="btn btn-ghost" onClick={() => onMove(1)} data-testid="label-skip">{tr("Skip")} (S)</button>
        </div>
        <div className="faint text-[11px]">{tr("Keys: 1-9 option · Enter save · J / K next / previous · E reason")}</div>
        {Object.keys(item.human || {}).length > 0 && <div className="faint text-[11.5px]" data-testid="label-history">
          {tr("Last labeled by {w}", { w: Object.values(item.labelers || {}).join(", ") })}</div>}
      </div>
    </Card>
  );
}
