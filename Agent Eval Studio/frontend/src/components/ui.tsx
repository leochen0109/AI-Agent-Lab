"use client";
import Link from "next/link";
import React, { useState } from "react";
import { agentColor, fileUrl, fx, pct, setQuery, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { agentName, agentTitle, useFocus } from "@/lib/focus";
import { SCOPES } from "@/lib/scope";

// ------------------------------------------------------------------ origin labels (spec §0.4)
const ORIGIN: Record<string, { label: string; fg: string; bg: string; title: string; stripe?: boolean }> = {
  real: { label: "REAL", fg: "var(--good)", bg: "var(--good-soft)", title: "Real user request or a real agent execution" },
  expert: { label: "EXPERT", fg: "var(--accent)", bg: "var(--accent-soft)", title: "Written by the team" },
  synthetic: { label: "SYNTHETIC", fg: "var(--s7)", bg: "color-mix(in oklab, var(--s7) 13%, transparent)", title: "Generated variant of a seed requirement" },
  edge_case: { label: "EDGE", fg: "var(--warn)", bg: "var(--warn-soft)", title: "Boundary / adversarial case" },
  workflow: { label: "REAL TEXT", fg: "var(--good)", bg: "var(--good-soft)", title: "Real language model, mocked images and video: real evidence for the text stages only", stripe: true },
  mock: { label: "MOCK", fg: "var(--ink-2)", bg: "var(--panel-2)", title: "Simulated by a deterministic mock agent", stripe: true },
  human_verified: { label: "VERIFIED", fg: "var(--s3)", bg: "color-mix(in oklab, var(--s3) 14%, transparent)", title: "Confirmed or corrected by a human reviewer" },
  ai: { label: "AI", fg: "var(--ink-2)", bg: "var(--panel-2)", title: "AI annotation, not yet human verified" },
};

export function Origin({ o }: { o?: string }) {
  const tr = useT();
  const m = ORIGIN[o || ""] || { label: (o || "?").toUpperCase(), fg: "var(--ink-2)", bg: "var(--panel-2)", title: "" };
  return (
    <span title={tr(m.title)} className={`pill ${m.stripe ? "mock-stripe" : ""}`} style={{ color: m.fg, background: m.bg, borderColor: "color-mix(in oklab, currentColor 22%, transparent)" }}>
      {m.label}
    </span>
  );
}

/** An agent version: its readable release name ("Video Agent v5.2"); the exact label and build (WF·c392dc ·
 *  0.1.0+c392dcc7) stay in the tooltip, or under the name with `sub`. The colour still follows the label's family. */
export function Agent({ label, keyName, sub }: { label: string; keyName?: string; sub?: boolean }) {
  const f = useFocus();
  const name = agentName(f, label);
  const title = agentTitle(f, label, keyName);
  return (
    <span className="inline-flex items-center gap-1.5 font-medium" title={title} data-agent-label={label}>
      <span className="dot" style={{ background: agentColor(label) }} />
      {sub && name !== label ? <span className="leading-tight">{name}<span className="block faint mono text-[10.5px] font-normal">{title}</span></span> : name}
    </span>
  );
}

/** The release in focus: name, frozen status and size, e.g. "Release v1 · Frozen · 54 tasks". */
export function ReleasePill() {
  const tr = useT();
  const f = useFocus();
  const r = f?.release;
  if (!r) return null;
  return (
    <span className="pill" data-testid="release-focus" style={{ color: "var(--accent)", background: "var(--accent-soft)" }}
      title={`${r.name} · ${r.version_id}${r.frozen_by ? ` · ${tr("frozen by {f}", { f: r.frozen_by })}` : ""}`}>
      {r.label} · {tr(r.status === "frozen" ? "Frozen" : r.status)} · {tr("{n} tasks", { n: r.sample_count })}</span>
  );
}

/** The "comparison basis" selector: one task set at a time (see lib/scope.ts). */
export function ScopeSelect({ value, onChange, available, testId = "scope-select" }: { value: string; onChange: (s: any) => void; available: string[]; testId?: string }) {
  const tr = useT();
  return (
    <label className="inline-flex items-center gap-2 text-[12.5px]" data-demo-target="scope-select">
      <span className="faint whitespace-nowrap">{tr("Comparison basis")}</span>
      <select className="select w-auto" value={value} data-testid={testId} onChange={(e) => onChange(e.target.value)}>
        {SCOPES.filter(([k]) => available.includes(k) || k === value).map(([k, label, hint]) =>
          <option key={k} value={k} title={tr(hint)}>{tr(label)}</option>)}
      </select>
    </label>
  );
}

/** Sub-pages of one nav item (2026-12-08 IA): e.g. requirements, tasks and the category tree under "Requirements & tasks". */
export function SectionTabs({ items }: { items: [string, string][] }) {
  const tr = useT();
  const [path, setPath] = useState("");
  React.useEffect(() => { setPath(window.location.pathname); }, []);
  return (
    <div className="flex gap-1 mb-3 border-b hair" role="tablist" data-testid="section-tabs">
      {items.map(([href, label]) => {
        const on = path.startsWith(href.replace(/\/$/, ""));
        return <Link key={href} href={href} role="tab" aria-selected={on} className="px-3 h-9 inline-flex items-center text-[13px] -mb-px border-b-2"
          style={on ? { borderColor: "var(--accent)", color: "var(--accent)", fontWeight: 600 } : { borderColor: "transparent", color: "var(--ink-2)" }}>{tr(label)}</Link>;
      })}
    </div>
  );
}
export const TASK_TABS: [string, string][] = [["/requirements/", "Requirements"], ["/tasks/", "Tasks"], ["/taxonomy/", "Category tree"]];

/** "Legacy V4 (n)": shows or hides records outside the release in focus. Nothing is deleted either way. */
export function LegacyToggle({ count, on, set, testId = "legacy-toggle" }: { count: number; on: boolean; set: (on: boolean) => void; testId?: string }) {
  const tr = useT();
  if (!count && !on) return null;
  return (
    <button className={`btn btn-sm ${on ? "btn-primary" : ""}`} data-testid={testId} onClick={() => set(!on)}
      title={tr("Legacy V4 fixtures, imported V4 reports and earlier builds: kept in full, hidden from the default view")}>
      {tr(on ? "Hide legacy V4" : "Legacy V4")} <span className="faint num">{count}</span></button>
  );
}

// ------------------------------------------------------------------ status (icon + label, never colour alone)
const ICON = {
  ok: <path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />,
  bad: <path d="M4.5 4.5l7 7m0-7l-7 7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />,
  warn: <path d="M8 4v5m0 2.6v.1" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />,
  run: <circle cx="8" cy="8" r="5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeDasharray="20 12" />,
  idle: <circle cx="8" cy="8" r="2.5" fill="currentColor" />,
};
export function Icon({ k, size = 14, className = "" }: { k: keyof typeof ICON; size?: number; className?: string }) {
  const tr = useT();
  return <svg width={size} height={size} viewBox="0 0 16 16" className={`inline-block align-[-2px] shrink-0 ${className}`} aria-hidden>{ICON[k]}</svg>;
}

export function Verdict({ success, verdict, small }: { success?: boolean | null; verdict?: string; small?: boolean }) {
  const tr = useT();
  if (success === undefined || success === null) return <span className="pill" style={{ color: "var(--ink-3)", background: "var(--panel-2)" }}>—</span>;
  const nr = verdict === "needs_review";
  const c = success ? { fg: "var(--good)", bg: "var(--good-soft)", t: "PASS", k: "ok" } : nr ? { fg: "var(--warn)", bg: "var(--warn-soft)", t: "REVIEW", k: "warn" } : { fg: "var(--bad)", bg: "var(--bad-soft)", t: "FAIL", k: "bad" };
  return (
    <span className="pill" style={{ color: c.fg, background: c.bg, height: small ? 18 : 20 }}>
      <Icon k={c.k as any} size={11} />
      {tr(c.t)}
    </span>
  );
}

export function Status({ s }: { s: string }) {
  const tr = useT();
  const map: Record<string, [string, string, keyof typeof ICON]> = {
    succeeded: ["var(--good)", "var(--good-soft)", "ok"], done: ["var(--good)", "var(--good-soft)", "ok"], passed: ["var(--good)", "var(--good-soft)", "ok"],
    published: ["var(--accent)", "var(--accent-soft)", "ok"], frozen: ["var(--s7)", "color-mix(in oklab, var(--s7) 13%, transparent)", "ok"],
    verified: ["var(--good)", "var(--good-soft)", "ok"], accepted: ["var(--accent)", "var(--accent-soft)", "ok"], approved: ["var(--good)", "var(--good-soft)", "ok"],
    failed: ["var(--bad)", "var(--bad-soft)", "bad"], error: ["var(--bad)", "var(--bad-soft)", "bad"], rejected: ["var(--bad)", "var(--bad-soft)", "bad"],
    running: ["var(--accent)", "var(--accent-soft)", "run"], pending: ["var(--ink-3)", "var(--panel-2)", "idle"], draft: ["var(--warn)", "var(--warn-soft)", "idle"],
    proposed: ["var(--warn)", "var(--warn-soft)", "idle"], open: ["var(--warn)", "var(--warn-soft)", "warn"], timeout: ["var(--bad)", "var(--bad-soft)", "bad"],
    closed: ["var(--ink-2)", "var(--panel-2)", "ok"],
    cancelled: ["var(--ink-2)", "var(--panel-2)", "bad"], needs_review: ["var(--warn)", "var(--warn-soft)", "warn"],
    confirmed: ["var(--s3)", "color-mix(in oklab, var(--s3) 14%, transparent)", "ok"],
  };
  const [fg, bg, k] = map[s] || ["var(--ink-2)", "var(--panel-2)", "idle"];
  return (
    <span className="pill" style={{ color: fg, background: bg }}>
      <Icon k={k} size={11} className={k === "run" ? "spin" : ""} />
      {tr(s)}
    </span>
  );
}

export function Score({ v, threshold = 0.7, w = 64 }: { v?: number | null; threshold?: number; w?: number }) {
  const tr = useT();
  if (v === undefined || v === null) return <span className="faint">N/A</span>;
  const ok = v >= threshold;
  return (
    <span className="inline-flex items-center gap-2 num">
      <span className="relative h-1.5 rounded-full overflow-hidden" style={{ width: w, background: "var(--line)" }}>
        <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${Math.max(0, Math.min(1, v)) * 100}%`, background: ok ? "var(--good)" : "var(--bad)" }} />
        <span className="absolute inset-y-0" style={{ left: `${threshold * 100}%`, width: 1, background: "var(--ink-3)" }} />
      </span>
      <span className="text-[12.5px]">{fx(v, 2)}</span>
    </span>
  );
}

// ------------------------------------------------------------------ layout bits
export function Card({ title, sub, right, children, className = "", pad = true, attrs }: { title?: React.ReactNode; sub?: React.ReactNode; right?: React.ReactNode; children?: React.ReactNode; className?: string; pad?: boolean; attrs?: Record<string, string> }) {
  const tr = useT();
  return (
    <section className={`card ${className}`} {...attrs}>
      {(title || right) && (
        <div className="card-h">
          <div className="min-w-0">
            {title && <div className="card-t">{title}</div>}
            {sub && <div className="card-s mt-0.5">{sub}</div>}
          </div>
          {right}
        </div>
      )}
      <div className={pad ? "p-4" : ""}>{children}</div>
    </section>
  );
}

/** spec v5.1 UI51-1: semantic heat tint for a stage pass rate (100% good, 70 to 99% warn, below 70% bad, N/A muted). */
export function rateTone(v?: number | null): "good" | "warn" | "bad" | "na" {
  return v == null ? "na" : v >= 0.9999 ? "good" : v >= 0.7 ? "warn" : "bad";
}
export function rateStyle(v?: number | null): React.CSSProperties {
  const t = rateTone(v);
  return t === "na" ? { color: "var(--ink-3)" } : { background: `var(--${t}-soft)`, color: `var(--${t})`, fontWeight: 600 };
}
/** One heat cell: data-tone lets tests and themes read the band without parsing colours. */
export function HeatCell({ v, children, className = "" }: { v?: number | null; children?: React.ReactNode; className?: string }) {
  return <td className={`text-right num heat ${className}`} data-tone={rateTone(v)} style={rateStyle(v)}>{children ?? (v == null ? "–" : `${Math.round(v * 100)}%`)}</td>;
}

export function PageHead({ title, sub, right }: { title: string; sub?: React.ReactNode; right?: React.ReactNode }) {
  const tr = useT();
  return (
    <div className="flex items-end justify-between gap-4 mb-5">
      <div className="min-w-0">
        <h1 className="text-[20px] font-semibold tracking-[-0.015em]">{title}</h1>
        {sub && <div className="muted text-[13px] mt-1">{sub}</div>}
      </div>
      {right && <div className="flex items-center gap-2 flex-wrap justify-end">{right}</div>}
    </div>
  );
}

export function Kpi({ label, value, sub, href, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; href?: string; tone?: "good" | "bad" | "warn" }) {
  const tr = useT();
  const body = (
    <div className="card p-4 h-full transition-colors hover:border-[var(--line-strong)]">
      <div className="text-[12px] muted flex items-center justify-between">
        {label}
        {href && <span className="faint text-[11px]">→</span>}
      </div>
      <div className="text-[26px] font-semibold tracking-[-0.02em] mt-1.5" style={{ color: tone ? `var(--${tone})` : undefined }}>{value}</div>
      {sub && <div className="text-[12px] faint mt-0.5 truncate">{sub}</div>}
    </div>
  );
  return href ? <Link href={href} className="block">{body}</Link> : body;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  const tr = useT();
  return <div className="flex items-center gap-2 faint text-[13px] p-6"><Icon k="run" className="spin" />{tr(label)}…</div>;
}

export function ErrorBox({ error }: { error?: Error }) {
  const tr = useT();
  if (!error) return null;
  return <div className="rounded-lg px-3 py-2 text-[13px] my-2" style={{ background: "var(--bad-soft)", color: "var(--bad)" }}>{error.message}</div>;
}

export function Empty({ children }: { children: React.ReactNode }) {
  const tr = useT();
  return <div className="text-center faint text-[13px] py-10">{children}</div>;
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: [T, React.ReactNode][] }) {
  const tr = useT();
  return (
    <div className="inline-flex p-0.5 rounded-lg border hair" style={{ background: "var(--panel-2)" }}>
      {items.map(([k, l]) => (
        <button key={k} onClick={() => onChange(k)} className="px-3 h-7 rounded-md text-[12.5px] font-medium transition-colors"
          style={value === k ? { background: "var(--panel)", color: "var(--ink)", boxShadow: "var(--shadow)" } : { color: "var(--ink-2)" }}>
          {typeof l === "string" ? tr(l) : l}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  const tr = useT();
  return (
    <label className="block">
      <div className="text-[12px] muted mb-1">{label}</div>
      {children}
      {hint && <div className="text-[11.5px] faint mt-1">{hint}</div>}
    </label>
  );
}

export function KV({ rows }: { rows: [React.ReactNode, React.ReactNode][] }) {
  const tr = useT();
  return (
    <dl className="grid grid-cols-[minmax(90px,max-content)_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {rows.map(([k, v], i) => (
        <React.Fragment key={i}>
          <dt className="faint">{typeof k === "string" ? tr(k) : k}</dt>
          <dd className="min-w-0 break-words">{v ?? <span className="faint">–</span>}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

export function Json({ v, max = 320 }: { v: any; max?: number }) {
  const tr = useT();
  return (
    <pre className="mono text-[11.5px] leading-[1.55] p-3 rounded-lg overflow-auto scroll-thin" style={{ background: "var(--panel-2)", border: "1px solid var(--line)", maxHeight: max }}>
      {JSON.stringify(v, null, 2)}
    </pre>
  );
}

/** Judge versions recorded before they described themselves: say so instead of implying they are comparable. */
export function useJudgeLabel() {
  const tr = useT();
  return (v?: string) => (!v ? "–" : v === "judges-v1" ? tr("judges-v1 (frame sampling not recorded)") : v);
}

export function Video({ artifact, className = "" }: { artifact?: { id: string; width?: number; height?: number; origin?: string; label?: string; access_token?: string }; className?: string }) {
  const tr = useT();
  if (!artifact) return <div className={`rounded-lg grid place-items-center faint text-[12px] aspect-video ${className}`} style={{ background: "var(--panel-2)", border: "1px dashed var(--line-strong)" }}>{tr("No video artifact")}</div>;
  const ar = artifact.width && artifact.height ? `${artifact.width} / ${artifact.height}` : "16 / 9";
  return (
    <div className={`relative rounded-lg overflow-hidden bg-black ${className}`}>
      <video src={fileUrl(artifact.id, artifact.access_token)} controls playsInline preload="metadata" className="w-full max-h-[340px] mx-auto block" style={{ aspectRatio: ar }} />
      <div className="absolute top-2 left-2"><Origin o={artifact.origin} /></div>
    </div>
  );
}

export function Pct({ v }: { v?: number | null }) {
  const tr = useT();
  return <span className="num">{pct(v)}</span>;
}

export function Collapse({ title, children, open: o0 = false }: { title: React.ReactNode; children: React.ReactNode; open?: boolean }) {
  const tr = useT();
  const [o, setO] = useState(o0);
  return (
    <div>
      <button className="text-[12.5px] muted hover:text-[var(--ink)] flex items-center gap-1" onClick={() => setO(!o)}>
        <span style={{ display: "inline-block", transform: o ? "rotate(90deg)" : "none", transition: "transform .12s" }}>▸</span>
        {title}
      </button>
      {o && <div className="mt-2 fade-in">{children}</div>}
    </div>
  );
}

export function Toast({ msg, onDone }: { msg?: string; onDone: () => void }) {
  const tr = useT();
  React.useEffect(() => {
    if (!msg) return;
    const t = setTimeout(onDone, 3200);
    return () => clearTimeout(t);
  }, [msg, onDone]);
  if (!msg) return null;
  return <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-[60] card px-4 py-2.5 text-[13px] fade-in">{msg}</div>;
}

// ------------------------------------------------------------------ spec v3: execution source, evidence role, stages
const SOURCE: Record<string, { label: string; fg: string; bg: string; title: string; stripe?: boolean }> = {
  live_workflow: { label: "WORKFLOW", fg: "var(--good)", bg: "var(--good-soft)", title: "Live agent run: real language model, mocked media. Primary evidence for workflow evaluation" },
  live_full: { label: "REAL", fg: "var(--s7)", bg: "color-mix(in oklab, var(--s7) 13%, transparent)", title: "Live agent run with real external services. Media is still never scored" },
  imported_report: { label: "IMPORTED", fg: "var(--accent)", bg: "var(--accent-soft)", title: "Imported from the agent's own runner report and re-checked by this platform's rules" },
  mock: { label: "MOCK", fg: "var(--ink-2)", bg: "var(--panel-2)", title: "Deterministic offline simulator: demo and tests only, never real evidence", stripe: true },
};

export function Source({ s }: { s?: string }) {
  const tr = useT();
  const m = SOURCE[s || ""];
  if (!m) return null;
  return (
    <span title={tr(m.title)} data-testid="execution-source" className={`pill ${m.stripe ? "mock-stripe" : ""}`} style={{ color: m.fg, background: m.bg, borderColor: "color-mix(in oklab, currentColor 22%, transparent)" }}>
      {m.label}
    </span>
  );
}

export function EvidenceRole({ role }: { role?: string }) {
  const tr = useT();
  if (role === "demo_media_non_scoring") return <span className="tag" data-testid="not-scored" title={tr("Rendered media is demonstration evidence only: it never changes the agent's score")} style={{ color: "var(--ink-3)" }}>{tr("not scored")}</span>;
  if (role === "handoff_deliverable") return <span className="tag" title={tr("Final deliverable: checked for structural integrity only, not for looks")}>{tr("handoff")}</span>;
  return null;
}

const STAGE_TONE: Record<string, [string, string, "ok" | "bad" | "warn" | "idle"]> = {
  pass: ["var(--good)", "var(--good-soft)", "ok"], fail: ["var(--bad)", "var(--bad-soft)", "bad"],
  needs_review: ["var(--warn)", "var(--warn-soft)", "warn"], not_applicable: ["var(--ink-3)", "var(--panel-2)", "idle"],
  not_evaluated: ["var(--ink-3)", "var(--panel-2)", "idle"],
};

/** One chip per workflow stage of the execution's Domain Pack, in workflow order; the first failing stage is ringed. */
export function StageStrip({ d }: { d: any }) {
  const tr = useT();
  if (!d?.stages) return null;
  return (
    <div className="flex flex-wrap gap-1.5" data-testid="stage-strip">
      {d.stages.map((s: any) => {
        const [fg, bg, k] = STAGE_TONE[s.status] || STAGE_TONE.not_evaluated;
        const first = d.first_failing_stage === s.id;
        const rep = s.repair?.status === "provided" ? (s.repair.passed_first_try ? tr("first try") : s.repair.passed_after_repair ? tr("after {n} repair(s)", { n: s.repair.repair_attempts }) : "") : "";
        return (
          <span key={s.id} className="pill" title={`${tr(s.name)}: ${tr(s.status)}${s.hard_issues ? ` · ${s.hard_issues} hard issue(s)` : ""}${rep ? ` · ${rep}` : ""}`}
            style={{ color: fg, background: bg, outline: first ? "2px solid var(--bad)" : undefined, outlineOffset: 1 }}>
            <Icon k={k} size={11} />{tr(s.name)}{rep && <span className="faint text-[10.5px] ml-1">{rep}</span>}
          </span>
        );
      })}
    </div>
  );
}


/** The Domain Pack a list page shows (?domain=, default video_agent): domains never bleed into each other's views. */
export function DomainSelect({ value, testId, extra }: { value: string; testId: string; extra?: Record<string, null> }) {
  const tr = useT();
  const doms = useApi<any[]>("/domains");
  return (
    <select className="select w-auto" data-testid={testId} value={value} aria-label={tr("Domain")}
      onChange={(e) => setQuery({ domain: e.target.value === "video_agent" ? null : e.target.value, ...(extra || {}) }, true)}>
      {(doms.data || [{ id: "video_agent", name: "Video Generation Agent" }]).map((x) => <option key={x.id} value={x.id}>{tr(x.name)}</option>)}
    </select>
  );
}
