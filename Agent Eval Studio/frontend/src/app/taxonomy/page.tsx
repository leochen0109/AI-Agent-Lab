"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState } from "react";
import { Card, ErrorBox, Field, Loading, Origin, PageHead, SectionTabs, TASK_TABS, Toast } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { currentLang, useT } from "@/lib/i18n";

const zhJoin = () => (currentLang() === "zh" ? "、" : ", ");
import { GroupBars, SubclassExplorer, Sunburst } from "@/components/TaxonomyCases";

export default function Taxonomy() {
  const tr = useT();
  const { data, error, reload } = useApi<any[]>("/taxonomy");
  const router = useRouter();
  const [sel, setSel] = useState<string>();
  const [toast, setToast] = useState<string>();
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const parents = data.filter((n) => n.level === 1);
  const kids = (pid: string) => data.filter((n) => n.parent_id === pid);
  const node = data.find((n) => n.id === sel);
  const empty = data.filter((n) => n.level === 2 && n.task_count === 0);

  return (
    <div className="fade-in">
      <SectionTabs items={TASK_TABS} />
      <PageHead title={tr("Taxonomy Explorer")} sub={<>{tr("Capability tree")}{" "}<span className="mono">{data[0]?.taxonomy_version}</span>{" "}{tr("and how well the task pool covers it. Empty leaves are gaps to fill.")}</>} />
      <Card title={tr("Coverage")} sub={tr("Inner ring: category · outer ring: subcategory · pale sectors are empty subclasses (gaps) · click to inspect")} attrs={{ "data-testid": "tx1-coverage" }}>
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-6 items-start">
          <Sunburst testId="tx1-sunburst" height={460} minAngle={20} selected={sel} onPick={(id) => setSel(sel === id ? undefined : id)}
            data={parents.map((p) => ({ id: p.id, name: tr(p.name), children: kids(p.id).map((k) => ({ id: k.id, name: tr(k.name), value: k.task_count, gap: k.task_count === 0,
              tip: `${tr(k.name)}<br/>${k.task_count ? `<b>${k.task_count}</b> ${tr("tasks")}` : tr("gap")}` })) }))} />
          <GroupBars testId="tx1-bars" selected={sel} onPick={(id) => setSel(sel === id ? undefined : id)} rowId={(id) => `tx1-bar-${id}`}
            groups={parents.map((p) => ({ key: p.id, id: p.id, title: tr(p.name), rows: kids(p.id).map((k) => ({ id: k.id, label: tr(k.name), count: k.task_count, gap: k.task_count === 0 })) }))} />
        </div>
        {empty.length > 0 && <div className="text-[12.5px] mt-3" style={{ color: "var(--warn)" }}>{tr("Coverage gaps: {g}", { g: empty.map((e) => tr(e.name)).join(zhJoin()) })}</div>}
      </Card>
      {node && <div className="mt-3"><NodeEditor key={node.id} node={node} parents={parents} onSaved={(m) => { setToast(m); reload(); }} onOpen={() => router.push(`/tasks/?category=${encodeURIComponent(node.name)}`)} /></div>}
      <SubclassExplorer />
      <Toast msg={toast} onDone={() => setToast(undefined)} />
    </div>
  );
}

function NodeEditor({ node, parents, onSaved, onOpen }: { node: any; parents: any[]; onSaved: (m: string) => void; onOpen: () => void }) {
  const tr = useT();
  const [caps, setCaps] = useState((node.capabilities || []).join(", "));
  const [kw, setKw] = useState((node.keywords || []).join(", "));
  const [name, setName] = useState("");
  const split = (s: string) => s.split(/[,，]/).map((x) => x.trim()).filter(Boolean);
  async function save() {
    await api(`/taxonomy/nodes/${node.id}`, { method: "PATCH", body: { capabilities: split(caps), keywords: split(kw) } });
    onSaved(tr("Node updated. New requirements are classified with the new keywords."));
  }
  async function add() {
    await api("/taxonomy/nodes", { body: { parent_id: node.level === 1 ? node.id : node.parent_id, name, keywords: [], capabilities: [] } });
    setName(""); onSaved(tr("Added “{n}”.", { n: name }));
  }
  return (
    <Card title={<span className="flex items-center gap-2">{tr(node.name)}<span className="tag mono">{node.id}</span></span>} sub={tr("{n} tasks", { n: node.task_count })}
      right={<button className="btn btn-sm" onClick={onOpen}>{tr("Open tasks →")}</button>}>
      <div className="flex gap-1.5 mb-3">{Object.entries<number>(node.by_origin).map(([o, n]) => <span key={o} className="inline-flex items-center gap-1"><Origin o={o} /><span className="num text-[12px]">{n}</span></span>)}</div>
      {node.level === 2 && (
        <div className="space-y-2">
          <Field label={tr("Required capabilities")}><input className="input" value={caps} onChange={(e) => setCaps(e.target.value)} /></Field>
          <Field label={tr("Classification keywords")} hint={tr("Comma separated, English and Chinese. Used by the rule classifier.")}><textarea className="textarea" rows={2} value={kw} onChange={(e) => setKw(e.target.value)} /></Field>
          <button className="btn btn-sm btn-primary" onClick={save}>{tr("Save node")}</button>
        </div>
      )}
      <div className="flex gap-2 mt-3 pt-3 border-t hair">
        <input className="input" placeholder={tr("New subcategory under {p}", { p: tr(node.level === 1 ? node.name : parents.find((p) => p.id === node.parent_id)?.name || "") })} value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn" disabled={!name.trim()} onClick={add}>{tr("Add")}</button>
      </div>
    </Card>
  );
}
