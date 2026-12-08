"use client";
/* Labeling tab for tax-v2 (2026-12-08): the rule's pre-label (3-level primary, secondary leaves, traits, the rule's basis) is shown
   next to the requirement text; a person confirms it or changes any of the 18 leaves and the traits. Saving writes requirement_tags
   (marked as calibrated by a person) and feeds the human-agreement figure. Hidden test samples are not in any queue. */
import React, { useEffect, useMemo, useState } from "react";
import { api, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { currentLang, useT } from "@/lib/i18n";
import { Card, Empty, ErrorBox, Loading, Origin } from "@/components/ui";
import { nodeName } from "@/components/TaxonomyCases";

const STATE_STYLE: Record<string, any> = {
  needs_review: { color: "var(--warn)" }, pending: { color: "var(--ink-2)" },
  done: { color: "var(--good)", background: "var(--good-soft)" }, disputed: { color: "var(--accent)", background: "var(--accent-soft)" },
};
const STATE_LABEL: Record<string, string> = { needs_review: "Low confidence", pending: "To label", done: "Confirmed", disputed: "Changed" };

export function Tax2Labeling({ who, onSaved }: { who: string; onSaved?: () => void }) {
  const tr = useT();
  const q = useQuery();
  const queue = q.get("queue") || "todo";
  const rid = q.get("item") || "";
  const [search, setSearch] = useState("");
  const queues = useApi<any[]>("/labeling/tax2/queues");
  const items = useApi<any>(q.ready ? `/labeling/tax2/items?queue=${encodeURIComponent(queue)}&q=${encodeURIComponent(search)}` : null);
  const tree = useApi<any>("/taxonomy/v2");
  const agree = useApi<any>("/labeling/tax2/agreement");
  const list: any[] = items.data?.items || [];
  const cur = list.find((i) => i.requirement_id === rid) || null;
  useEffect(() => { if (!rid && list.length) setQuery({ item: list[0].requirement_id }, true); }, [rid, list.length, queue]);   // eslint-disable-line
  if (items.error) return <ErrorBox error={items.error} />;
  if (!queues.data || !tree.data) return <Loading />;
  const a = agree.data;
  function next(id: string) {
    const i = list.findIndex((x) => x.requirement_id === id);
    const nx = list[i + 1] || list[i - 1];
    return nx ? nx.requirement_id : "";
  }
  async function reloadAll(after?: string) {
    await Promise.all([queues.reload(), items.reload(), agree.reload()]);
    if (after !== undefined) setQuery({ item: after || null });
    onSaved?.();
  }
  return (
    <div data-testid="tax2-labeling" data-demo-target="tax2-labeling">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        {queues.data.map((x) => (
          <button key={x.id} data-testid={`tax2-queue-${x.id}`} title={tr(x.description)} onClick={() => setQuery({ queue: x.id, item: null })}
            className="px-3 h-8 rounded-full text-[12.5px] border hair" style={queue === x.id ? { background: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--accent)" } : undefined}>
            {tr(x.name)} <span className="num">{x.total}</span>{x.id !== "calibrated" && x.id !== "all" && x.needs_review > 0 && <span style={{ color: "var(--warn)" }}> ●{x.needs_review}</span>}
          </button>
        ))}
        <span className="ml-auto pill" data-testid="tax2-agreement" title={tr("Share of calibrated tags that match the rule's pre-label")}
          style={{ color: a?.labeled ? "var(--accent)" : "var(--muted)", background: a?.labeled ? "var(--accent-soft)" : undefined }}>
          {a?.labeled ? tr("Human agreement {p} · primary {pp} · {n} calibrated", { p: pct(a.overall, 0), pp: pct(a.primary, 0), n: a.labeled }) : tr("Human agreement: nothing calibrated yet")}
        </span>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.3fr)] gap-3 items-start">
        <Card title={tr("Requirements")} sub={tr("{n} in this queue", { n: items.data?.count ?? 0 })} pad={false}
          right={<input className="input w-[150px]" placeholder={tr("Search text")} aria-label={tr("Search text")} value={search} onChange={(e) => setSearch(e.target.value)} data-testid="tax2-search" />}>
          {!items.data ? <Loading /> : !list.length ? <Empty>{tr("Nothing in this queue.")}</Empty> : (
            <div className="overflow-auto scroll-thin" style={{ maxHeight: 620 }} data-testid="tax2-list">
              {list.map((i) => (
                <button key={i.requirement_id} data-testid={`tax2-item-${i.requirement_id}`} onClick={() => setQuery({ item: i.requirement_id })}
                  className="w-full text-left px-4 py-2 border-b hair hover:bg-[var(--panel-2)]" style={rid === i.requirement_id ? { background: "var(--accent-soft)" } : undefined}>
                  <div className="text-[13px] truncate" title={i.text}>{i.text}</div>
                  <div className="flex flex-wrap items-center gap-2 mt-1">
                    <Origin o={i.origin} />
                    <span className="pill" style={STATE_STYLE[i.state]}>{tr(STATE_LABEL[i.state])}</span>
                    <span className="faint text-[12px] truncate">{nodeName(i.current.primary)}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </Card>
        {cur ? <Calibrate key={cur.requirement_id + cur.state} item={cur} leaves={tree.data.leaves} traits={tree.data.traits} who={who}
            onSaved={() => reloadAll(queue === "calibrated" || queue === "all" ? cur.requirement_id : next(cur.requirement_id))} />
          : <Card><Empty>{tr("Pick a requirement to label.")}</Empty></Card>}
      </div>
    </div>
  );
}

function Chips({ node, extra }: { node: any; extra?: boolean }) {
  return <span className="pill" style={extra ? { color: "var(--ink-2)", background: "var(--panel-2)" } : { color: "var(--accent)", background: "var(--accent-soft)" }}>{extra ? "+ " : ""}{nodeName(node)}</span>;
}

function Calibrate({ item, leaves, traits, who, onSaved }: { item: any; leaves: any[]; traits: any[]; who: string; onSaved: () => void }) {
  const tr = useT();
  const human = item.current.source === "human";
  const start = human ? item.current : item.ai;
  const [primary, setPrimary] = useState<string>(start.primary.id);
  const [second, setSecond] = useState<string[]>((start.secondary || []).map((x: any) => x.id));
  const [tset, setTset] = useState<string[]>(start.traits || []);
  const [note, setNote] = useState(human ? item.current.note || "" : "");
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const parents = useMemo(() => Array.from(new Set(leaves.map((l) => l.parent))) as string[], [leaves]);
  const dims = useMemo(() => Array.from(new Set(traits.map((x) => x.dimension))) as string[], [traits]);
  const aiSame = primary === item.ai.primary.id && JSON.stringify([...second].sort()) === JSON.stringify(item.ai.secondary.map((x: any) => x.id).sort())
    && JSON.stringify([...tset].sort()) === JSON.stringify([...(item.ai.traits || [])].sort());
  async function save() {
    setErr(undefined); setBusy(true);
    try {
      await api(`/taxonomy/cases/${item.requirement_id}/tag`, { method: "PUT", body: { primary, secondary: second.filter((x) => x !== primary).slice(0, 2), traits: tset, reviewer: who, note: note || (aiSame ? "confirmed the rule pre-label" : "corrected by a person") } });
      onSaved();
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }
  const toggle = (arr: string[], v: string, set: (x: string[]) => void, max = 99) => set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v].slice(0, max));
  return (
    <Card title={tr("Calibrate the tags")} sub={<span className="mono">{item.requirement_id}</span>} attrs={{ "data-testid": "tax2-calibrate", "data-demo-target": "tax2-calibrate" }}>
      <div className="text-[13.5px] whitespace-pre-wrap mb-3" data-testid="tax2-text" style={{ maxHeight: 150, overflow: "auto" }}>{item.text}</div>
      <div className="rounded-lg border hair p-3 mb-3" data-testid="tax2-ai" data-demo-target="tax2-ai" style={{ background: "var(--panel-2)" }}>
        <div className="text-[12px] faint mb-1">{tr("AI pre-label (rule tag-rules-v2)")}</div>
        <div className="flex flex-wrap items-center gap-1">
          <Chips node={item.ai.primary} />{item.ai.secondary.map((n: any) => <Chips key={n.id} node={n} extra />)}
          {item.ai.traits.map((x: string) => <span key={x} className="tag">{x}</span>)}
        </div>
        <div className="text-[12px] faint mt-2" data-testid="tax2-ai-reason">{tr("Basis")}: {item.ai.reason} · {tr("confidence")} {pct(item.ai.confidence, 0)}{item.ai.needs_review ? ` · ${tr("needs review")}` : ""}</div>
        {Object.keys(item.ai.scores || {}).length > 0 && <div className="text-[11.5px] faint mono mt-1">{Object.entries<number>(item.ai.scores).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>}
      </div>
      <div className="space-y-3">
        <div>
          <div className="text-[12px] faint mb-1">{tr("Primary sub-class")}</div>
          <select className="select" value={primary} onChange={(e) => setPrimary(e.target.value)} data-testid="tax2-primary" aria-label={tr("Primary sub-class")}>
            {parents.map((p) => <optgroup key={p} label={p}>{leaves.filter((l) => l.parent === p).map((l) => <option key={l.id} value={l.id}>{nodeName(l)}</option>)}</optgroup>)}
          </select>
        </div>
        <div>
          <div className="text-[12px] faint mb-1">{tr("Secondary sub-classes (at most two)")}</div>
          <div className="flex flex-wrap gap-1" data-testid="tax2-secondary">
            {leaves.filter((l) => l.id !== primary).map((l) => (
              <button key={l.id} data-testid={`tax2-sec-${l.code}`} aria-pressed={second.includes(l.id)} onClick={() => toggle(second, l.id, setSecond, 2)}
                className="tag" style={second.includes(l.id) ? { background: "var(--accent-soft)", color: "var(--accent)" } : undefined}>{nodeName(l)}</button>
            ))}
          </div>
        </div>
        <div>
          <div className="text-[12px] faint mb-1">{tr("Traits")}</div>
          <div className="flex flex-wrap gap-x-4 gap-y-1" data-testid="tax2-traits">
            {dims.map((d) => (
              <span key={d} className="inline-flex flex-wrap items-center gap-1"><span className="faint text-[11.5px]">{tr(d)}</span>
                {traits.filter((x) => x.dimension === d).map((x) => (
                  <button key={x.tag} data-testid={`tax2-trait-pick-${x.tag}`} aria-pressed={tset.includes(x.tag)} title={x.definition} onClick={() => toggle(tset, x.tag, setTset)}
                    className="tag" style={tset.includes(x.tag) ? { background: "var(--accent-soft)", color: "var(--accent)" } : undefined}>{currentZh() ? x.name_zh : x.code}</button>
                ))}
              </span>
            ))}
          </div>
        </div>
        <input className="input" placeholder={tr("Reason for the change (optional)")} value={note} onChange={(e) => setNote(e.target.value)} data-testid="tax2-note" />
        <div className="flex flex-wrap items-center gap-2">
          <button className="btn btn-primary" disabled={!who.trim() || busy} onClick={save} data-testid="tax2-save">{aiSame ? tr("Confirm the AI label") : tr("Save my correction")}</button>
          {!who.trim() && <span className="text-[12px]" style={{ color: "var(--warn)" }}>{tr("Enter your name at the top first.")}</span>}
          {human && <span className="faint text-[12px]" data-testid="tax2-by">{tr("Calibrated by")} {item.current.reviewer}</span>}
          {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{err.message}</span>}
        </div>
      </div>
    </Card>
  );
}

const currentZh = () => currentLang() === "zh";
