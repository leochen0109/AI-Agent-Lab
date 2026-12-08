"use client";
/* The tax-v2 part of the task-sample labeling card (re-cut 2026-12-09): one row per dimension (Person / Scene / Object / Plot /
   Mood & Imagery / Information), each with ONE sub-class dropdown and a "primary" marker; at most four dimensions per brief.
   Editing requests use a primary dropdown plus up to two secondary ones. Traits are three aligned rows (sound / constraints / clarity).
   It is one block of the same card as difficulty, keep and ambiguity, so a sample is labeled once. */
import React, { useMemo } from "react";
import { pct } from "@/lib/api";
import { currentLang, useT } from "@/lib/i18n";
import { nodeName } from "@/components/TaxonomyCases";

export type Tax2Value = { primary: string; secondary: string[]; traits: string[] };
const DIM_ZH: Record<string, string> = { audio: "音频", constraint: "约束", clarity: "清晰度" };
const DIM_EN: Record<string, string> = { audio: "Sound", constraint: "Constraints", clarity: "Clarity" };
const TRAIT_DIMS = ["audio", "constraint", "clarity"];
const zh = () => currentLang() === "zh";
export const dimName = (d: string) => (zh() ? DIM_ZH[d] : DIM_EN[d]) || d;

/** Display name of a trait tag such as "audio:dialogue" (Chinese name in the Chinese UI, the code otherwise). */
export function traitName(tag: string, traits?: any[]) {
  const x = (traits || []).find((t) => t.tag === tag);
  return x ? (zh() ? x.name_zh : x.code) : tag;
}

export const sameTax2 = (a: Tax2Value, b: Tax2Value) =>
  a.primary === b.primary && JSON.stringify([...a.secondary].sort()) === JSON.stringify([...b.secondary].sort())
  && JSON.stringify([...a.traits].sort()) === JSON.stringify([...b.traits].sort());

/** "Plot (primary), Person, Scene": the dimensions a tag covers, primary first. Empty for an editing request. */
export function dimsFound(tag: any): string {
  const ns = [tag.primary, ...(tag.secondary || [])].filter((n: any) => n?.dim);
  const nm = (n: any) => (zh() ? n.dim_name_zh : n.dim_name) || n.dim;
  return ns.map((n: any, i: number) => (i === 0 ? `${nm(n)}${zh() ? "（主）" : " (primary)"}` : nm(n))).join(zh() ? "、" : ", ");
}

/** The rule's basis in plain words: which rule matched, the runner-ups by name, whether a person should look. No scores, no internal keys. */
export function BasisText({ ai }: { ai: any }) {
  const tr = useT();
  const alts = (ai.alternatives || []).map((n: any) => nodeName(n)).join(zh() ? "、" : ", ");
  return (
    <span data-testid="tax2-ai-reason">
      {dimsFound(ai) ? tr("Dimensions found: {d}.", { d: dimsFound(ai) }) + " " : ""}
      {tr("Matched the rules of “{p}”, confidence {c}.", { p: nodeName(ai.primary), c: pct(ai.confidence, 0) })}
      {alts ? " " + tr("Runner-up: {a}.", { a: alts }) : ""}
      {ai.needs_review ? " " + tr("The lead is small, please review.") : ""}
    </span>
  );
}

/** "Plot · Conflict, Reversal…": the dimension in front of the sub-class name. */
export const withDim = (n: any) => ((zh() ? n?.dim_name_zh : n?.dim_name) ? `${zh() ? n.dim_name_zh : n.dim_name} · ` : "") + nodeName(n);

export function AiTags({ ai, traits }: { ai: any; traits: any[] }) {
  const tr = useT();
  return (
    <div data-testid="tax2-ai">
      <div className="flex flex-wrap items-center gap-1">
        <span className="pill" style={{ color: "var(--accent)", background: "var(--accent-soft)" }} title={tr("Primary sub-class")}>{withDim(ai.primary)}</span>
        {(ai.secondary || []).map((n: any) => <span key={n.id} className="pill" style={{ color: "var(--ink-2)", background: "var(--panel)" }} title={tr("Secondary sub-class")}>+ {withDim(n)}</span>)}
        {(ai.traits || []).map((x: string) => <span key={x} className="tag">{traitName(x, traits)}</span>)}
      </div>
      <div className="text-[12px] muted mt-1"><BasisText ai={ai} /></div>
    </div>
  );
}

const MAX_DIMS = 4;   // one primary and at most three secondary

/** The rules a person follows, in the card itself: the decision order with one check per dimension, then the multi-label rules. */
export function RulesPanel({ spec }: { spec: any }) {
  const tr = useT();
  const dims = [...(spec?.dimensions || [])].sort((a: any, b: any) => a.order - b.order);
  const rules: string[] = (zh() ? spec?.multi_label_rules_zh : spec?.multi_label_rules) || [];
  return (
    <details className="mt-2 text-[12px]" data-testid="tax2-rules">
      <summary className="cursor-pointer muted">{tr("How to decide: dimension order and multi-label rules")}</summary>
      <div className="mt-2 space-y-2">
        <div className="faint">{tr("Go down the list. Every dimension whose check is a clear yes is tagged with ONE sub-class; the first one that says yes is the primary.")}</div>
        <ol className="list-decimal pl-5 space-y-1" data-testid="tax2-order">
          {dims.map((d: any) => <li key={d.code}><b>{zh() ? d.name_zh : d.name}</b>: {zh() ? d.check_zh : d.check}</li>)}
        </ol>
        <ul className="list-disc pl-5 space-y-1" data-testid="tax2-multi-rules">{rules.map((r, i) => <li key={i} className="list-none -ml-5">{r}</li>)}</ul>
      </div>
    </details>
  );
}

export function Tax2Editor({ value, onChange, leaves, traits, spec, ai }: { value: Tax2Value; onChange: (v: Tax2Value) => void; leaves: any[]; traits: any[]; spec: any; ai?: any }) {
  const tr = useT();
  const byId = useMemo(() => Object.fromEntries(leaves.map((l) => [l.id, l])), [leaves]);
  const dims: any[] = useMemo(() => [...(spec?.dimensions || [])].sort((a, b) => a.ui_order - b.ui_order), [spec]);
  const order: string[] = spec?.decision_order || [];
  const edit = !!byId[value.primary] && !byId[value.primary].dim;
  const pick = (dim: string): string => [value.primary, ...value.secondary].find((id) => byId[id]?.dim === dim) || "";
  const chosen = dims.filter((d) => pick(d.code));
  const primaryDim = byId[value.primary]?.dim;
  const commit = (sel: Record<string, string>, prim: string) => {
    const left = order.filter((d) => sel[d]);
    if (!left.length) return;
    const p = left.includes(prim) ? prim : left[0];
    onChange({ ...value, primary: sel[p], secondary: left.filter((d) => d !== p).map((d) => sel[d]) });
  };
  const current = () => Object.fromEntries(dims.map((d) => [d.code, pick(d.code)]).filter(([, v]) => v)) as Record<string, string>;
  const setDim = (dim: string, id: string) => { const sel = current(); if (id) sel[dim] = id; else delete sel[dim]; commit(sel, primaryDim); };
  const setSecEdit = (i: number, id: string) => {
    const cur = [value.secondary[0] || "", value.secondary[1] || ""]; cur[i] = id;
    onChange({ ...value, secondary: cur.filter(Boolean).filter((x, j, a) => a.indexOf(x) === j && x !== value.primary) });
  };
  const toggle = (tag: string) => onChange({ ...value, traits: value.traits.includes(tag) ? value.traits.filter((x) => x !== tag) : [...value.traits, tag] });
  const aiTraits: string[] = ai?.traits || [];
  const editLeaves = leaves.filter((l) => !l.dim);
  const editGroups = Array.from(new Set(editLeaves.map((l) => l.parent))) as string[];
  const editOptions = (exclude: string[]) => editGroups.map((p) => (
    <optgroup key={p} label={tr(p)}>{editLeaves.filter((l) => l.parent === p && !exclude.includes(l.id)).map((l) => <option key={l.id} value={l.id}>{nodeName(l)}</option>)}</optgroup>
  ));
  return (
    <div className="space-y-3" data-testid="tax2-editor">
      {edit ? (
        <div className="grid gap-x-3 gap-y-2 items-center" style={{ gridTemplateColumns: "72px minmax(0, 1fr)" }} data-testid="tax2-edit-rows">
          <div className="text-[12px] muted">{tr("Primary sub-class")}</div>
          <select className="select w-full" value={value.primary} data-testid="tax2-primary" aria-label={tr("Primary sub-class")}
            onChange={(e) => onChange({ ...value, primary: e.target.value, secondary: value.secondary.filter((x) => x !== e.target.value) })}>{editOptions([])}</select>
          <div className="text-[12px] muted">{tr("Secondary sub-classes")}</div>
          <div className="grid grid-cols-2 gap-2">
            {[0, 1].map((i) => (
              <select key={i} className="select w-full" value={value.secondary[i] || ""} data-testid={`tax2-secondary-${i + 1}`} onChange={(e) => setSecEdit(i, e.target.value)} disabled={i === 1 && !value.secondary[0]}>
                <option value="">{tr("no secondary")}</option>{editOptions([value.primary, value.secondary[1 - i] || ""].filter(Boolean))}
              </select>
            ))}
          </div>
        </div>
      ) : (
        <div data-testid="tax2-dim-rows">
          <div className="text-[12px] muted mb-1">{tr("Dimensions and sub-classes")} <span className="faint">· {tr("one sub-class per dimension, up to {n} dimensions, mark the primary", { n: MAX_DIMS })}</span></div>
          <div className="grid gap-x-3 gap-y-1.5 items-center" style={{ gridTemplateColumns: "76px minmax(0, 1fr) 44px" }}>
            {dims.map((d) => {
              const cur = pick(d.code);
              const opts = leaves.filter((l) => l.dim === d.code);
              const full = !cur && chosen.length >= MAX_DIMS;
              return (
                <React.Fragment key={d.code}>
                  <div className="text-[12.5px]" title={zh() ? d.definition_zh : d.definition}>{zh() ? d.name_zh : d.name}</div>
                  <select className="select w-full" value={cur} disabled={full} data-testid={`tax2-dim-${d.code}`} aria-label={zh() ? d.name_zh : d.name}
                    onChange={(e) => setDim(d.code, e.target.value)}>
                    <option value="">{tr("not present")}</option>
                    {opts.map((l) => <option key={l.id} value={l.id}>{nodeName(l)}</option>)}
                  </select>
                  <label className="inline-flex items-center gap-1 text-[12px] justify-end" style={{ opacity: cur ? 1 : 0.35 }}>
                    <input type="radio" name="tax2-primary-dim" disabled={!cur} checked={primaryDim === d.code} data-testid={`tax2-primary-${d.code}`}
                      onChange={() => commit(current(), d.code)} aria-label={tr("Primary") + " " + (zh() ? d.name_zh : d.name)} />{tr("Primary")}
                  </label>
                </React.Fragment>
              );
            })}
          </div>
          <button type="button" className="text-[11.5px] underline faint mt-1.5" data-testid="tax2-to-edit" onClick={() => onChange({ ...value, primary: editLeaves[0]?.id || value.primary, secondary: [] })}>{tr("This is an editing request, not a new film")}</button>
        </div>
      )}
      {edit && <button type="button" className="text-[11.5px] underline faint" data-testid="tax2-to-gen" onClick={() => { const l = leaves.find((x) => x.dim); if (l) onChange({ ...value, primary: l.id, secondary: [] }); }}>{tr("This is a new film brief, not an edit")}</button>}
      <div data-testid="tax2-traits">
        <div className="text-[12px] muted mb-1">{tr("Traits")}</div>
        <div className="grid gap-x-3 gap-y-1.5" style={{ gridTemplateColumns: "76px minmax(0, 1fr)" }}>
          {TRAIT_DIMS.map((d) => (
            <React.Fragment key={d}>
              <div className="text-[12px] faint pt-0.5">{dimName(d)}</div>
              <div className="flex flex-wrap gap-1">
                {traits.filter((x) => x.dimension === d).map((x) => {
                  const on = value.traits.includes(x.tag);
                  return (
                    <button key={x.tag} type="button" data-testid={`tax2-trait-pick-${x.tag}`} aria-pressed={on} title={x.definition} onClick={() => toggle(x.tag)}
                      className="tag" style={on ? { background: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--accent)" } : undefined}>
                      {zh() ? x.name_zh : x.code}{aiTraits.includes(x.tag) && <span className="ml-1 text-[10px]" style={{ opacity: .7 }}>AI</span>}
                    </button>
                  );
                })}
              </div>
            </React.Fragment>
          ))}
        </div>
      </div>
      <RulesPanel spec={spec} />
    </div>
  );
}
