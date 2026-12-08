"use client";
/* The tax-v2 part of the task-sample labeling card (2026-12-08): primary sub-class (grouped dropdown over the 18 leaves), up to two
   secondary sub-classes (two compact dropdowns) and the traits in four aligned rows (subject / sound / constraints / clarity).
   It is one block of the same card as difficulty, keep and ambiguity, so a sample is labeled once. */
import React, { useMemo } from "react";
import { pct } from "@/lib/api";
import { currentLang, useT } from "@/lib/i18n";
import { nodeName } from "@/components/TaxonomyCases";

export type Tax2Value = { primary: string; secondary: string[]; traits: string[] };
const DIM_ZH: Record<string, string> = { subject: "主体", audio: "音频", constraint: "约束", clarity: "清晰度" };
const DIM_EN: Record<string, string> = { subject: "Subject", audio: "Sound", constraint: "Constraints", clarity: "Clarity" };
const DIMS = ["subject", "audio", "constraint", "clarity"];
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

/** The rule's basis in plain words: which rule matched, the runner-ups by name, whether a person should look. No scores, no internal keys. */
export function BasisText({ ai }: { ai: any }) {
  const tr = useT();
  const alts = (ai.alternatives || []).map((n: any) => nodeName(n)).join(zh() ? "、" : ", ");
  return (
    <span data-testid="tax2-ai-reason">
      {tr("Matched the rules of “{p}”, confidence {c}.", { p: nodeName(ai.primary), c: pct(ai.confidence, 0) })}
      {alts ? " " + tr("Runner-up: {a}.", { a: alts }) : ""}
      {ai.needs_review ? " " + tr("The lead is small, please review.") : ""}
    </span>
  );
}

export function AiTags({ ai, traits }: { ai: any; traits: any[] }) {
  const tr = useT();
  return (
    <div data-testid="tax2-ai">
      <div className="flex flex-wrap items-center gap-1">
        <span className="pill" style={{ color: "var(--accent)", background: "var(--accent-soft)" }} title={tr("Primary sub-class")}>{nodeName(ai.primary)}</span>
        {(ai.secondary || []).map((n: any) => <span key={n.id} className="pill" style={{ color: "var(--ink-2)", background: "var(--panel)" }} title={tr("Secondary sub-class")}>+ {nodeName(n)}</span>)}
        {(ai.traits || []).map((x: string) => <span key={x} className="tag">{traitName(x, traits)}</span>)}
      </div>
      <div className="text-[12px] muted mt-1"><BasisText ai={ai} /></div>
    </div>
  );
}

export function Tax2Editor({ value, onChange, leaves, traits, ai }: { value: Tax2Value; onChange: (v: Tax2Value) => void; leaves: any[]; traits: any[]; ai?: any }) {
  const tr = useT();
  const parents = useMemo(() => Array.from(new Set(leaves.map((l) => l.parent))) as string[], [leaves]);
  const sec = (i: number) => value.secondary[i] || "";
  const setSec = (i: number, id: string) => {
    const next = [sec(0), sec(1)];
    next[i] = id;
    onChange({ ...value, secondary: next.filter(Boolean).filter((x, j, a) => a.indexOf(x) === j) });
  };
  const toggle = (tag: string) => onChange({ ...value, traits: value.traits.includes(tag) ? value.traits.filter((x) => x !== tag) : [...value.traits, tag] });
  const aiTraits: string[] = ai?.traits || [];
  const leafOptions = (exclude: string[]) => parents.map((p) => (
    <optgroup key={p} label={tr(p)}>{leaves.filter((l) => l.parent === p && !exclude.includes(l.id)).map((l) => <option key={l.id} value={l.id}>{nodeName(l)}</option>)}</optgroup>
  ));
  return (
    <div className="space-y-3" data-testid="tax2-editor">
      <div className="grid gap-x-3 gap-y-2 items-center" style={{ gridTemplateColumns: "72px minmax(0, 1fr)" }}>
        <div className="text-[12px] muted">{tr("Primary sub-class")}</div>
        <select className="select w-full" value={value.primary} onChange={(e) => onChange({ ...value, primary: e.target.value, secondary: value.secondary.filter((x) => x !== e.target.value) })}
          data-testid="tax2-primary" aria-label={tr("Primary sub-class")}>{leafOptions([])}</select>
        <div className="text-[12px] muted">{tr("Secondary sub-classes")}</div>
        <div className="grid grid-cols-2 gap-2" data-testid="tax2-secondary">
          {[0, 1].map((i) => (
            <select key={i} className="select w-full" value={sec(i)} data-testid={`tax2-secondary-${i + 1}`} aria-label={`${tr("Secondary sub-classes")} ${i + 1}`}
              onChange={(e) => setSec(i, e.target.value)} disabled={i === 1 && !sec(0)}>
              <option value="">{tr("no secondary")}</option>
              {leafOptions([value.primary, sec(1 - i)].filter(Boolean))}
            </select>
          ))}
        </div>
      </div>
      <div data-testid="tax2-traits">
        <div className="text-[12px] muted mb-1">{tr("Traits")}</div>
        <div className="grid gap-x-3 gap-y-1.5" style={{ gridTemplateColumns: "72px minmax(0, 1fr)" }}>
          {DIMS.map((d) => (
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
    </div>
  );
}
