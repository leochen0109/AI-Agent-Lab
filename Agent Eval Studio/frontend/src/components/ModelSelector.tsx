"use client";
/* spec v5.3 E53-2: explicit model selection. The dropdown shows the presets plus a custom name; a change is saved to
   /api/models at once (data/runtime_models.json on the server, model names only), so nothing is chosen silently. */
import React, { useEffect, useState } from "react";
import { api, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";

const ROLE_LABEL: Record<string, string> = {
  llm_model: "Parser model", text_judge_model: "Text judge model", vlm_model: "Vision judge model", improver_model: "Improver model",
};

export function ModelSelector({ role, onChange, compact = false }: { role: string; onChange?: (model: string) => void; compact?: boolean }) {
  const tr = useT();
  const m = useApi<any>("/models");
  const [custom, setCustom] = useState(false);
  const [draft, setDraft] = useState("");
  const [err, setErr] = useState<string>();
  const active: string | undefined = m.data?.active?.[role];
  const presets: string[] = m.data?.presets || [];
  useEffect(() => { if (active) onChange?.(active); }, [active]); // eslint-disable-line
  async function save(name: string | null) {
    setErr(undefined);
    try { m.setData(await api("/models", { body: { [role]: name } })); setCustom(false); }
    catch (e: any) { setErr(e.message); }
  }
  if (!m.data) return <span className="faint text-[12px]">{tr("Loading")}…</span>;
  const source = m.data.source?.[role];
  const options = presets.includes(active || "") ? presets : [...presets, active || ""];
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5" data-testid={`model-select-${role}`}>
      {!compact && <span className="text-[12px] faint">{tr(ROLE_LABEL[role] || role)}</span>}
      {custom ? (
        <>
          <input className="input w-[170px] h-8 text-[12.5px]" value={draft} placeholder={tr("model name")} aria-label={tr(ROLE_LABEL[role] || role)}
            onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && draft.trim()) save(draft.trim()); }} />
          <button className="btn btn-sm" disabled={!draft.trim()} onClick={() => save(draft.trim())}>{tr("Use")}</button>
          <button className="btn btn-sm btn-ghost" onClick={() => setCustom(false)}>✕</button>
        </>
      ) : (
        <select className="select w-auto h-8 text-[12.5px]" value={active} aria-label={tr(ROLE_LABEL[role] || role)}
          onChange={(e) => { if (e.target.value === "__custom") { setDraft(""); setCustom(true); } else save(e.target.value); }}>
          {options.map((o) => <option key={o} value={o}>{o}</option>)}
          <option value="__custom">{tr("Custom…")}</option>
        </select>
      )}
      <span className="pill text-[10.5px]" data-testid={`model-source-${role}`} title={tr(source === "selected" ? "Chosen explicitly; saved on the server" : "The .env default; nothing chosen yet")}
        style={source === "selected" ? { color: "var(--accent)", background: "var(--accent-soft)" } : { color: "var(--ink-2)", background: "var(--panel-2)" }}>
        {tr(source === "selected" ? "selected" : "default")}</span>
      {source === "selected" && <button className="btn btn-sm btn-ghost text-[11.5px]" onClick={() => save(null)} title={tr("Back to the .env default")}>{tr("Reset")}</button>}
      {err && <span className="text-[11.5px]" style={{ color: "var(--bad)" }}>{err}</span>}
    </span>
  );
}
