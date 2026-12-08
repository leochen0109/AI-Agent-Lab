"use client";
/* Media Spot Check card (Data labeling > Shot spot review): real TTS, image and video on 2 or 3 Core-14 tasks.
   The estimate is shown first; nothing starts until the person ticks the confirmation and presses Start. */
import React, { useState } from "react";
import Link from "next/link";
import { api, useApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Card, Empty } from "@/components/ui";

export function MediaSpotCard() {
  const tr = useT();
  const [n, setN] = useState(3);
  const [ok, setOk] = useState(false);
  const [msg, setMsg] = useState("");
  const [noKey, setNoKey] = useState(false);
  const [id, setId] = useState<string | null>(null);
  const est = useApi<any>(`/media-spot/estimate?n=${n}`);
  const list = useApi<any[]>("/media-spot");
  const cur = id || list.data?.[0]?.id || null;
  const det = useApi<any>(cur ? `/media-spot/${cur}` : null, (d) => (d && (d.status === "running" || d.status === "pending") ? 2000 : false));
  const e = est.data;
  const d = det.data;
  const start = async () => {
    setMsg(""); setNoKey(false);
    try {
      const r = await api<any>("/media-spot", { body: { n, confirm_real: true, confirm_cny: e.cny } });
      setId(r.id); setOk(false); list.reload();
    } catch (x: any) { if (x.detail?.code === "no_key") setNoKey(true); else setMsg(x.message); }
  };
  const act = async (what: "cancel" | "retry") => {
    setMsg("");
    try { await api(`/media-spot/${cur}/${what}`, { body: what === "retry" ? { confirm_real: true, confirm_cny: e?.cny ?? 0 } : {} }); det.reload(); }
    catch (x: any) { setMsg(x.message); }
  };
  const running = d && (d.status === "running" || d.status === "pending");
  return (
    <Card title={tr("Media spot check")} sub={tr("Real TTS, images and video on 2 or 3 Core-14 tasks, then rule and Omni checks. Costs real money: you see the estimate first.")}>
      <div data-testid="media-spot" className="space-y-3 text-[12.5px]">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1">{tr("Tasks")}
            <select className="select w-auto" value={n} onChange={(x) => { setN(Number(x.target.value)); setOk(false); }} data-testid="media-spot-n">
              {[2, 3].map((k) => <option key={k} value={k}>{k}</option>)}
            </select></label>
          {e && <span data-testid="media-spot-estimate" className="mono">≈ ¥{e.cny} (≈ ${e.usd}) · {tr("each task stops at ¥{n}", { n: e.cap_cny_per_task })} · ~{e.minutes} min</span>}
        </div>
        <label className="flex items-center gap-2"><input type="checkbox" checked={ok} onChange={(x) => setOk(x.target.checked)} data-testid="media-spot-confirm" />
          {tr("I understand this spends real money on the Bailian (DashScope) account")}</label>
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={!ok || !e || !!running} onClick={start} data-testid="media-spot-start">{tr("Start (real media)")}</button>
          {running && <button className="btn" onClick={() => act("cancel")} data-testid="media-spot-cancel">{tr("Cancel")}</button>}
          {d && d.status === "failed" && <button className="btn" disabled={!ok} onClick={() => act("retry")} data-testid="media-spot-retry">{tr("Retry unfinished")}</button>}
        </div>
        {noKey && <div className="warn text-[12px]" data-testid="media-spot-nokey">{tr("No Bailian (DashScope) API key is configured on this computer, so a live evaluation cannot start.")} <Link className="underline" href="/settings/">{tr("Open Settings")}</Link></div>}
        {msg && <div className="text-[12px]" style={{ color: "var(--bad)" }}>{msg}</div>}
        {d ? (
          <div data-testid="media-spot-result">
            <div className="flex items-center gap-2"><span className="tag">{d.status}</span><span className="num">{d.progress.done}/{d.progress.total}</span>
              {d.hard_flags > 0 && <span className="tag" style={{ color: "var(--bad)" }}>{tr("{n} to review", { n: d.hard_flags })}</span>}</div>
            {d.queue.length ? (
              <ul className="mt-2 space-y-1" data-testid="media-spot-queue">
                {d.queue.map((f: any, i: number) => (
                  <li key={i} className="rounded-md px-2 py-1.5" style={{ background: "var(--panel-2)" }}>
                    <span className="mono mr-2">{f.shot}</span><span className="tag mr-2">{f.kind}</span>{f.message}
                  </li>))}
              </ul>
            ) : d.status === "done" ? <Empty>{tr("No shot was flagged.")}</Empty> : null}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
