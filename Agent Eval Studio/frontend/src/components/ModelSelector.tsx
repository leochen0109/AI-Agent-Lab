"use client";
/* Explicit model selection (spec v5.3 E53-2, catalog 2026-12-07). Options come from /api/models/catalog grouped by tier
   with SOTA badges, plus a custom name. A change is saved to /api/models at once (model names only); nothing is ever
   chosen or swapped silently. "Test" sends one 1-token call to that exact model. For the text judge the selector warns
   when the judge equals the system-under-test model (independence) and when it differs from the default (the judge
   version changes, so runs scored before are not directly comparable).
   2026-12-08 cleanup: the list opens with the four purpose-picked models and their role tags ("primary" from the
   catalog); the full tiered catalog is tucked behind "More models…", and a custom name can still be typed. */
import React, { useEffect, useState } from "react";
import { api, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";

const ROLE_LABEL: Record<string, string> = {
  llm_model: "Parser model", text_judge_model: "Text judge model", vlm_model: "Vision judge model", improver_model: "Improver model",
};

type Variant = "inline" | "compact" | "field";

export function ModelSelector({ role, onChange, compact = false, variant }: { role: string; onChange?: (model: string) => void; compact?: boolean; variant?: Variant }) {
  const tr = useT();
  const v: Variant = variant ?? (compact ? "compact" : "inline");
  const m = useApi<any>("/models");
  const cat = useApi<any>(`/models/catalog?role=${role}`);
  const [custom, setCustom] = useState(false);
  const [more, setMore] = useState(false);
  const [draft, setDraft] = useState("");
  const [err, setErr] = useState<string>();
  const [probe, setProbe] = useState<any>();
  const [probing, setProbing] = useState(false);
  const active: string | undefined = m.data?.active?.[role];
  useEffect(() => { if (active) onChange?.(active); setProbe(undefined); }, [active]); // eslint-disable-line
  async function save(name: string | null) {
    setErr(undefined);
    try { m.setData(await api("/models", { body: { [role]: name } })); setCustom(false); }
    catch (e: any) { setErr(e.message); }
  }
  async function test() {
    if (!active) return;
    setProbing(true); setProbe(undefined);
    try { setProbe(await api("/models/probe", { body: { model: active } })); } catch (e: any) { setProbe({ ok: false, error: e.message }); }
    finally { setProbing(false); }
  }
  if (!m.data) return <span className="faint text-[12px]">{tr("Loading")}…</span>;
  const source = m.data.source?.[role];
  const groups: any[] = cat.data?.groups || [{ tier: "presets", label: "Presets", models: (m.data.presets || []).map((id: string) => ({ id })) }];
  const primary: any[] = cat.data?.primary || [];
  const primaryIds = new Set<string>(primary.map((x: any) => x.id));
  const showAll = more || !primary.length;                  // no primary list (old server): the full catalog as before
  const listed = new Set<string>([...primaryIds, ...(showAll ? groups.flatMap((g) => g.models.map((x: any) => x.id)) : [])]);
  const sut: string | undefined = m.data.sut_model;
  const isJudge = role === "text_judge_model";
  const sameAsSut = isJudge && !!sut && active === sut;
  const offDefault = isJudge && source === "selected" && active !== m.data.defaults?.[role];

  const pill = (
    <span className="pill text-[10.5px]" data-testid={`model-source-${role}`} title={tr(source === "selected" ? "Chosen explicitly; saved on the server" : "The .env default; nothing chosen yet")}
      style={source === "selected" ? { color: "var(--accent)", background: "var(--accent-soft)" } : { color: "var(--ink-2)", background: "var(--panel-2)" }}>
      {tr(source === "selected" ? "selected" : "default")}</span>
  );
  const picker = custom ? (
    <span className="inline-flex items-center gap-1">
      <input className="input w-[170px] text-[12.5px]" value={draft} placeholder={tr("model name")} aria-label={tr(ROLE_LABEL[role] || role)}
        onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && draft.trim()) save(draft.trim()); }} />
      <button className="btn btn-sm" disabled={!draft.trim()} onClick={() => save(draft.trim())}>{tr("Use")}</button>
      <button className="btn btn-sm btn-ghost" onClick={() => setCustom(false)}>✕</button>
    </span>
  ) : (
    <select className={`select text-[12.5px] ${v === "field" ? "min-w-0 flex-1 basis-[150px]" : "w-auto min-w-[190px]"}`} value={active} aria-label={tr(ROLE_LABEL[role] || role)} data-testid={`model-picker-${role}`}
      onChange={(e) => {
        const val = e.target.value;
        if (val === "__custom") { setDraft(""); setCustom(true); }
        else if (val === "__more" || val === "__less") setMore(val === "__more");   // only expands the list, saves nothing
        else save(val);
      }}>
      {primary.length > 0 && (
        <optgroup label={tr("Recommended")} data-testid={`model-primary-${role}`}>
          {primary.map((x: any) => <option key={`primary:${x.id}`} value={x.id}>
            {x.id}  · {tr(x.tag)}{x.live === false ? `  · ${tr("not listed live")}` : ""}</option>)}
        </optgroup>
      )}
      {active && !listed.has(active) && <optgroup label={tr("Current")}><option value={active}>{active}</option></optgroup>}
      {showAll && groups.map((g) => {
        const rest = primary.length ? g.models.filter((x: any) => !primaryIds.has(x.id)) : g.models;
        return rest.length > 0 && (
          <optgroup key={g.tier} label={tr(g.label)}>
            {rest.map((x: any) => <option key={`${g.tier}:${x.id}`} value={x.id}>
              {x.id}{x.sota ? `  ★ ${x.sota}` : ""}{x.thinking_only ? `  · ${tr("thinking")}` : ""}{x.live === false ? `  · ${tr("not listed live")}` : ""}</option>)}
          </optgroup>
        );
      })}
      {primary.length > 0 && <option value={more ? "__less" : "__more"}>{tr(more ? "Fewer models" : "More models…")}</option>}
      <option value="__custom">{tr("Custom…")}</option>
    </select>
  );
  const actions = (
    <>
      <button className="btn btn-sm btn-ghost text-[11.5px]" onClick={test} disabled={probing || !active} data-testid={`model-probe-${role}`}
        title={tr("One 1-token call to this exact model")}>{probing ? "…" : tr("Test")}</button>
      {source === "selected" && <button className="btn btn-sm btn-ghost text-[11.5px]" onClick={() => save(null)} title={tr("Back to the .env default")}>{tr("Reset")}</button>}
    </>
  );
  const notes = (
    <>
      {probe && <span className="text-[11.5px]" data-testid={`model-probe-result-${role}`} style={{ color: probe.ok ? "var(--good)" : "var(--warn)" }}>
        {probe.ok ? tr("answers · {ms} ms", { ms: probe.latency_ms }) : `${tr("no answer")}${probe.status ? ` (HTTP ${probe.status})` : ""}: ${probe.error || ""}`}</span>}
      {sameAsSut && <span className="text-[11.5px]" data-testid="judge-independence-warning" style={{ color: "var(--warn)" }}>
        ⚠ {tr("The judge is the same model as the agent under test ({m}): its verdicts are not independent.", { m: sut })}</span>}
      {offDefault && !sameAsSut && <span className="text-[11.5px] faint" data-testid="judge-version-note">
        {tr("A different judge model changes the judge version: runs scored with another judge are not directly comparable.")}</span>}
      {err && <span className="text-[11.5px]" style={{ color: "var(--bad)" }}>{err}</span>}
    </>
  );
  if (v === "field") {
    return (
      <div data-testid={`model-select-${role}`}>
        <div className="flex items-center gap-1.5 text-[12px] muted mb-1 h-[18px]">{tr(ROLE_LABEL[role] || role)}{pill}</div>
        <div className="flex flex-wrap items-center gap-1">{picker}<span className="inline-flex shrink-0 items-center gap-1">{actions}</span></div>
        <div className="flex flex-col gap-0.5 mt-1 empty:hidden">{notes}</div>
      </div>
    );
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5" data-testid={`model-select-${role}`}>
      {v === "inline" && <span className="text-[12px] faint">{tr(ROLE_LABEL[role] || role)}</span>}
      {picker}{pill}{actions}{notes}
    </span>
  );
}
