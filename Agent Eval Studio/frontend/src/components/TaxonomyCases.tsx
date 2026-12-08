"use client";
/* tax-v2 sub-class explorer and the case chain:
   requirement text -> sub-class tags (primary / secondary / traits) -> derived tasks -> Rubric (review state, criteria) -> verdict basis.
   Filter real cases by sub-class or trait; hidden test samples are listed with their text masked. */
import Link from "next/link";
import React, { useState } from "react";
import { api, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { currentLang, useT } from "@/lib/i18n";
import { Chart, base } from "@/components/Chart";
import { Card, Empty, ErrorBox, Loading, Origin } from "@/components/ui";

const zh = () => currentLang() === "zh";
export const nodeName = (n: any) => (zh() && n?.name_zh ? n.name_zh : n?.name || "");

export function TagChips({ tag, testId }: { tag?: any; testId?: string }) {
  const tr = useT();
  if (!tag) return <span className="faint text-[12px]">{tr("untagged")}</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-1" data-testid={testId}>
      <span className="pill" style={{ color: "var(--accent)", background: "var(--accent-soft)" }} title={tr("Primary sub-class")}>{nodeName(tag.primary)}</span>
      {(tag.secondary || []).map((n: any) => <span key={n.id} className="pill" style={{ color: "var(--ink-2)", background: "var(--panel-2)" }} title={tr("Secondary sub-class")}>+ {nodeName(n)}</span>)}
      {tag.status === "needs_review" && <span className="pill" style={{ color: "var(--warn)" }}>{tr("needs review")}</span>}
    </span>
  );
}

export function SubclassExplorer() {
  const tr = useT();
  const q = useQuery();
  const node = q.get("node") || "";
  const trait = q.get("trait") || "";
  const status = q.get("tagstatus") || "";
  const rid = q.get("case") || "";
  const tree = useApi<any>("/taxonomy/v2");
  const cases = useApi<any>(q.ready ? `/taxonomy/cases?node=${encodeURIComponent(node)}&trait=${encodeURIComponent(trait)}&status=${encodeURIComponent(status)}` : null);
  if (tree.error) return <ErrorBox error={tree.error} />;
  if (!tree.data) return <Loading />;
  const t = tree.data;
  const parents: string[] = Array.from(new Set(t.leaves.map((l: any) => l.parent)));
  const traitDims: string[] = Array.from(new Set(t.traits.map((x: any) => x.dimension)));
  const picked = t.leaves.find((l: any) => l.id === node);
  return (
    <div className="mt-3" data-testid="subclass-explorer">
      <SubclassMap t={t} node={node} />
      <Card className="mt-3" title={tr("Sub-classes (tax-v2)")} sub={tr("{n} requirements tagged · {r} need review · {h} confirmed by a person", { n: t.summary.total, r: t.summary.needs_review, h: t.summary.human })}
        attrs={{ "data-demo-target": "subclass-tree" }} right={<button className="btn btn-sm" data-testid="tx2-clear" onClick={() => setQuery({ node: null, trait: null, tagstatus: null, case: null })}>{tr("Clear filters")}</button>}>
        <div className="text-[12.5px] muted mb-2" data-testid="tx2-principle">{tr("Primary = what the film is for. Secondary = up to two more purposes that clearly apply. Traits = facts about the brief (subject, sound, constraints, clarity).")}</div>
        <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
          {parents.map((p) => (
            <div key={p}>
              <div className="text-[12px] faint mb-1">{tr(p)}</div>
              {t.leaves.filter((l: any) => l.parent === p).map((l: any) => (
                <button key={l.id} data-testid={`tx2-leaf-${l.code}`} onClick={() => setQuery({ node: node === l.id ? null : l.id, case: null })}
                  className="w-full flex items-center gap-2 px-2 py-1 rounded hover:bg-[var(--panel-2)] text-left text-[13px]" style={node === l.id ? { background: "var(--accent-soft)" } : undefined}>
                  <span>{nodeName(l)}</span>
                  {l.secondary_count > 0 && <span className="faint text-[11px]">+{l.secondary_count}</span>}
                  {l.needs_review > 0 && <span className="text-[11px]" style={{ color: "var(--warn)" }}>●{l.needs_review}</span>}
                  <span className="ml-auto num">{l.primary_count}</span>
                </button>
              ))}
            </div>
          ))}
        </div>
        <div className="mt-3 pt-3 border-t hair flex flex-wrap gap-x-4 gap-y-1">
          {traitDims.map((d) => (
            <span key={d} className="inline-flex flex-wrap items-center gap-1">
              <span className="faint text-[11.5px]">{tr(d)}</span>
              {t.traits.filter((x: any) => x.dimension === d).map((x: any) => (
                <button key={x.tag} data-testid={`tx2-trait-${x.tag}`} title={x.definition} onClick={() => setQuery({ trait: trait === x.tag ? null : x.tag, case: null })}
                  className="tag" style={trait === x.tag ? { background: "var(--accent-soft)", color: "var(--accent)" } : undefined}>{zh() ? x.name_zh : x.code} <span className="faint">{x.count}</span></button>
              ))}
            </span>
          ))}
        </div>
        <label className="text-[12px] inline-flex items-center gap-1 mt-2"><input type="checkbox" checked={status === "needs_review"} onChange={(e) => setQuery({ tagstatus: e.target.checked ? "needs_review" : null })} data-testid="tx2-only-review" />{tr("Only tags that need review")}</label>
      </Card>
      {picked && (
        <Card className="mt-3" attrs={{ "data-demo-target": "subclass-spec" }} title={<span>{nodeName(picked)} <span className="tag mono">{picked.id}</span></span>} sub={zh() ? picked.name : picked.name_zh} >
          <div className="text-[13px] mb-2" data-testid="tx2-definition">{picked.definition}</div>
          <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
            <div><div className="text-[12px] faint mb-1">{tr("Boundary rules")}</div><ul className="list-disc pl-4 text-[12.5px] space-y-1" data-testid="tx2-boundary">{picked.boundary.map((b: string, i: number) => <li key={i}>{b}</li>)}</ul></div>
            <div><div className="text-[12px] faint mb-1">{tr("Verbatim examples")}</div><ul className="list-disc pl-4 text-[12.5px] space-y-1">{picked.examples.map((b: string, i: number) => <li key={i}>{b}</li>)}</ul></div>
          </div>
        </Card>
      )}
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] gap-3 items-start mt-3">
        <Card attrs={{ "data-demo-target": "subclass-cases" }} title={tr("Real cases")} sub={tr("{n} requirements", { n: cases.data?.count ?? 0 })} pad={false}>
          {!cases.data ? <Loading /> : !cases.data.count ? <Empty>{tr("No requirement matches these filters.")}</Empty> : (
            <div className="overflow-auto scroll-thin" style={{ maxHeight: 560 }} data-testid="tx2-cases">
              {cases.data.cases.map((c: any) => (
                <button key={c.requirement_id} data-testid={`tx2-case-${c.requirement_id}`} onClick={() => setQuery({ case: c.requirement_id })}
                  className="w-full text-left px-4 py-2 border-b hair hover:bg-[var(--panel-2)]" style={rid === c.requirement_id ? { background: "var(--accent-soft)" } : undefined}>
                  <div className="text-[13px] truncate" title={c.hidden ? "" : c.text}>{c.hidden ? tr("🔒 hidden") : c.text}</div>
                  <div className="flex flex-wrap items-center gap-2 mt-1"><Origin o={c.origin} /><TagChips tag={c.tag} />
                    <span className="ml-auto faint text-[11.5px]">{tr("{n} tasks", { n: c.tasks.length })} · {c.passed}/{c.runs} {tr("passed")}</span></div>
                </button>
              ))}
            </div>
          )}
        </Card>
        {rid ? <CaseChain rid={rid} /> : <Card><Empty>{tr("Pick a case to follow it from the requirement to the Rubric.")}</Empty></Card>}
      </div>
    </div>
  );
}

/** Interactive map of the 18 sub-classes: a sunburst for the hierarchy and bars for the counts. Click a node or a bar and the cases below follow. */
function SubclassMap({ t, node }: { t: any; node: string }) {
  const tr = useT();
  const parents: string[] = Array.from(new Set(t.leaves.map((l: any) => l.parent)));
  const max = Math.max(1, ...t.leaves.map((l: any) => l.primary_count + l.secondary_count));
  const pick = (id: string) => setQuery({ node: node === id ? null : id, case: null });
  const total = t.leaves.reduce((a: number, l: any) => a + l.primary_count, 0);
  return (
    <Card title={tr("Sub-class map")} sub={tr("Inner ring: level-2 class · outer ring: level-3 sub-class (size = primary tags) · click to list its cases below")}
      attrs={{ "data-testid": "tx2-chart", "data-demo-target": "subclass-chart" }}>
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] gap-4 items-start">
        <Chart height={380} onClick={(p) => { const id = p.data?.leafId; if (id) pick(id); }} option={(th) => {
          const b = base(th);
          const cols = [th.s1, th.s2, th.s3, th.s7];
          return {
            tooltip: { ...b.tooltip, trigger: "item", formatter: (p: any) => `${p.name}: <b>${p.data?.leafId ? p.data.count : p.value}</b> ${tr("requirements")}` },
            series: [{
              type: "sunburst", radius: ["14%", "94%"], sort: undefined, nodeClick: false,
              itemStyle: { borderColor: th.panel, borderWidth: 2, borderRadius: 4 },
              label: { color: "#fff", fontSize: 11, minAngle: 14, overflow: "truncate" },
              levels: [{}, { r0: "14%", r: "46%", label: { rotate: "tangential", fontWeight: 600 } }, { r0: "46%", r: "94%", label: { rotate: "radial" } }],
              data: parents.map((p, i) => ({
                name: tr(p), itemStyle: { color: cols[i % cols.length] },
                children: t.leaves.filter((l: any) => l.parent === p).map((l: any) => ({
                  name: nodeName(l), leafId: l.id, count: l.primary_count, value: Math.max(l.primary_count, 0.35),
                  itemStyle: { color: cols[i % cols.length], opacity: node && node !== l.id ? 0.35 : l.primary_count ? 0.85 : 0.25, borderColor: node === l.id ? th.ink : th.panel, borderWidth: node === l.id ? 3 : 2 },
                })),
              })),
            }],
          };
        }} />
        <div data-testid="tx2-bars" className="space-y-3">
          {parents.map((p) => (
            <div key={p}>
              <div className="text-[12px] faint mb-1">{tr(p)}</div>
              {t.leaves.filter((l: any) => l.parent === p).map((l: any) => (
                <button key={l.id} data-testid={`tx2-bar-${l.code}`} aria-pressed={node === l.id} onClick={() => pick(l.id)} title={l.definition}
                  className="w-full grid items-center gap-2 px-1 py-0.5 rounded hover:bg-[var(--panel-2)] text-left text-[12.5px]"
                  style={{ gridTemplateColumns: "150px 1fr 56px", ...(node === l.id ? { background: "var(--accent-soft)" } : {}) }}>
                  <span className="truncate">{nodeName(l)}</span>
                  <span className="flex h-3 rounded overflow-hidden" style={{ background: "var(--line)" }}>
                    <span style={{ width: `${(l.primary_count / max) * 100}%`, background: "var(--s1)" }} />
                    <span style={{ width: `${(l.secondary_count / max) * 100}%`, background: "var(--s1)", opacity: 0.35 }} />
                  </span>
                  <span className="num text-right">{l.primary_count}{l.secondary_count ? <span className="faint">+{l.secondary_count}</span> : null}</span>
                </button>
              ))}
            </div>
          ))}
          <div className="text-[11.5px] faint">{tr("Solid = primary tags, light = also tagged as secondary")} · {tr("{n} requirements tagged", { n: total })}</div>
        </div>
      </div>
    </Card>
  );
}

function Step({ n, title, testId, children }: { n: number; title: string; testId: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-3" data-testid={testId}>
      <div className="flex flex-col items-center"><span className="w-6 h-6 rounded-full grid place-items-center text-[12px] font-semibold" style={{ background: "var(--accent-soft)", color: "var(--accent)" }}>{n}</span><span className="flex-1 w-px my-1" style={{ background: "var(--line)" }} /></div>
      <div className="min-w-0 flex-1 pb-4"><div className="text-[12px] faint mb-1">{title}</div>{children}</div>
    </div>
  );
}

export function CaseChain({ rid }: { rid: string }) {
  const tr = useT();
  const { data: c, error, reload } = useApi<any>(`/taxonomy/cases/${rid}`);
  const tree = useApi<any>("/taxonomy/v2");
  const [edit, setEdit] = useState(false);
  const [primary, setPrimary] = useState("");
  const [second, setSecond] = useState("");
  const [who, setWho] = useState("");
  const [err, setErr] = useState<Error>();
  if (error) return <Card><ErrorBox error={error} /></Card>;
  if (!c) return <Card><Loading /></Card>;
  const leaves: any[] = tree.data?.leaves || [];
  async function save() {
    setErr(undefined);
    try { await api(`/taxonomy/cases/${rid}/tag`, { method: "PUT", body: { primary, secondary: second ? [second] : [], reviewer: who, note: "corrected in the case view" } }); setEdit(false); reload(); }
    catch (e: any) { setErr(e); }
  }
  return (
    <Card title={tr("Case chain")} sub={<span className="mono">{c.requirement_id}</span>} attrs={{ "data-testid": "case-chain", "data-demo-target": "case-chain" }}>
      <Step n={1} title={tr("Requirement (original text)")} testId="chain-text">
        <div className="text-[13.5px] whitespace-pre-wrap" style={{ maxHeight: 140, overflow: "auto" }}>{c.hidden ? tr("🔒 hidden") : c.text}</div>
        <div className="mt-1 flex items-center gap-2"><Origin o={c.origin} /><span className="faint text-[12px]">{c.language}</span></div>
      </Step>
      <Step n={2} title={tr("Sub-class tags (primary / secondary)")} testId="chain-tags">
        <TagChips tag={c.tag} testId="chain-tag-chips" />
        <div className="flex flex-wrap gap-1 mt-2">{c.tag.traits.map((x: string) => <span key={x} className="tag">{x}</span>)}</div>
        <div className="text-[12px] faint mt-2">{c.tag.source === "human" ? `${tr("Confirmed by")} ${c.tag.reviewer}` : `${tr("Rule")} ${c.tag.taxonomy_version} · ${c.tag.reason} · ${tr("confidence")} ${pct(c.tag.confidence, 0)}`}</div>
        {!c.hidden && Object.keys(c.scores || {}).length > 0 && <div className="text-[11.5px] faint mt-1 mono">{Object.entries<number>(c.scores).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>}
        <button className="btn btn-sm mt-2" data-testid="chain-fix-tag" onClick={() => { setEdit(!edit); setPrimary(c.tag.primary.id); }}>{tr("Correct the tags")}</button>
        {edit && (
          <div className="mt-2 flex flex-wrap items-center gap-2" data-testid="chain-fix-form">
            <select className="select w-auto" value={primary} onChange={(e) => setPrimary(e.target.value)}>{leaves.map((l) => <option key={l.id} value={l.id}>{nodeName(l)}</option>)}</select>
            <select className="select w-auto" value={second} onChange={(e) => setSecond(e.target.value)}><option value="">{tr("no secondary")}</option>{leaves.filter((l) => l.id !== primary).map((l) => <option key={l.id} value={l.id}>{nodeName(l)}</option>)}</select>
            <input className="input w-32" placeholder={tr("Reviewer")} value={who} onChange={(e) => setWho(e.target.value)} />
            <button className="btn btn-sm btn-primary" disabled={!who.trim()} onClick={save}>{tr("Save")}</button>
            {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{err.message}</span>}
          </div>
        )}
      </Step>
      <Step n={3} title={tr("Derived tasks")} testId="chain-tasks">
        {!c.tasks.length ? <div className="faint text-[12.5px]">{tr("No task derived yet.")}</div> : c.tasks.map((t: any) => (
          <div key={t.id} className="text-[12.5px] flex flex-wrap items-center gap-2 mb-1">
            {t.hidden ? <span>{tr("🔒 hidden")}</span> : <Link className="underline" href={`/tasks/?id=${t.id}`}>{t.title}</Link>}
            <span className="tag">{t.difficulty}</span>{t.split && <span className="tag">{t.split}</span>}
            <span className="faint">{t.runs} {tr("runs")}{t.latest_score !== null && t.latest_score !== undefined ? ` · ${tr("latest")} ${pct(t.latest_score, 0)}` : ""}</span>
          </div>
        ))}
      </Step>
      <Step n={4} title={tr("Rubric review and verdict basis")} testId="chain-rubric">
        {c.tasks.map((t: any) => (
          <div key={t.id} className="mb-3">
            {t.rubric ? (
              <div className="text-[12.5px] mb-1">
                <Link className="underline" href={`/rubrics/?task=${t.id}`}>{`Rubric v${t.rubric.version}`}</Link> · <span className="tag">{t.rubric.status}</span>
                {t.rubric.approved_by ? ` · ${tr("approved by")} ${t.rubric.approved_by}` : ""} · {t.rubric.hard} {tr("hard")} / {t.rubric.soft} {tr("soft")} · <span className="mono faint">{t.rubric.generator}</span>
              </div>
            ) : <div className="faint text-[12.5px]">{tr("No Rubric.")}</div>}
            {t.hidden && <div className="faint text-[12px]">{tr("Criteria are not shown for hidden test samples.")}</div>}
            {t.criteria && (
              <table className="tbl text-[12px]" data-testid="chain-criteria">
                <thead><tr><th>{tr("Code")}</th><th>{tr("Type")}</th><th className="text-right">{tr("Weight")}</th><th>{tr("Check")}</th><th>{tr("Basis in the latest run")}</th></tr></thead>
                <tbody>{t.criteria.map((k: any) => {
                  const b = t.latest_execution?.basis?.find((x: any) => x.code === k.code);
                  return (
                    <tr key={k.code}><td className="mono">{k.code}</td><td>{k.type}</td><td className="text-right num">{k.weight}</td>
                      <td className="max-w-[220px]"><div className="truncate" title={k.description}>{k.description}</div><div className="faint mono text-[11px]">{k.verification}</div></td>
                      <td className="max-w-[240px]">{b ? <><span className="num">{b.score === null || b.score === undefined ? tr("n/a") : b.score}</span> <span className="faint" title={b.evidence}>{String(b.evidence || "").slice(0, 70)}</span></> : <span className="faint">–</span>}</td></tr>
                  );
                })}</tbody>
              </table>
            )}
            {t.latest_execution && <div className="text-[12px] mt-1">{tr("Latest verdict")}: <b>{t.latest_execution.success ? tr("pass") : tr("fail")}</b> · {pct(t.latest_execution.weighted_score, 0)}{t.latest_execution.failure_category ? ` · ${t.latest_execution.failure_category}` : ""} · {t.latest_execution.human_verified ? tr("human verified") : tr("AI annotation")}
              {" "}<Link className="underline" href={`/executions/?id=${t.latest_execution.id}`}>{tr("Open run")}</Link></div>}
          </div>
        ))}
      </Step>
    </Card>
  );
}
