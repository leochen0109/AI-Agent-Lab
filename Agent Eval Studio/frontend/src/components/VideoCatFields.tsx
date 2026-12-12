"use client";
/* The tax-video-v1 part of the task-sample labeling card (V6.3): main leaf (grouped by the 10 domains), up to five other
   leaves and the content form. Replaces the tax-v2 block, so manual labels use the same taxonomy as the data line, the
   rubric and the coverage page. The AI suggestion is the task's stored category (qwen4-max, or the rules). */
import React from "react";
import { pct } from "@/lib/api";
import { useT } from "@/lib/i18n";

export type VcatValue = { main_sub: string; secondary: string[]; form: string };
export type VcatOptions = { domains: { id: string; name: string; leaves: { id: string; name: string }[] }[]; forms: { id: string; name: string }[]; max_secondary: number };

export const vcatOf = (v: any): VcatValue => ({ main_sub: v?.main_sub || "", secondary: (v?.secondary || []).map((x: any) => x.id), form: v?.form || "" });
export const sameVcat = (a: VcatValue, b: VcatValue) =>
  a.main_sub === b.main_sub && a.form === b.form && JSON.stringify([...a.secondary].sort()) === JSON.stringify([...b.secondary].sort());
export const vcatName = (v: any) => (v?.main_sub ? `${v.main_dim_zh}·${v.main_sub_zh}` : "信息不足");

const SOURCE: Record<string, string> = { model: "qwen4-max", rule: "Rules", human: "Person" };

export function AiCat({ ai }: { ai: any }) {
  const tr = useT();
  return (
    <div data-testid="vcat-ai">
      <div className="flex flex-wrap items-center gap-1">
        <span className="pill" style={{ color: "var(--accent)", background: "var(--accent-soft)" }} title={tr("Main leaf")}>{vcatName(ai)}</span>
        {ai.form_zh && <span className="tag" title={tr("Content form")}>{ai.form_zh}</span>}
        {(ai.secondary || []).map((n: any) => <span key={n.id} className="pill" style={{ color: "var(--ink-2)", background: "var(--panel)" }} title={tr("Other leaves")}>+ {n.name}</span>)}
      </div>
      <div className="text-[12px] muted mt-1" data-testid="vcat-ai-reason">
        {tr("{s} · confidence {c}", { s: tr(SOURCE[ai.source] || ai.source || "Rules"), c: pct(ai.confidence || 0, 0) })}
        {ai.reason ? ` · ${ai.reason}` : ""}
      </div>
    </div>
  );
}

export function VcatEditor({ value, onChange, options, ai }: { value: VcatValue; onChange: (v: VcatValue) => void; options: VcatOptions; ai?: any }) {
  const tr = useT();
  const name = (id: string) => {
    for (const d of options.domains) { const l = d.leaves.find((x) => x.id === id); if (l) return `${d.name}·${l.name}`; }
    return id;
  };
  const leafOptions = (exclude: string[]) => options.domains.map((d) => (
    <optgroup key={d.id} label={d.name}>{d.leaves.filter((l) => !exclude.includes(l.id)).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</optgroup>
  ));
  const aiSec: string[] = (ai?.secondary || []).map((x: any) => x.id);
  const full = value.secondary.length >= options.max_secondary;
  return (
    <div className="space-y-3" data-testid="vcat-editor">
      <div className="grid gap-x-3 gap-y-2 items-center" style={{ gridTemplateColumns: "72px minmax(0, 1fr)" }}>
        <div className="text-[12px] muted">{tr("Main leaf")}</div>
        <select className="select w-full" value={value.main_sub} data-testid="vcat-main" aria-label={tr("Main leaf")}
          onChange={(e) => onChange({ ...value, main_sub: e.target.value, secondary: value.secondary.filter((x) => x !== e.target.value) })}>
          {!value.main_sub && <option value="">{tr("Not enough information")}</option>}
          {leafOptions([])}
        </select>
        <div className="text-[12px] muted">{tr("Content form")}</div>
        <div className="flex flex-wrap gap-1" data-testid="vcat-form">
          {options.forms.map((f) => (
            <button key={f.id} type="button" className={`btn btn-sm ${value.form === f.id ? "btn-primary" : ""}`} data-testid={`vcat-form-${f.id}`}
              onClick={() => onChange({ ...value, form: f.id })}>{f.name}{ai?.form === f.id && <span className="ml-1 text-[10px]" style={{ opacity: .7 }}>AI</span>}</button>
          ))}
        </div>
        <div className="text-[12px] muted self-start pt-1">{tr("Other leaves")}</div>
        <div data-testid="vcat-secondary">
          <div className="flex flex-wrap gap-1 mb-1.5">
            {value.secondary.map((id) => (
              <button key={id} type="button" className="tag" title={tr("Remove")} data-testid={`vcat-sec-${id}`}
                style={{ background: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--accent)" }}
                onClick={() => onChange({ ...value, secondary: value.secondary.filter((x) => x !== id) })}>
                {name(id)}{aiSec.includes(id) && <span className="ml-1 text-[10px]" style={{ opacity: .7 }}>AI</span>} ×
              </button>
            ))}
            {!value.secondary.length && <span className="faint text-[12px]">{tr("none")}</span>}
          </div>
          <select className="select w-full" value="" disabled={full} data-testid="vcat-sec-add" aria-label={tr("Add another leaf")}
            onChange={(e) => e.target.value && onChange({ ...value, secondary: [...value.secondary, e.target.value] })}>
            <option value="">{full ? tr("At most {n} other leaves", { n: options.max_secondary }) : tr("Add another leaf")}</option>
            {leafOptions([value.main_sub, ...value.secondary])}
          </select>
        </div>
      </div>
    </div>
  );
}
