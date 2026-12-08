"use client";
/* Standard Rollout export: executions as JSONL trajectories, tasks as task.toml 1.4 packages.
   Hidden test samples and secrets are removed on the server; the message says how many hidden ones were left out. */
import React, { useState } from "react";
import { API } from "@/lib/api";
import { useT } from "@/lib/i18n";

async function download(url: string, fallback: string, countHeader: string): Promise<{ n: number; hidden: number }> {
  const r = await fetch(API + url, { cache: "no-store" });
  if (!r.ok) {
    let m = r.statusText;
    try { m = (await r.json()).detail || m; } catch { /* keep status text */ }
    throw new Error(typeof m === "string" ? m : JSON.stringify(m));
  }
  const blob = await r.blob();
  const cd = r.headers.get("Content-Disposition") || "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] || fallback;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  return { n: Number(r.headers.get(countHeader) || 0), hidden: Number(r.headers.get("X-Hidden-Excluded") || 0) };
}

const qs = (o: Record<string, string | undefined | false>) =>
  Object.entries(o).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");

export function RolloutExportButton({ datasetVersionId, runId, subset, className = "btn btn-sm", testId = "rollout-export" }:
  { datasetVersionId?: string; runId?: string; subset?: string; className?: string; testId?: string }) {
  const tr = useT();
  const [real, setReal] = useState(false);
  const [passed, setPassed] = useState(false);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true); setMsg("");
    try {
      const url = "/api/rollouts/export?" + qs({ dataset_version_id: datasetVersionId, run_id: runId, subset, only_real: real && "true", passed_only: passed && "true" });
      const r = await download(url, "rollouts.jsonl", "X-Rollout-Count");
      setMsg(tr("{n} rollouts exported", { n: r.n }) + (r.hidden ? ` · ${tr("{n} hidden samples left out", { n: r.hidden })}` : ""));
    } catch (x: any) { setMsg(x.message); } finally { setBusy(false); }
  };
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <label className="text-[12px] inline-flex items-center gap-1"><input type="checkbox" checked={real} onChange={(e) => setReal(e.target.checked)} data-testid={`${testId}-real`} />{tr("Real runs only")}</label>
      <label className="text-[12px] inline-flex items-center gap-1"><input type="checkbox" checked={passed} onChange={(e) => setPassed(e.target.checked)} data-testid={`${testId}-passed`} />{tr("Passed only")}</label>
      <button className={className} disabled={busy} onClick={go} data-testid={testId} title={tr("Trajectory, reward and metadata, one JSON line per run. Secrets and hidden samples are removed.")}>⇩ {tr("Export Rollout (JSONL)")}</button>
      {msg && <span className="text-[12px] faint" data-testid={`${testId}-msg`}>{msg}</span>}
    </span>
  );
}

export function TaskPackageButton({ datasetVersionId, className = "btn btn-sm", testId = "taskpkg-export" }: { datasetVersionId?: string; className?: string; testId?: string }) {
  const tr = useT();
  const [subset, setSubset] = useState("core-14");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true); setMsg("");
    try {
      const url = "/api/task-packages/export?" + qs({ subset: subset === "all" ? "" : subset, dataset_version_id: subset === "all" ? datasetVersionId : "" });
      const r = await download(url, "task_packages.zip", "X-Task-Count");
      setMsg(tr("{n} task packages exported", { n: r.n }) + (r.hidden ? ` · ${tr("{n} hidden samples left out", { n: r.hidden })}` : ""));
    } catch (x: any) { setMsg(x.message); } finally { setBusy(false); }
  };
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <select className="select w-auto" value={subset} onChange={(e) => setSubset(e.target.value)} data-testid={`${testId}-subset`}>
        <option value="core-14">Core-14</option><option value="core-5">Core-5</option>{datasetVersionId && <option value="all">{tr("This version")}</option>}
      </select>
      <button className={className} disabled={busy} onClick={go} data-testid={testId} title={tr("task.toml (schema 1.4), instruction.md, environment/data, tools.json and tests/ per task, as a ZIP")}>⇩ {tr("Export task packages (ZIP)")}</button>
      {msg && <span className="text-[12px] faint" data-testid={`${testId}-msg`}>{msg}</span>}
    </span>
  );
}
