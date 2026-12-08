"use client";
/* Default focus of the UI (2026-12-08 cleanup), from GET /api/focus: the active frozen release, a readable name per
   agent version ("Video Agent v5.2", the exact label and build stay in the tooltip) and what is legacy. Legacy V4 runs,
   datasets and reviews are only hidden by default; ?legacy=1 (the "Legacy V4" toggle on each page) shows them again.
   Display only: nothing is deleted. Fetched once per page load and shared by every component. */
import { useEffect, useState } from "react";
import { api, setQuery, useQuery } from "./api";

export type AgentName = { display: string; subtitle: string; key: string; legacy: boolean };
export type Focus = {
  release: null | { version_id: string; dataset_id: string; name: string; version: number; label: string; status: string;
    sample_count: number; frozen_by: string; frozen_at: number; baseline_run_id: string | null;
    hidden_reviewed?: number; hidden_total?: number };
  names: Record<string, AgentName>;
  legacy: { dataset_ids: string[]; agent_labels: string[]; run_ids?: string[]; open_reviews?: number };
};

let cache: Focus | undefined;
let fetchedAt = 0;
let inflight: Promise<void> | undefined;
const subs = new Set<() => void>();

function load(force = false) {
  if (inflight || (!force && cache && Date.now() - fetchedAt < 30000)) return;
  inflight = api<Focus>("/focus").then((d) => { cache = d; fetchedAt = Date.now(); subs.forEach((f) => f()); })
    .catch(() => {}).finally(() => { inflight = undefined; });
}

export function useFocus(): Focus | undefined {
  const [, bump] = useState(0);
  useEffect(() => {
    const f = () => bump((x) => x + 1);
    subs.add(f);
    load();
    return () => { subs.delete(f); };
  }, []);
  return cache;
}

/** The readable name of an agent version label, or the label itself when there is no better one. */
export const agentName = (f: Focus | undefined, label: string) => f?.names?.[label]?.display || label;
/** Tooltip: the readable name's exact identity (label · build), which is what every score pins. */
export const agentTitle = (f: Focus | undefined, label: string, keyName?: string) => {
  const n = f?.names?.[label];
  return n && n.display !== label ? `${n.subtitle || label}${keyName && !n.subtitle.includes(keyName) ? ` · ${keyName}` : ""}` : keyName;
};

/** ?legacy=1 shows legacy V4 records next to the release in focus. Rows carry their own "legacy" flag from the API,
 *  which is never set without an active release, so this hides nothing on a fresh or seeded database. */
export function useShowLegacy(): [boolean, (on: boolean) => void] {
  const q = useQuery();
  return [q.get("legacy") === "1", (v: boolean) => setQuery({ legacy: v ? "1" : null }, true)];
}
