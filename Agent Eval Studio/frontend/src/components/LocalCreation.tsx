"use client";
/* Local creations: projects made directly in the Video Agent web page. One button pulls them in ($0: files and rules);
   what is wrong with them lands in Failure analysis, the stage labeling queue and the list below. They are tagged
   "local creation" and never counted in Core-14 figures. */
import React, { useState } from "react";
import Link from "next/link";
import { api, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Card, Empty } from "@/components/ui";

const STATE: Record<string, string> = { new: "New", changed: "Changed", synced: "Synced", empty: "Empty" };

export function LocalSyncButton({ className = "btn btn-sm", onDone }: { className?: string; onDone?: () => void }) {
  const tr = useT();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const go = async () => {
    setBusy(true); setMsg("");
    try {
      const r = await api<any>("/local-creations/sync", { body: {} });
      setMsg(tr("{c} new, {r} refreshed, {u} unchanged", { c: r.created, r: r.refreshed, u: r.unchanged }) + (r.error ? ` · ${r.error} ${tr("failed")}` : ""));
      onDone?.();
    } catch (x: any) { setMsg(x.message); } finally { setBusy(false); }
  };
  return (
    <span className="inline-flex items-center gap-2">
      <button className={className} disabled={busy} onClick={go} data-testid="local-sync" title={tr("Import the projects made in the Video Agent page (no cost)")}>⇣ {tr("Sync local Video Agent projects")}</button>
      {msg && <span className="text-[12px] faint" data-testid="local-sync-msg">{msg}</span>}
    </span>
  );
}

export function LocalCreationCard() {
  const tr = useT();
  const list = useApi<any>("/local-creations");
  const queue = useApi<any>("/local-creations/queue");
  const d = list.data;
  const reload = () => { list.reload(); queue.reload(); };
  const items: any[] = queue.data?.items || [];
  return (
    <Card title={tr("Local creations")} sub={tr("Projects made directly in the Video Agent page. Tagged local creation, never counted in Core-14 scores; their problems go to Failure analysis and this queue.")}>
      <div data-testid="local-creations" className="space-y-3 text-[12.5px]">
        <div className="flex flex-wrap items-center gap-3">
          <LocalSyncButton onDone={reload} />
          {d && <span className="faint" data-testid="local-count">{d.projects.length} {tr("projects")} · {d.to_sync} {tr("to sync")}</span>}
        </div>
        {d && !d.exists && <div className="warn text-[12px]">{tr("The Video Agent projects folder was not found")}: <span className="mono">{d.dir}</span></div>}
        {d && d.projects.length ? (
          <ul className="space-y-1" data-testid="local-projects">
            {d.projects.slice(0, 12).map((p: any) => (
              <li key={p.id} className="rounded-md px-2 py-1.5 flex flex-wrap items-center gap-2" style={{ background: "var(--panel-2)" }}>
                <span className="font-semibold">{p.title || p.id}</span>
                <span className="tag">{tr("local creation")}</span>
                <span className="tag">{tr(STATE[p.state] || p.state)}</span>
                <span className="mono">{tr("Voice lines")} {p.voice.text}</span>
                {p.hard_flags > 0 && <span className="tag" style={{ color: "var(--bad)" }}>{tr("{n} to review", { n: p.hard_flags })}</span>}
                {p.qa_warnings > 0 && <span className="faint">{tr("QA warnings")} {p.qa_warnings}</span>}
                <span className="faint">{p.media_mode === "real" ? tr("real media") : tr("mock media")}</span>
                {p.execution_id && <Link className="underline ml-auto" href={`/executions/?id=${p.execution_id}`}>{tr("Open run")}</Link>}
              </li>))}
          </ul>
        ) : d ? <Empty>{tr("No project in the Video Agent folder yet.")}</Empty> : null}
        {items.length > 0 && (
          <div>
            <div className="text-[11px] uppercase tracking-[.06em] font-semibold" style={{ color: "var(--accent)" }}>{tr("Shots to spot-check")}</div>
            <ul className="mt-1 space-y-1" data-testid="local-queue">
              {items.slice(0, 30).map((f: any, i: number) => (
                <li key={i} className="rounded-md px-2 py-1.5" style={{ background: "var(--panel-2)" }}>
                  <span className="mono mr-2">{f.shot || "-"}</span>
                  <span className="tag mr-2" style={f.hard ? { color: "var(--bad)" } : undefined}>{f.code}</span>{f.message}
                  <span className="faint ml-2">{f.title}</span>
                </li>))}
            </ul>
          </div>
        )}
      </div>
    </Card>
  );
}
