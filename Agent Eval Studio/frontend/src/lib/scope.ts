"use client";
/* One first-level filter for trends and comparisons (2026-12-08 IA restructure), shared by Overview, Benchmarks and
   Model evaluation through ?scope=. It replaces the release-focus, legacy, subset-tab, mock and real/mock switches.
   Each choice is one task set, so a chart never joins runs over different task sets. */
import { setQuery, useQuery } from "./api";

export type Scope = "core14" | "full" | "history" | "mock" | "all";
export const SCOPES: [Scope, string, string][] = [
  ["core14", "Core-14 standard set", "14 fixed Release v1 tasks for quick, comparable regression runs"],
  ["full", "Full 54 tasks", "Every Release v1 task, including the hidden test split"],
  ["history", "History (V4 cases)", "The 18 V4 workflow cases the earlier releases were scored on"],
  ["mock", "Simulated data", "The deterministic simulator: demo data, never evidence about the real agent"],
  ["all", "All runs", "Every finished run, any task set"],
];

const real = (x: any) => x.series ? x.series !== "mock"
  : Object.keys(x?.execution_source_summary?.sources || {}).some((s) => ["live_workflow", "live_full", "imported_report"].includes(s));

/** Does a trend point (Overview) or a run (Benchmarks list) belong to this scope? */
export function inScope(x: any, scope: Scope, releaseId?: string | null): boolean {
  const group = String(x.group || x.dataset_version_id || "");
  switch (scope) {
    case "core14": return real(x) && group.endsWith("|core-14");
    case "full": return real(x) && !!releaseId && group === releaseId;
    case "history": return real(x) && (x.legacy || x.dataset_tier === "regression") && !group.includes("|");
    case "mock": return !real(x);
    default: return true;
  }
}

/** The scope in the URL, else the first one with data (Core-14 when it exists), else "all". */
export function useScope(items: any[], releaseId?: string | null): [Scope, (s: Scope) => void, Scope[]] {
  const q = useQuery();
  const avail = SCOPES.map(([k]) => k).filter((k) => k === "all" || items.some((x) => inScope(x, k, releaseId)));
  const asked = q.get("scope") as Scope | null;
  const scope: Scope = asked && SCOPES.some(([k]) => k === asked) ? asked : (avail[0] ?? "all");
  return [scope, (s: Scope) => setQuery({ scope: s }, true), avail];
}
