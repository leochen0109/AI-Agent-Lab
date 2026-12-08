"use client";
/* tax-v2 sub-class explorer and the case chain:
   requirement text -> sub-class tags (primary / secondary / traits) -> derived tasks -> Rubric (review state, criteria) -> verdict basis.
   Filter real cases by sub-class or trait; hidden test samples are listed with their text masked. */
import Link from "next/link";
import React, { useState } from "react";
import { api, pct, setQuery, useApi, useQuery } from "@/lib/api";
import { currentLang, useT } from "@/lib/i18n";
import { Card, Empty, ErrorBox, Loading, Origin } from "@/components/ui";
import { BasisText, dimsFound, Tax2Editor, Tax2Value, traitName } from "@/components/Tax2Fields";
import { Chart, base } from "@/components/Chart";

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

/** Text that stays whole: clamped to a few lines with a button to read it all, never cut in the middle of a word. */
export function Clamp({ text, lines = 3, testId }: { text: string; lines?: number; testId?: string }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const long = (text || "").length > lines * 34;
  return (
    <div data-testid={testId}>
      <div className="whitespace-pre-wrap break-words" style={open || !long ? undefined : { display: "-webkit-box", WebkitLineClamp: lines, WebkitBoxOrient: "vertical", overflow: "hidden" }}>{text}</div>
      {long && <button type="button" className="text-[11.5px] underline faint mt-0.5" data-testid={testId ? `${testId}-toggle` : undefined} onClick={() => setOpen(!open)}>{tr(open ? "Collapse" : "Show all")}</button>}
    </div>
  );
}

export type BarRow = { id: string; label: string; count: number; count2?: number; note?: string; gap?: boolean; review?: number; title?: string };
export type BarGroup = { key: string; title: string; rows: BarRow[]; id?: string };

/** Grouped horizontal bars: nothing overlaps and every row keeps its full label. Click a row (or a group title) to select it. */
export function GroupBars({ groups, selected, onPick, testId, rowId }: { groups: BarGroup[]; selected?: string; onPick: (id: string) => void; testId?: string; rowId?: (id: string) => string }) {
  const tr = useT();
  const max = Math.max(1, ...groups.flatMap((g) => g.rows.map((r) => r.count + (r.count2 || 0))));
  return (
    <div style={{ columnWidth: 420, columnGap: 40 }} data-testid={testId}>
      {groups.map((g) => (
        <div key={g.key} className="mb-4" style={{ breakInside: "avoid" }}>
          <div className="text-[12.5px] font-medium mb-1.5 flex items-center gap-2">
            {g.id ? <button className="hover:underline text-left" onClick={() => onPick(g.id!)} style={selected === g.id ? { color: "var(--accent)" } : undefined}>{g.title}</button> : g.title}
            <span className="faint num text-[11.5px]">{g.rows.reduce((a, r) => a + r.count, 0)}{g.rows.some((r) => r.count2) ? <span title="+ secondary"> +{g.rows.reduce((a, r) => a + (r.count2 || 0), 0)}</span> : null}</span>
          </div>
          <div className="space-y-0.5">
            {g.rows.map((r) => (
              <button key={r.id} data-testid={rowId ? rowId(r.id) : undefined} aria-pressed={selected === r.id} onClick={() => onPick(r.id)} title={r.title}
                className="w-full grid items-center gap-3 px-2 py-1 rounded hover:bg-[var(--panel-2)] text-left text-[13px]"
                style={{ gridTemplateColumns: "minmax(96px, 150px) minmax(80px, 1fr) 48px", ...(selected === r.id ? { background: "var(--accent-soft)" } : {}) }}>
                <span className="leading-snug break-words">{r.label}{r.review ? <span className="ml-1 text-[11px]" style={{ color: "var(--warn)" }} title={tr("needs review")}>●{r.review}</span> : null}</span>
                <span className="flex h-3 rounded overflow-hidden" style={{ background: "var(--line)" }}>
                  <span style={{ width: `${(r.count / max) * 100}%`, background: r.gap ? "var(--warn)" : "var(--s1)" }} />
                  <span style={{ width: `${((r.count2 || 0) / max) * 100}%`, background: "var(--s1)", opacity: 0.35 }} />
                </span>
                <span className="num text-right">{r.gap ? <span style={{ color: "var(--warn)" }}>{tr("gap")}</span> : <>{r.count}{r.count2 ? <span className="faint">+{r.count2}</span> : null}</>}</span>
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}


export type SunNode = { id: string; name: string; value?: number; tip?: string; gap?: boolean; children?: SunNode[] };

/** ECharts sunburst. Rings: 1 = solid colour, white text; later rings = tinted fill, normal ink. A sector narrower than minAngle
    prints no text (the full Chinese name and the count stay in the hover tooltip and in the bars beside it), so labels never overlap. */
export function Sunburst({ data, selected, onPick, testId, height = 440, minAngle = 16 }: { data: SunNode[]; selected?: string; onPick: (id: string) => void; testId?: string; height?: number; minAngle?: number }) {
  const tr = useT();
  const depth = (n: SunNode): number => 1 + Math.max(0, ...(n.children || []).map(depth));
  const rings = Math.max(...data.map(depth));
  const cut = rings === 4 ? [7, 24, 42, 67, 97] : rings === 3 ? [12, 34, 62, 95] : [14, 48, 95];
  return (
    <div data-testid={testId} style={{ minWidth: 0 }}>
      <Chart height={height} onClick={(p) => p.data?.id && onPick(p.data.id)} option={(t) => {
        const b = base(t);
        const cols = [t.s1, t.s2, t.s3, t.s7];
        const paint = (n: SunNode, lvl: number, color: string): any => {
          const sel = n.id === selected;
          const gap = n.gap;
          return {
            id: n.id, name: n.name, value: n.children ? undefined : Math.max(n.value || 0, 0.2), tip: n.tip,
            itemStyle: { color, opacity: lvl === 1 ? 1 : gap ? 0.16 : lvl === 2 ? 0.62 : 0.48, borderColor: sel ? t.accent : t.panel, borderWidth: sel ? 3 : 2 },
            label: lvl === 1 ? { color: "#fff" } : { color: t.ink },
            children: n.children?.map((c) => paint(c, lvl + 1, color)),
          };
        };
        const level = (i: number, rotate: string) => ({ r0: `${cut[i]}%`, r: `${cut[i + 1]}%`, label: { rotate, minAngle: i === rings - 1 ? minAngle + 2 : minAngle, width: Math.max(30, Math.round((cut[i + 1] - cut[i]) / 100 * height * 0.46) - 10), fontSize: rings === 4 && i < 2 ? 10.5 : 11.5, overflow: "truncate", fontWeight: i === 0 ? 600 : 400 } });
        return {
          tooltip: { ...b.tooltip, trigger: "item", formatter: (p: any) => p.data?.tip || p.name },
          series: [{
            type: "sunburst", radius: ["0%", "96%"], center: ["50%", "50%"], sort: undefined, nodeClick: false, animationDuration: 400,
            itemStyle: { borderRadius: 4 }, label: { fontFamily: "Inter Variable, system-ui, sans-serif" },
            emphasis: { focus: "ancestor" },
            levels: [{}, level(0, "radial"), level(1, "radial"), ...(rings >= 3 ? [level(2, "radial")] : []), ...(rings === 4 ? [level(3, "radial")] : [])],
            data: data.map((n, i) => paint(n, 1, cols[i % cols.length])),
          }],
        };
      }} />
      <div className="text-[11.5px] faint text-center mt-1">{tr("Hover a sector for its full name and count; narrow sectors show no text on purpose")}</div>
    </div>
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
  const v1 = useApi<any[]>("/taxonomy");
  const cases = useApi<any>(q.ready ? `/taxonomy/cases?node=${encodeURIComponent(node)}&trait=${encodeURIComponent(trait)}&status=${encodeURIComponent(status)}` : null);
  if (tree.error) return <ErrorBox error={tree.error} />;
  if (!tree.data) return <Loading />;
  const t = tree.data;
  const dimsUi: any[] = [...t.dimensions].sort((x: any, y: any) => x.ui_order - y.ui_order);
  const editGroups: string[] = Array.from(new Set(t.leaves.filter((l: any) => !l.dim).map((l: any) => l.parent)));
  const traitDims: string[] = ["audio", "constraint", "clarity"];
  const pickedDim = t.dimensions.find((d: any) => d.id === node);
  const picked = t.leaves.find((l: any) => l.id === node);
  const pickedParent = picked?.dim ? t.dimensions.find((d: any) => d.code === picked.dim) : null;
  // only sub-classes and dimensions filter the cases; the two outer rings of the sunburst are context
  const pick = (id: string) => { if (id.startsWith("top:") || id.startsWith("grp:")) return; setQuery({ node: node === id ? null : id, case: null }); };
  const barRow = (l: any) => ({ id: l.id, label: nodeName(l), count: l.primary_count, count2: l.secondary_count, review: l.needs_review, title: l.definition });
  const groups: BarGroup[] = [
    ...dimsUi.map((d: any) => ({ key: d.code, id: d.id, title: zh() ? d.name_zh : d.name, rows: t.leaves.filter((l: any) => l.dim === d.code).map(barRow) })),
    ...editGroups.map((p) => ({ key: p, title: tr(p), rows: t.leaves.filter((l: any) => !l.dim && l.parent === p).map(barRow) })),
  ];
  // four rings: tax-v1 class -> tax-v1 sub-class (Text-to-Video) -> dimension -> tax-v2 sub-class; editing groups have one ring less.
  // A sector's size is the number of requirements that mention the sub-class (primary + secondary), so a Person or Scene that mostly
  // appears beside other dimensions is still visible.
  const v1n = v1.data || [];
  const tops = v1n.filter((n: any) => n.level === 1);
  const tip = (l: any) => `${nodeName(l)}<br/><b>${l.primary_count}</b> ${tr("primary")} · <b>${l.secondary_count}</b> ${tr("secondary")}${l.needs_review ? ` · ${l.needs_review} ${tr("needs review")}` : ""}`;
  const leafNode = (l: any): SunNode => ({ id: l.id, name: nodeName(l), value: l.primary_count + l.secondary_count, gap: !(l.primary_count + l.secondary_count), tip: tip(l) });
  const sun2: SunNode[] = tops.map((top: any) => ({
    id: `top:${top.id}`, name: tr(top.name),
    children: v1n.filter((g: any) => g.parent_id === top.id && (g.name === "Text-to-Video" || editGroups.includes(g.name))).map((g: any) => ({
      id: `grp:${g.id}`, name: tr(g.name),
      children: g.name === "Text-to-Video"
        ? dimsUi.map((d: any) => ({ id: d.id, name: zh() ? d.name_zh : d.name, tip: `${zh() ? d.name_zh : d.name}<br/><b>${d.primary_count}</b> ${tr("primary")} · <b>${d.secondary_count}</b> ${tr("secondary")}`,
            children: t.leaves.filter((l: any) => l.dim === d.code).map(leafNode) }))
        : t.leaves.filter((l: any) => !l.dim && l.parent === g.name).map(leafNode),
    })).filter((g: any) => g.children.length),
  })).filter((x: SunNode) => x.children?.length);
  return (
    <div className="mt-3" data-testid="subclass-explorer">
      <Card title={tr("Sub-classes (tax-v2)")} sub={tr("{n} requirements tagged · {r} need review · {h} confirmed by a person", { n: t.summary.total, r: t.summary.needs_review, h: t.summary.human })}
        attrs={{ "data-testid": "tx2-chart", "data-demo-target": "subclass-chart" }}
        right={<button className="btn btn-sm" data-testid="tx2-clear" onClick={() => setQuery({ node: null, trait: null, tagstatus: null, case: null })}>{tr("Clear filters")}</button>}>
        <div className="text-[12.5px] muted mb-3" data-testid="tx2-principle">{tr("Each brief is read along Person, Scene, Object and Plot (plus Mood & Imagery and Information as fallbacks). Every dimension that clearly shows gets one sub-class; the first in the order Information, Object, Plot, Mood & Imagery, Person, Scene is the primary, the rest are secondary. Traits are sound, constraints and clarity.")}</div>
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-6 items-start">
          <Sunburst testId="tx2-sunburst" selected={node} onPick={pick} data={sun2} height={620} minAngle={14} />
          <GroupBars groups={groups} selected={node} onPick={pick} testId="tx2-bars" rowId={(id) => `tx2-bar-${id.replace("tx2_", "")}`} />
        </div>
        <div className="text-[11.5px] faint mt-2">{tr("Bars: solid = primary tags, light = also tagged as secondary. Sector size = requirements that mention the sub-class (primary + secondary).")}</div>
        <div className="mt-3 pt-3 border-t hair flex flex-wrap items-center gap-3" data-demo-target="subclass-filters" data-testid="tx2-filters">
          <label className="inline-flex items-center gap-2 text-[12.5px] whitespace-nowrap">{tr("Filter by trait")}
            <select className="select w-auto" value={trait} data-testid="tx2-trait-filter" aria-label={tr("Filter by trait")} onChange={(e) => setQuery({ trait: e.target.value || null, case: null })}>
              <option value="">{tr("All traits")}</option>
              {traitDims.map((d) => <optgroup key={d} label={dimLabel(d)}>{t.traits.filter((x: any) => x.dimension === d).map((x: any) => <option key={x.tag} value={x.tag}>{zh() ? x.name_zh : x.code} ({x.count})</option>)}</optgroup>)}
            </select>
          </label>
          <label className="text-[12.5px] inline-flex items-center gap-1"><input type="checkbox" checked={status === "needs_review"} onChange={(e) => setQuery({ tagstatus: e.target.checked ? "needs_review" : null })} data-testid="tx2-only-review" />{tr("Only tags that need review")}</label>
        </div>
      </Card>
      {(picked || pickedDim) && (
        <Card className="mt-3" attrs={{ "data-demo-target": "subclass-spec" }}
          title={<span>{pickedDim ? (zh() ? pickedDim.name_zh : pickedDim.name) : nodeName(picked)} <span className="tag mono">{(pickedDim || picked).id}</span>
            {pickedParent && <span className="faint text-[12px] ml-2">{tr("Dimension")}: {zh() ? pickedParent.name_zh : pickedParent.name}</span>}</span>}
          sub={pickedDim ? (zh() ? pickedDim.name : pickedDim.name_zh) : (zh() ? picked.name : picked.name_zh)}>
          {pickedDim ? (
            <div data-testid="tx2-dim-spec">
              <div className="text-[13px] mb-2" data-testid="tx2-definition">{zh() ? pickedDim.definition_zh : pickedDim.definition}</div>
              <div className="text-[12.5px] mb-1"><span className="faint">{tr("Check")}: </span>{zh() ? pickedDim.check_zh : pickedDim.check}</div>
              <div className="text-[12.5px]"><span className="faint">{tr("Decision order")}: </span>#{pickedDim.order} · {tr("Sub-classes")}: {t.leaves.filter((l: any) => l.dim === pickedDim.code).map((l: any) => nodeName(l)).join(zh() ? "、" : ", ")}</div>
            </div>
          ) : (
            <>
              <div className="text-[13px] mb-2" data-testid="tx2-definition">{zh() && picked.definition_zh ? picked.definition_zh : picked.definition}</div>
              <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
                <div><div className="text-[12px] faint mb-1">{tr("Boundary rules")}</div><ul className="list-disc pl-4 text-[12.5px] space-y-1" data-testid="tx2-boundary">{(zh() && picked.boundary_zh ? picked.boundary_zh : picked.boundary).map((b: string, i: number) => <li key={i}>{b}</li>)}</ul></div>
                <div><div className="text-[12px] faint mb-1">{tr("Verbatim examples")}</div><ul className="list-disc pl-4 text-[12.5px] space-y-1">{picked.examples.map((b: string, i: number) => <li key={i}>{b}</li>)}</ul></div>
              </div>
            </>
          )}
        </Card>
      )}
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] gap-3 items-start mt-3">
        <Card attrs={{ "data-demo-target": "subclass-cases" }} title={tr("Real cases")} sub={<span className="whitespace-nowrap">{tr("{n} requirements", { n: cases.data?.count ?? 0 })}</span>} pad={false}>
          {!cases.data ? <Loading /> : !cases.data.count ? <Empty>{tr("No requirement matches these filters.")}</Empty> : (
            <div className="overflow-auto scroll-thin" style={{ maxHeight: 560 }} data-testid="tx2-cases">
              {cases.data.cases.map((c: any) => (
                <button key={c.requirement_id} data-testid={`tx2-case-${c.requirement_id}`} onClick={() => setQuery({ case: c.requirement_id })}
                  className="w-full text-left px-4 py-2 border-b hair hover:bg-[var(--panel-2)]" style={rid === c.requirement_id ? { background: "var(--accent-soft)" } : undefined}>
                  <div className="text-[13px] break-words" style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }} title={c.hidden ? "" : c.text}>{c.hidden ? tr("🔒 hidden") : c.text}</div>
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

const DIM_LABEL: Record<string, [string, string]> = { audio: ["音频", "Sound"], constraint: ["约束", "Constraints"], clarity: ["清晰度", "Clarity"] };
const dimLabel = (d: string) => (DIM_LABEL[d] ? DIM_LABEL[d][zh() ? 0 : 1] : d);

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
  const [val, setVal] = useState<Tax2Value | null>(null);
  const [who, setWho] = useState("");
  const [err, setErr] = useState<Error>();
  if (error) return <Card><ErrorBox error={error} /></Card>;
  if (!c) return <Card><Loading /></Card>;
  const leaves: any[] = tree.data?.leaves || [];
  async function save() {
    setErr(undefined);
    try { await api(`/taxonomy/cases/${rid}/tag`, { method: "PUT", body: { primary: val?.primary, secondary: val?.secondary || [], traits: val?.traits, reviewer: who, note: "corrected in the case view" } }); setEdit(false); reload(); }
    catch (e: any) { setErr(e); }
  }
  return (
    <Card title={tr("Case chain")} sub={<span className="mono">{c.requirement_id}</span>} attrs={{ "data-testid": "case-chain", "data-demo-target": "case-chain" }}>
      <Step n={1} title={tr("Requirement (original text)")} testId="chain-text">
        <div className="text-[13.5px]">{c.hidden ? tr("🔒 hidden") : <Clamp text={c.text} lines={4} testId="chain-text-body" />}</div>
        <div className="mt-1 flex items-center gap-2"><Origin o={c.origin} /><span className="faint text-[12px]">{c.language}</span></div>
      </Step>
      <Step n={2} title={tr("Sub-class tags (primary / secondary)")} testId="chain-tags">
        <TagChips tag={c.tag} testId="chain-tag-chips" />
        {dimsFound(c.tag) && <div className="text-[12px] muted mt-1.5" data-testid="chain-tag-dims">{tr("Dimensions found: {d}.", { d: dimsFound(c.tag) })}</div>}
        <div className="flex flex-wrap gap-1 mt-2">{c.tag.traits.map((x: string) => <span key={x} className="tag">{traitName(x, tree.data?.traits)}</span>)}</div>
        <div className="text-[12px] faint mt-2" data-testid="chain-tag-basis">{c.tag.source === "human" ? `${tr("Confirmed by")} ${c.tag.reviewer}` : <BasisText ai={ruleBasis(c, leaves)} />}</div>
        <button className="btn btn-sm mt-2" data-testid="chain-fix-tag" onClick={() => { setEdit(!edit); setVal({ primary: c.tag.primary.id, secondary: c.tag.secondary.map((x: any) => x.id), traits: c.tag.traits }); }}>{tr("Correct the tags")}</button>
        {edit && val && tree.data && (
          <div className="mt-2 rounded-lg border hair p-3 space-y-2" data-testid="chain-fix-form">
            <Tax2Editor value={val} onChange={setVal} leaves={leaves} traits={tree.data.traits} spec={tree.data} />
            <div className="flex flex-wrap items-center gap-2">
              <input className="input w-32" placeholder={tr("Reviewer")} value={who} onChange={(e) => setWho(e.target.value)} />
              <button className="btn btn-sm btn-primary" disabled={!who.trim()} onClick={save}>{tr("Save")}</button>
              {err && <span className="text-[12px]" style={{ color: "var(--bad)" }}>{err.message}</span>}
            </div>
          </div>
        )}
      </Step>
      <Step n={3} title={tr("Derived tasks")} testId="chain-tasks">
        {!c.tasks.length ? <div className="faint text-[12.5px]">{tr("No task derived yet.")}</div> : c.tasks.map((t: any) => (
          <div key={t.id} className="text-[12.5px] flex flex-wrap items-center gap-2 mb-1">
            {t.hidden ? <span>{tr("🔒 hidden")}</span> : <Link className="underline" href={`/tasks/?id=${t.id}`}>{t.title}</Link>}
            <span className="tag">{tr(t.difficulty)}</span>{t.split && <span className="tag">{tr(t.split)}</span>}
            <span className="faint">{t.runs} {tr("runs")}{t.latest_score !== null && t.latest_score !== undefined ? ` · ${tr("latest")} ${pct(t.latest_score, 0)}` : ""}</span>
          </div>
        ))}
      </Step>
      <Step n={4} title={tr("Rubric review and verdict basis")} testId="chain-rubric">
        {c.tasks.map((t: any) => (
          <div key={t.id} className="mb-3">
            {t.rubric ? (
              <div className="text-[12.5px] mb-1">
                <Link className="underline" href={`/rubrics/?task=${t.id}`}>{`Rubric v${t.rubric.version}`}</Link> · <span className="tag">{tr(t.rubric.status)}</span>
                {t.rubric.approved_by ? ` · ${tr("approved by")} ${t.rubric.approved_by}` : ""} · {t.rubric.hard} {tr("hard rules")} / {t.rubric.soft} {tr("soft rules")} · <span className="mono faint">{t.rubric.generator}</span>
              </div>
            ) : <div className="faint text-[12.5px]">{tr("No Rubric.")}</div>}
            {t.hidden && <div className="faint text-[12px]">{tr("Criteria are not shown for hidden test samples.")}</div>}
            {t.criteria && (
              <table className="tbl text-[12px]" data-testid="chain-criteria">
                <thead><tr><th>{tr("Code")}</th><th>{tr("Type")}</th><th className="text-right">{tr("Weight")}</th><th>{tr("Check")}</th><th>{tr("Basis in the latest run")}</th></tr></thead>
                <tbody>{t.criteria.map((k: any) => {
                  const b = t.latest_execution?.basis?.find((x: any) => x.code === k.code);
                  return (
                    <tr key={k.code}><td className="mono">{k.code}</td><td className="whitespace-nowrap">{k.type === "hard" ? tr("hard rules") : k.type === "soft" ? tr("soft rules") : tr(k.type)}</td><td className="text-right num">{k.weight}</td>
                      <td className="max-w-[260px]"><Clamp text={k.description} lines={2} /><div className="faint mono text-[11px] break-all">{k.verification}</div></td>
                      <td className="max-w-[260px]">{b ? <><span className="num">{b.score === null || b.score === undefined ? tr("n/a") : b.score}</span> <span className="faint"><Clamp text={String(b.evidence || "")} lines={2} /></span></> : <span className="faint">–</span>}</td></tr>
                  );
                })}</tbody>
              </table>
            )}
            {t.latest_execution && <div className="text-[12px] mt-1">{tr("Latest verdict")}: <b>{t.latest_execution.success ? tr("pass") : tr("fail")}</b> · {pct(t.latest_execution.weighted_score, 0)}{t.latest_execution.failure_category ? ` · ${tr(t.latest_execution.failure_category)}` : ""} · {t.latest_execution.human_verified ? tr("human verified") : tr("AI annotation")}
              {" "}<Link className="underline" href={`/executions/?id=${t.latest_execution.id}`}>{tr("Open run")}</Link></div>}
          </div>
        ))}
      </Step>
    </Card>
  );
}

/** The rule's result of a case as the shape BasisText reads: primary, the two runner-ups by name, confidence, review flag. */
function ruleBasis(c: any, leaves: any[]) {
  const used = new Set([c.tag.primary.code, ...c.tag.secondary.map((x: any) => x.code)]);
  const ranked = Object.entries<number>(c.scores || {}).filter(([k]) => !used.has(k)).sort((a, b) => b[1] - a[1])
    .map(([k]) => leaves.find((l) => l.code === k)).filter(Boolean);
  const alts = [...ranked.filter((l: any) => l.dim === c.tag.primary.dim), ...ranked.filter((l: any) => l.dim !== c.tag.primary.dim)].slice(0, 2);
  return { primary: c.tag.primary, secondary: c.tag.secondary, alternatives: alts, confidence: c.tag.confidence, needs_review: c.tag.status === "needs_review" };
}
