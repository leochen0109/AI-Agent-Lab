"use client";
// V6 Rev 4 (产品优化方案 B1-B4, 2026-12-12): the post-training data line in six Chinese pages.
// Every block reads /api/line/*; real data and demo data are labelled on every row (Spec rule 7).
import MainlineStudio from "./MainlineStudio";

import Link from "next/link";
import React, { useState } from "react";
import { Card, Empty, ErrorBox, Kpi, Loading, PageHead } from "@/components/ui";
import { LocalCreationCard } from "@/components/LocalCreation";
import { API, api, secs, setQuery, useApi, useQuery, when } from "@/lib/api";

// ------------------------------------------------------------------ small parts
export function Chip({ children, tone, title }: { children: React.ReactNode; tone?: "good" | "bad" | "warn" | "accent"; title?: string }) {
  const c = tone ? `var(--${tone})` : "var(--ink-2)";
  const bg = tone ? (tone === "accent" ? "var(--accent-soft)" : `var(--${tone}-soft)`) : "var(--panel-2)";
  return <span className="pill whitespace-nowrap" title={title} style={{ color: c, background: bg }}>{children}</span>;
}

export function Kind({ k }: { k?: string }) {
  if (!k) return null;
  return k === "演示数据" ? <Chip tone="warn" title="模拟数据，只用于演示，不进入正式数据集">演示数据</Chip> : <Chip tone="good">真实数据</Chip>;
}

const VERDICT: Record<string, [string, "good" | "bad" | "warn" | undefined]> = {
  pass: ["通过", "good"], fail: ["不通过", "bad"], uncertain: ["待定", "warn"], needs_review: ["待复核", "warn"],
};
export function V({ v }: { v?: string }) {
  if (!v) return <span className="faint">—</span>;
  const [t, tone] = VERDICT[v] || [v, undefined];
  return <Chip tone={tone}>{t}</Chip>;
}

const LABEL_ST: Record<string, [string, "good" | "bad" | "warn" | undefined]> = {
  pending: ["待标注", undefined], annotated: ["已标注", "accent" as any], needs_review: ["复核中", "warn"], reviewed: ["已完成", "good"],
};
function LabelStatus({ s }: { s?: string }) {
  const [t, tone] = LABEL_ST[s || "pending"] || [s || "待标注", undefined];
  return <Chip tone={tone as any}>{t}</Chip>;
}

function Steps({ items, at, onAt, target }: { items: [string, string][]; at: number; onAt: (i: number) => void; target?: string }) {
  return (
    <div className="card p-3 mb-4 flex items-stretch gap-1.5 overflow-x-auto" data-testid="line-steps" data-demo-target={target}>
      {items.map(([t, s], i) => (
        <React.Fragment key={i}>
          <button onClick={() => onAt(i)} data-testid={`line-step-${i + 1}`} className="flex-1 min-w-[108px] rounded-lg px-2 py-2 text-left transition-colors"
            style={at === i ? { background: "var(--accent-soft)", color: "var(--accent)" } : { background: "var(--panel-2)" }}>
            <div className="text-[13px] font-semibold">{i + 1}. {t}</div><div className="text-[11.5px] faint">{s}</div>
          </button>
          {i < items.length - 1 && <div className="self-center faint">›</div>}
        </React.Fragment>
      ))}
    </div>
  );
}

function shortPrompt(prompt: string) {
  const line = prompt.replace(/\s+/g, " ").trim();
  return line.length > 36 ? line.slice(0, 36) + "…" : line;
}

function SkillTag({ name }: { name: string }) {
  const sk = useApi<any>("/line/skills");
  const it = (sk.data?.skills || []).find((x: any) => x.name === name);
  const [open, setOpen] = useState(false);
  const txt = useApi<any>(open ? `/line/skills/${name}` : null);
  if (!it) return null;
  return (
    <span className="inline-flex items-center gap-1">
      <button className="pill" style={{ background: "var(--accent-soft)", color: "var(--accent)" }} onClick={() => setOpen(!open)} data-testid={`skill-${name}`}>
        Skill · {it.name} · {it.version}
      </button>
      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 grid place-items-center p-6" onClick={() => setOpen(false)}>
          <div className="card max-w-[860px] w-full max-h-[80vh] overflow-auto p-5" onClick={(e) => e.stopPropagation()}>
            <div className="flex justify-between mb-3"><b>{it.path}</b><button className="btn btn-sm" onClick={() => setOpen(false)}>关闭</button></div>
            <div className="flex gap-2 mb-3"><Chip tone="accent">{it.name}</Chip><Chip>{it.version}</Chip></div>
            {txt.error ? <ErrorBox error={txt.error}/> : <div className="text-[13px] whitespace-pre-wrap leading-6 break-words">{txt.data?.text?.replace(/^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/, "").trim() || "加载中…"}</div>}
          </div>
        </div>
      )}
    </span>
  );
}

// ================================================================== 总览
export function OverviewV6() {
  return <MainlineStudio />;
}

// ================================================================== B1 任务与分类
const B1_STEPS: [string, string][] = [["真实需求", "一批真实需求语料"], ["域和叶子", "按视频 Taxonomy 归纳"], ["主叶子和其他叶子", "逐条打标"],
  ["数量和缺口", "各叶子的任务数"], ["派生新任务", "针对缺口，先进草稿"]];

export function B1Flow() {
  // V6.2 T3: the step is in the URL (?step=1..5), so reload, tab switches and the back button keep it
  const q = useQuery();
  const n = Number(q.get("step") || "1");
  const at = Number.isInteger(n) && n >= 1 && n <= 5 ? n - 1 : 0;
  const setAt = (i: number) => setQuery({ step: i === 0 ? null : String(i + 1) }, false);
  return (
    <div data-testid="b1-flow">
      <div className="flex items-center gap-2 mb-3"><SkillTag name="video_taxonomy" /><span className="text-[12px] faint">视频 Taxonomy 采用 3DCodeFactory 的结构：10 个一级域 → 56 个叶子 → 按画面主体多标签打标 → 覆盖度 → 按缺口派生</span></div>
      <Steps items={B1_STEPS} at={at} onAt={setAt} target="b1-steps" />
      {at === 0 && <B1Corpus />}
      {at === 1 && <B1Induce />}
      {at === 2 && <B1Tag />}
      {at === 3 && <B1Coverage onDerive={() => setAt(4)} />}
      {at === 4 && <B1Derive />}
      <div className="flex justify-between mt-4">
        <button className="btn btn-sm" disabled={at === 0} onClick={() => setAt(at - 1)}>上一步</button>
        {at < 4 ? <button className="btn btn-sm btn-primary" onClick={() => setAt(at + 1)} data-testid="b1-next">下一步</button>
          : <Link className="btn btn-sm btn-primary" href="/rubrics/">进入评分标准生成 →</Link>}
      </div>
    </div>
  );
}

function B1Corpus() {
  const c = useApi<any>("/line/b1/corpus");
  if (!c.data) return <Loading label="加载中" />;
  const d = c.data;
  return (
    <Card title={`需求语料 ${d.total} 条`} sub={`真实需求 ${d.real} 条 · 创作需求 ${d.create} 条 · 编辑指令 ${d.edit} 条（不参与分类）`} right={<Kind k={d.data_kind} />}>
      <div className="max-h-[420px] overflow-auto">
        <table className="tbl"><thead><tr><th>来源</th><th>类型</th><th>需求原文</th></tr></thead>
          <tbody>{d.items.map((x: any) => (
            <tr key={x.id} style={x.kind === "edit" ? { opacity: 0.55 } : undefined}>
              <td><Chip tone={x.source === "real" ? "good" : undefined}>{x.source_zh}</Chip></td>
              <td className="text-[12px]">{x.kind === "edit" ? "编辑指令" : "创作需求"}</td>
              <td className="text-[13px]">{x.text}</td></tr>))}</tbody></table>
      </div>
      <div className="text-[12px] faint mt-2">{d.note}</div>
    </Card>
  );
}

function B1Induce() {
  // V6.2 T5: summed from the step-3 tags (one source for steps 2-4)
  const r = useApi<any>("/line/b1/induce");
  if (r.error) return <ErrorBox error={r.error} />;
  if (!r.data) return <Loading label="归纳中" />;
  return (
    <div>
      <div className="text-[12px] faint mb-2">{r.data.method}</div>
      <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
        {r.data.dimensions.map((d: any) => (
          <Card key={d.dim} title={d.name} sub={`主叶子 ${d.main} 条 · 带这个域标签的需求 ${d.tagged} 条${d.empty ? ` · 空叶子 ${d.empty} 个` : ""}`} attrs={{ "data-testid": `induce-${d.dim}` }}>
            {d.leaves.map((s: any) => (
              <div key={s.id} className="py-1.5 border-b hair last:border-0" style={s.tagged ? undefined : { opacity: 0.55 }}>
                <div className="flex items-center gap-2 text-[13px]"><b>{s.name}</b>
                  <span className="ml-auto num text-[12px]">{s.tagged ? <>主叶子 {s.main} · 带标签 {s.tagged}</> : <span className="faint">空叶子</span>}</span></div>
                {s.examples[0] && <div className="text-[12px] faint truncate">例：{s.examples[0]}</div>}
              </div>))}
          </Card>))}
      </div>
    </div>
  );
}

function B1Tag() {
  // V6.2 T4: reading the step never writes; 刷新 recomputes from the rules and the cached model answers (no paid call)
  const r = useApi<any>("/line/b1/tags");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const refresh = async () => {
    if (!window.confirm("按判定线索和已缓存的模型结果重新计算打标（不调用模型、不产生费用）。继续吗？")) return;
    setBusy(true);
    try { await api("/line/b1/tag", { body: {} }); r.reload(); setMsg("已刷新"); } finally { setBusy(false); }
  };
  const d = r.data;
  if (r.error) return <ErrorBox error={r.error} />;
  if (!d) return <Loading label="加载中" />;
  return (
    <Card title={`${d.items.length} 条创作需求的主叶子和其他叶子`}
      sub={`qwen4-max 打标 ${d.by_model} 条，其余按判定线索；置信度低于 0.5 标「待确认」，共 ${d.needs_review} 条。调用模型重新打标需在本机运行 scripts/v6_line.py --retag --models（会产生费用）`}
      right={<span className="flex items-center gap-2">{msg && <span className="text-[12px] faint">{msg}</span>}
        <button className="btn btn-sm" onClick={refresh} disabled={busy} data-testid="b1-tag-refresh">{busy ? "刷新中…" : "刷新（规则与缓存）"}</button></span>}>
      <div className="max-h-[460px] overflow-auto">
        <table className="tbl"><thead><tr><th>需求</th><th>主叶子</th><th>其他叶子</th><th>形式</th><th>置信度</th><th>理由</th></tr></thead>
          <tbody>{d.items.map((x: any) => (
            <tr key={x.id}>
              <td className="text-[13px] max-w-[280px]"><div className="line-clamp-2">{x.source === "real" && <Chip tone="good">真实</Chip>} {x.text}</div></td>
              <td className="whitespace-nowrap"><Chip tone="accent">{x.main_dim_zh}{x.main_sub_zh ? ` · ${x.main_sub_zh}` : ""}</Chip></td>
              <td className="text-[12px]">{x.secondary.map((s: any) => s.name).join("、") || "—"}</td>
              <td className="text-[12px] whitespace-nowrap">{x.form_zh || "—"}</td>
              <td className="whitespace-nowrap"><Chip tone={x.status === "needs_review" ? "warn" : undefined} title={x.source === "model" ? "qwen4-max 打标" : "判定线索打标"}>
                {x.status === "needs_review" ? "待确认 · " : ""}{x.confidence}{x.source === "model" ? " · 模型" : " · 规则"}</Chip></td>
              <td className="text-[12px] muted max-w-[360px]"><div className="line-clamp-3">{x.reason}</div></td></tr>))}</tbody></table>
      </div>
    </Card>
  );
}

function B1Coverage({ onDerive }: { onDerive: () => void }) {
  // V6.2 T6/T8: grouped by domain (click to expand); every number says how it is counted
  const c = useApi<any>("/line/b1/coverage");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  if (c.error) return <ErrorBox error={c.error} />;
  if (!c.data) return <Loading label="统计中" />;
  const d = c.data;
  const max = Math.max(1, ...d.rows.map((r: any) => r.published + r.draft));
  const allOpen = d.dims.every((x: any) => open[x.dim]);
  return (
    <div className="grid lg:grid-cols-[minmax(0,1fr)_340px] gap-3">
      <Card title="各叶子的任务数量" sub={`按主叶子统计已发布任务；目标：每个叶子至少 ${d.target_per_sub} 个；橙色 = 还没到目标；「真实执行」也按主叶子统计`}
        right={<button className="btn btn-sm" onClick={() => setOpen(allOpen ? {} : Object.fromEntries(d.dims.map((x: any) => [x.dim, true])))}>{allOpen ? "全部收起" : "全部展开"}</button>}>
        {d.dims.map((dim: any) => {
          const rows = d.rows.filter((r: any) => r.dim === dim.dim);
          const gaps = rows.filter((r: any) => r.gap).length;
          const isOpen = !!open[dim.dim];
          return (
            <div key={dim.dim} className="border-b hair last:border-0">
              <button className="w-full flex items-center gap-2 py-2 text-left" onClick={() => setOpen({ ...open, [dim.dim]: !isOpen })} data-testid={`cov-dim-${dim.dim}`}>
                <span className="faint w-3">{isOpen ? "▾" : "▸"}</span>
                <b className="text-[13px] w-[72px]">{dim.name}</b>
                <span className="text-[12px] muted flex-1">{dim.leaves} 个叶子 · 主叶子任务 {dim.published} · 带这个域标签的任务 {dim.tasks_tagged} · 真实执行 {dim.real_runs}</span>
                <span className="text-[12px]" style={{ color: gaps ? "var(--warn)" : "var(--good)" }}>{gaps ? `缺口 ${gaps}` : "已达标"}</span>
              </button>
              {isOpen && <div className="pb-2 pl-5">{rows.map((r: any) => (
                <div key={r.id} className="grid grid-cols-[110px_minmax(0,1fr)_150px] items-center gap-2 h-6 text-[12px]" data-testid={`cov-${r.id}`}>
                  <div className="truncate">{r.name}</div>
                  <div className="h-2.5 rounded" style={{ background: "var(--panel-2)" }}>
                    <div className="h-2.5 rounded" style={{ width: `${Math.max(r.published ? 4 : 0, (r.published / max) * 100)}%`, background: r.gap ? "var(--warn)" : "var(--accent)" }} />
                  </div>
                  <div className="text-right num whitespace-nowrap">{r.published}/{d.target_per_sub}{r.draft ? ` · 草稿 ${r.draft}` : ""}{r.real_runs ? <span style={{ color: "var(--good)" }}> · 真实执行 {r.real_runs}</span> : ""}</div>
                </div>))}</div>}
            </div>);
        })}
      </Card>
      <Card title={`缺口 ${d.gaps.length} 个`} sub="主叶子上的已发布任务低于目标的叶子，最缺的在前">
        <div className="max-h-[520px] overflow-auto pr-1">
        {d.gaps.length === 0 ? <Empty>没有缺口</Empty> : d.gaps.map((g: any) => (
          <div key={g.id} className="flex items-center justify-between gap-2 py-1.5 border-b hair last:border-0 text-[13px]">
            <span className="truncate">{g.dim_zh} · <b>{g.name}</b></span><span className="faint whitespace-nowrap num">{g.published}/{d.target_per_sub}{g.draft ? ` · 草稿 ${g.draft}` : ""}</span></div>))}
        </div>
        {d.gaps.length > 0 && <button className="btn btn-sm btn-primary mt-3 w-full justify-center" onClick={onDerive} data-testid="cov-derive">针对缺口派生任务 →</button>}
      </Card>
    </div>
  );
}

function B1Derive() {
  const c = useApi<any>("/line/b1/coverage");
  const dr = useApi<any>("/line/b1/drafts");
  const [sub, setSub] = useState("");
  const [n, setN] = useState(3);
  const [res, setRes] = useState<any>();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<any>();
  const gaps = c.data?.gaps || [];
  const pick = sub || gaps[0]?.id || "";
  const go = async () => {
    setBusy(true); setErr(undefined);
    try { setRes(await api("/line/b1/derive", { body: { sub: pick, n } })); dr.reload(); c.reload(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const batch=async()=>{
    setBusy(true);setErr(undefined);
    try{setRes(await api("/line/pdsa/derive",{body:{n,limit:12}}));dr.reload();c.reload()}catch(e){setErr(e)}finally{setBusy(false)}
  };
  const reject=async(ids:string[])=>{
    const reason=window.prompt("填写驳回原因（共 "+ids.length+" 条）");if(!reason?.trim())return;
    try{await api("/line/pdsa/reject",{body:{ids,reason}});dr.reload();c.reload()}catch(e){setErr(e)}
  };
  const [published,setPublished] = useState<string[]>([]);
  const confirm = async (ids: string[]) => { await api("/line/b1/confirm", { body: { ids } }); setPublished(ids); dr.reload(); c.reload(); };
  return (
    <div className="grid lg:grid-cols-2 gap-3">
      <Card title="针对缺口派生" sub="按视频 Taxonomy Skill 第 3 节：落在缺口叶子、写明主叶子和其他叶子、与已有任务不雷同、在时长/画幅/声音上错开">
        {published.map(id => <a className="btn btn-sm" key={id} href={"/executions/?tab=start&task="+id}>去跑成片 · {id}</a>)}
        <div className="flex flex-wrap items-center gap-2 mb-3">
          <select className="select" style={{ width: 260 }} value={pick} onChange={(e) => setSub(e.target.value)} data-testid="derive-sub">
            {gaps.map((g: any) => <option key={g.id} value={g.id}>{g.dim_zh} · {g.name}（{g.published}/{c.data.target_per_sub}）</option>)}
          </select>
          <select className="select" style={{ width: 80 }} value={n} onChange={(e) => setN(+e.target.value)}>{[2, 3, 4].map((k) => <option key={k} value={k}>{k} 条</option>)}</select>
          <button className="btn btn-sm" disabled={busy} onClick={batch}>批量补缺 · 最多 12 条 · ¥0</button>
          <button className="btn btn-sm btn-primary" onClick={go} disabled={busy || !pick} data-testid="derive-go">{busy ? "派生中…" : "派生"}</button>
        </div>
        <ErrorBox error={err} />
        {res && (
          <div data-testid="derive-result">
            <div className="text-[12px] faint mb-2">方式：{res.method === "llm" ? "qwen4-max 按 Skill 写" : `模板（${res.method}）`} · {res.rule}</div>
            {res.drafts.map((t: any) => (
              <div key={t.id} className="py-2 border-b hair last:border-0">
                <div className="text-[13px]">{t.prompt}</div>
                <div className="text-[12px] muted mt-0.5">主叶子 {t.main_dim_zh} · {t.main_sub_zh}；其他叶子 {t.secondary.map((s: any) => s.name).join("、") || "—"}；与已有任务最高相似度 {t.max_similarity}</div>
              </div>))}
          </div>)}
      </Card>
      <Card title={`草稿 ${(dr.data?.drafts || []).length} 条`} sub="派生出的任务先进入草稿，确认后才能跑成片、进数据集"
        right={(dr.data?.drafts || []).length > 0 && <button className="btn btn-sm" onClick={() => confirm(dr.data.drafts.map((x: any) => x.id))} data-testid="confirm-all">全部确认</button>}>
        {dr.data?.drafts?.length>0&&<button className="btn btn-sm" onClick={()=>reject(dr.data.drafts.map((x:any)=>x.id))}>批量驳回全部草稿</button>}
        {(dr.data?.drafts || []).length === 0 ? <Empty>还没有草稿</Empty> : dr.data.drafts.map((t: any) => (
          <div key={t.id} className="flex items-start gap-2 py-1.5 border-b hair last:border-0">
            <div className="flex-1 text-[13px]">{t.prompt}<div className="text-[11.5px] faint">{t.main_dim_zh} · {t.main_sub_zh}</div></div>
            <button className="btn btn-sm" onClick={() => confirm([t.id])}>确认</button><button className="btn btn-sm" onClick={()=>reject([t.id])}>驳回</button></div>))}
      </Card>
    </div>
  );
}

// ================================================================== B2 评分标准
export function B2Rubric() {
  const ex = useApi<any>("/line/b2/examples");
  const q = useQuery();
  const [tid, setTid] = useState("");
  const [cmp, setCmp] = useState("");
  React.useEffect(() => { if (q.get("task")) setTid(q.get("task") || ""); if (q.get("cmp")) setCmp(q.get("cmp") || ""); }, [q.get("task"), q.get("cmp")]);
  const list = ex.data?.tasks || [];
  const a = tid || list[0]?.id || "";
  const b = cmp || list.find((x: any) => x.id !== a)?.id || "";
  const r = useApi<any>(a ? `/line/b2/rubric/${a}` : null);
  const r2 = useApi<any>(b ? `/line/b2/rubric/${b}` : null);
  const [busy, setBusy] = useState(false);
  const regen = async () => { setBusy(true); try { r.setData(await api(`/line/b2/rubric/${a}/regenerate`, { body: {} })); } finally { setBusy(false); } };
  if (!ex.data) return <Loading label="加载中" />;
  if (!list.length && !a) return <Card title="评分标准"><Empty>还没有已发布的任务：先在「任务与分类」里派生并确认任务</Empty></Card>;
  return (
    <div data-testid="b2-rubric">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <SkillTag name="rubric" />
        <select className="select truncate min-w-0 max-w-[420px]" value={a} onChange={(e) => setTid(e.target.value)} data-testid="b2-task">
          {a && !list.some((t: any) => t.id === a) && r.data && <option value={a}>[{r.data.category.main_dim_zh}·{r.data.category.main_sub_zh}] {shortPrompt(r.data.task.prompt)}</option>}
          {list.map((t: any) => <option key={t.id} value={t.id}>[{t.main_dim_zh}·{t.main_sub_zh}] {shortPrompt(t.prompt)}</option>)}
        </select>
        <button className="btn btn-sm" onClick={regen} disabled={busy} data-testid="b2-regen">{busy ? "生成中…" : "现场重新生成"}</button>
        <span className="faint text-[12px]">对比：</span>
        <select className="select truncate min-w-0 max-w-[320px]" value={b} onChange={(e) => setCmp(e.target.value)} data-testid="b2-compare">
          {list.filter((t: any) => t.id !== a).map((t: any) => <option key={t.id} value={t.id}>[{t.main_dim_zh}] {shortPrompt(t.prompt)}</option>)}
        </select>
      </div>
      {r.data && <RubricCard v={r.data} />}
      {r2.data && <div className="mt-4" data-demo-target="b2-compare"><RubricCard v={r2.data} compact /></div>}
    </div>
  );
}

function RubricCard({ v, compact }: { v: any; compact?: boolean }) {
  return (
    <Card title={`${v.category.main_dim_zh} · ${v.category.main_sub_zh} 的评分标准`}
      sub={`${v.rubric.generator} v${v.rubric.version} · ${v.rubric.skill} · 合计 ${v.total} 分 · ${v.task.prompt.slice(0, 50)}`}
      right={<Chip tone="accent">其他叶子：{v.category.secondary.map((s: any) => s.name).join("、") || "无"}</Chip>}>
      {!compact && (
        <div className="grid md:grid-cols-4 gap-2 mb-3" data-demo-target="b2-steps">
          {v.steps.map((s: any, i: number) => (
            <div key={i} className="rounded-lg p-2.5" style={{ background: "var(--panel-2)" }}>
              <div className="text-[12px] faint">{i + 1}. {s.step}</div><div className="text-[12.5px] mt-0.5">{s.detail}</div>
              {s.secondary?.length > 0 && <div className="text-[11.5px] faint">辅：{s.secondary.join("、")}</div>}
            </div>))}
        </div>)}
      <div className="overflow-x-auto"><table className="tbl line-compact rubric-table" data-demo-target={compact ? undefined : "b2-table"}><thead><tr><th>类型</th><th>分组</th><th>检查什么</th><th>怎么查</th><th className="text-right">权重</th>{!compact && <th>为什么查</th>}{!compact && <th>为什么是这个权重</th>}</tr></thead>
        <tbody>{v.rows.map((x: any) => (
          <tr key={x.code}>
            <td><Chip tone={x.type === "hard" ? "bad" : undefined}>{x.type === "hard" ? "硬性" : "软性"}</Chip></td>
            <td className="text-[12px]">{x.group}</td>
            <td className="text-[13px]">{x.description}</td>
            <td className="text-[12px]">{x.evaluation_scope === "film" ? <Chip tone="accent">成片</Chip> : <Chip>文本/轨迹</Chip>} <span className="faint mono">{x.verification}</span></td>
            <td className="text-right num font-semibold">{x.weight}</td>
            {!compact && <td className="text-[12px] muted max-w-[260px]">{x.rationale}</td>}
            {!compact && <td className="text-[12px] faint max-w-[260px]">{x.weight_source}</td>}
          </tr>))}</tbody></table></div>
    </Card>
  );
}

// ================================================================== B3 任务执行
export function RunStart() {
  const envs=useApi<any[]>("/line/pdsa/environments");
  const ex = useApi<any>("/line/tasks/runnable");
  const films = useApi<any>("/line/runs/candidates");
  const requested = useQuery().get("task");
  const [search,setSearch] = useState("");
  const options = (ex.data?.tasks || []).filter((t:any) => [t.id,t.prompt,t.source,t.main_dim_zh].join(" ").includes(search.trim()));
  const [tid, setTid] = useState("");
  const pick = options.find((t:any) => t.id === (tid || requested))?.id || options[0]?.id || "";
  const [count,setCount]=useState(1),[resolution,setResolution]=useState("1080P");
  const est = useApi<any>(pick ? `/line/estimate/${pick}?resolution=${resolution}&rollouts=${count}` : null);
  const [res, setRes] = useState<any>();
  const [err, setErr] = useState<any>();
  const [pid, setPid] = useState("");
  const st = useApi<any>(res?.run_id ? `/line/runs/real/${res.run_id}` : null, (d: any) => (["running","paused"].includes(d?.status) ? 5000 : false));
  const start = async (confirm = false) => {
    setErr(undefined);
    try { setRes({task_id:pick,...await api("/line/runs/real", { body: { task_id: pick, confirm_cost: confirm, resolution, rollouts:count } })}); } catch (e) { setErr(e); }
  };
  const imp = async () => { setErr(undefined); try { setRes({ imported: await api("/line/runs/import", { body: { project_id: pid.trim() } }) }); films.reload(); } catch (e) { setErr(e); } };
  return (
    <div className="grid lg:grid-cols-2 gap-3">
      {envs.data?.map(x=><Card key={x.id} title={x.id==="video_agent"?"万镜 Agent · 本地复刻":x.name} sub={x.id==="offline-plan"?"规划与规则评分 · 不调用模型":"分辨率与视频 Agent 当前设置一致时才能提交"}>
        <span className="text-sm">{x.tasks} 个任务 · {x.runs} 条轨迹 · ¥{x.cost_cny}</span>
        {x.id==="offline-plan"&&<Link className="ml-3 underline text-sm" href="/datasets/?tab=rl">轨迹排名 →</Link>}
      </Card>)}
      <Card title="发起真实成片运行" sub="明确开启的真实模式：先估算费用，整组超过上限需要确认；默认离线测试仍用模拟媒体">
        <input className="input w-full mb-2" placeholder="搜索任务、来源或主叶子" value={search} onChange={e=>setSearch(e.target.value)} />
        <select className="input h-8 w-full mb-2" value={pick} onChange={(e) => setTid(e.target.value)} data-testid="run-task">
          {options.map((t: any) => <option key={t.id} value={t.id}>[{t.source} · {t.main_dim_zh} · {t.has_real?"已执行":"未执行"}] {t.prompt}</option>)}
        </select>
        <div className="flex gap-3 mb-2 text-sm"><label>分辨率 <select className="select" value={resolution} onChange={e=>{setResolution(e.target.value);setRes(null)}}>{["720P","1080P"].map(x=><option key={x}>{x}</option>)}</select></label>
        <label>同任务轨迹数 <select className="select" value={count} onChange={e=>{setCount(Number(e.target.value));setRes(null)}}>{[1,2,3,4,5,6,7,8].map(n=><option key={n}>{n}</option>)}</select></label></div>
        <ErrorBox error={est.error}/>
        {est.data && <div className="text-[13px] mb-3" data-testid="run-estimate">¥{est.data.unit_cny} × {count} 条 · 合计 <b>¥{est.data.total_cny}</b>（单条视频 ¥{est.data.video_cny}，{est.data.resolution} ¥{est.data.rate_cny_per_s}/秒 × 约 {est.data.target_s} 秒；图像 ¥{est.data.image_cny}；文本 ¥{est.data.llm_cny}）· 整组确认线 ¥{est.data.cap_cny}</div>}
        <button className="btn btn-primary btn-sm" disabled={!pick || !est.data || est.data.task_id!==pick || est.data.rollouts!==count || est.data.resolution!==resolution || st.data?.status==="running"} onClick={() => start(false)} data-testid="run-start">开始真实运行</button>
        <ErrorBox error={err} />
        {res?.needs_confirm && res.task_id===pick && <div className="mt-2 text-[13px]" style={{ color: "var(--warn)" }}>{res.reason} <button className="btn btn-sm" onClick={() => start(true)}>确认并开始</button></div>}
        {res && res.started === false && !res.needs_confirm && <div className="mt-2 text-[13px]" style={{ color: "var(--bad)" }}>{res.reason}</div>}
        {ex.data?.recent?.filter((x:any)=>["running","interrupted"].includes(x.status) && x.id!==res?.run_id).map((x:any)=><p key={x.id}>{x.task_id} · {x.status} {x.error}</p>)}
        {["running","paused"].includes(st.data?.status)&&<div className="text-xs">操作仅影响后续轨迹，当前出片仍会计费。
        {[st.data.status==="paused"?"resume":"pause","cancel"].map(k=><button key={k} className="btn btn-sm" onClick={async()=>{try{await api("/line/pdsa/control/"+res.run_id,{body:{action:k}});st.reload()}catch(e){setErr(e)}}}>{k==="resume"?"继续":k==="pause"?"暂停":"取消后续"}</button>)}</div>}
        {st.data && <div className="mt-2 text-[13px]">运行状态：{st.data.status} · 已完成 {st.data.completed?.length||0}/{st.data.rollouts} · ¥{st.data.spent_cny??0}{st.data.execution_id ? ` · 已导入执行 ${st.data.execution_id}` : ""}{st.data.error ? ` · ${st.data.error}` : ""}</div>}
      </Card>
      <Card title="导入已完成的成片" sub="把视频 Agent 里已经跑完的项目作为正式任务的真实执行导入（不走「本地创建」同步，那类记录不进数据集）">
        <select className="input w-full mb-2" value={pid} onChange={e=>setPid(e.target.value)}><option value="">选择待导入成片，或手填 ID</option>
          {films.data?.candidates.map((x:any)=><option key={x.id} value={x.id}>{x.title} · {x.duration_s} 秒 · {x.id}</option>)}</select>
        <div className="flex gap-2"><input className="input h-8 flex-1" placeholder="视频 Agent 项目 id，如 20261212-011926-aaf3" value={pid} onChange={(e) => setPid(e.target.value)} data-testid="import-pid" />
          <button className="btn btn-sm" onClick={imp} disabled={!pid.trim()}>导入</button></div>
        <details className="my-3"><summary>本地创建 · 仅手动同步观测，不进入数据集。入库请导入 V6</summary><LocalCreationCard /></details>
        {res?.imported && <div className="text-[13px] mt-2">{res.imported.existing ? "已经导入过：" : "已导入："}执行 {res.imported.execution_id}，状态待标注</div>}
      </Card>
    </div>
  );
}

function scrollToRun(node: HTMLDivElement | null) {
  node?.scrollIntoView({behavior:"smooth", block:"start"});
}

export function RunList({ onOpen }: { onOpen?: (id: string) => void }) {
  const r = useApi<any>("/line/runs", 10000);
  const q = useQuery();
  const [open, setOpen] = useState("");
  React.useEffect(() => { if (q.get("id")) setOpen(q.get("id") || ""); }, [q.get("id")]);
  if (!r.data) return <Loading label="加载中" />;
  const rows = r.data.runs;
  return (
    <div>
      {open && <div className="mb-4 scroll-mt-16" key={open} ref={scrollToRun}>
        <button className="btn btn-sm mb-2" onClick={()=>setOpen("")}>收起详情</button>
        <RunDetail id={open} />
      </div>}
      <Card title={`执行记录 ${rows.length} 条`} sub="成片、轨迹与费用；真实数据和演示数据分开标识" attrs={{ "data-demo-target": "run-list" }}>
        {rows.length === 0 ? <Empty>还没有执行记录</Empty> :
          <div className="overflow-x-auto"><table className="tbl line-compact run-list"><thead><tr><th>数据</th><th>任务</th><th>类别</th><th>成片</th><th>费用</th><th>用时</th><th>标注</th><th>结论</th><th /></tr></thead>
            <tbody>{rows.map((x: any) => (
              <tr key={x.id} style={open===x.id ? {background:"var(--accent-soft)"} : undefined} data-testid={`run-${x.id}`}>
                <td><Kind k={x.data_kind} /></td>
                <td className="text-[13px] max-w-[210px] break-words"><b>{x.title}</b>{x.excluded && <span className="ml-1.5"><Chip tone="warn" title={x.excluded}>已排除</Chip></span>}
                  <div className="faint text-[12px] truncate">{x.task}</div></td>
                <td className="text-[12px]">{x.main_dim_zh} · {x.main_sub_zh}{x.form_zh && <div className="faint">{x.form_zh}</div>}</td>
                <td className="text-[12px]">{x.has_film ? `${x.duration_s ?? "—"} 秒 · ${x.segments} 段 ${x.shots} 镜` : x.demo ? "模拟" : "—"}</td>
                <td className="num text-[12px]">{x.cost_cny != null ? `¥${x.cost_cny}` : "—"}</td>
                <td className="num text-[12px]">{x.latency_s ? secs(x.latency_s) : "—"}</td>
                <td><LabelStatus s={x.label_status} /></td>
                <td><V v={x.verdict} />{x.score != null && <span className="faint text-[12px] ml-1">{x.score}</span>}</td>
                <td><button className="btn btn-sm" onClick={() => (onOpen ? onOpen(x.id) : setOpen(open === x.id ? "" : x.id))}>{open === x.id ? "收起" : "查看"}</button></td>
              </tr>))}</tbody></table></div>}
      </Card>

    </div>
  );
}

export function RunDetail({ id, focus }: { id: string; focus?: "label" }) {
  const player = React.useRef<HTMLVideoElement>(null);
  const r = useApi<any>(`/line/runs/${id}`);
  const [busy, setBusy] = useState(false);
  if (r.error) return <ErrorBox error={r.error} />;
  if (!r.data) return <Loading label="加载中" />;
  const d = r.data;
  const timed = (x:string) => /^\d{2}:\d{2}/.test(x);
  const evidence = d.annotation?.results?.find((item:any) => item.verdict==="fail" && item.evidence?.some(timed));
  const timestamp = evidence?.evidence?.find(timed);
  const relabel = async (mode: string) => {
    if (d.online && !d.demo) {
      const slices = Math.max(1, Math.ceil((d.duration_s || 0)/18));
      if (!window.confirm("成片约 "+slices+" 片，含文本与复核预计 ¥"+(.18 + .02*slices).toFixed(2)+"，按实际用量计费。继续？")) return;
    }
    setBusy(true); try { await api(`/line/runs/${id}/label`, { body: { mode } }); r.reload(); } finally { setBusy(false); } };
  return (
    <div className={focus === "label" ? "grid gap-3" : "grid xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] gap-3"} data-testid="run-detail" data-demo-target="run-detail">
      <Card title={d.title} sub={`${d.main_dim_zh} · ${d.main_sub_zh} · 执行 ${d.id}`}
        right={<span className="flex items-center gap-2"><Link className="btn btn-sm" href={`/tasks/?tab=tasks&id=${encodeURIComponent(d.task_id)}`} data-testid="run-open-task">任务详情</Link><Kind k={d.data_kind} /></span>}>
        {focus==="label" && d.film_url && timestamp && <div className="mb-3 text-[13px] leading-6">
          <button className="btn btn-sm mr-2" onClick={()=>{
            const [minutes,seconds] = timestamp.slice(0,5).split(":").map(Number);
            if (player.current) player.current.currentTime = minutes*60+seconds;
          }}>定位证据 · {timestamp}</button>{evidence.reason}
        </div>}
        {d.film_url ? <video ref={player} src={`${API}${d.film_url}#t=1.5`} controls preload="metadata" className={focus === "label" ? "w-full max-w-[640px] rounded-lg" : "w-full rounded-lg"} style={{ background: "#000" }} />
          : <div className="rounded-lg grid place-items-center h-40 faint text-[13px]" style={{ background: "var(--panel-2)" }}>{d.demo ? "演示数据：没有真实成片" : "没有成片"}</div>}
        <div className="text-[12.5px] muted mt-2">{d.task}</div>
        {d.estimated_cny!=null&&<div className="text-sm">轨迹 {d.rollout_index} · {d.resolution} · 预估 ¥{d.estimated_cny} · 偏差 {(100*d.cost_deviation).toFixed(1)}% {d.cost_warning?"⚠ 超过 20%":""}</div>}
        <div className="text-[12px] faint mt-1">费用 {d.cost_cny != null ? `¥${d.cost_cny}` : "—"} · 用时 {d.latency_s ? secs(d.latency_s) : "—"} · 视频 Agent 项目 {d.project_id || "—"}</div>
        {focus !== "label" && d.events.length > 0 && (
          <div className="mt-3">
            <div className="text-[12.5px] font-semibold mb-1">执行轨迹（{d.events.length} 步 · 工具调用 {d.tool_calls.length} 次）</div>
            <div className="max-h-[300px] overflow-auto text-[12px]">
              {d.events.map((e: any) => (
                <details key={e.seq} className="py-1 border-b hair">
                  <summary className={e.kind === "error" ? "cursor-pointer" : "cursor-pointer"} style={e.kind === "error" ? { color: "var(--bad)" } : undefined}>{when(e.ts)} · {e.message}</summary>
                  {e.prompt && <pre className="whitespace-pre-wrap text-[11.5px] faint mt-1">{e.prompt}</pre>}
                </details>))}
            </div>
          </div>)}
      </Card>
      <Card title="三层漏斗标注" sub={d.annotation ? d.annotation.judge_version : "还没有标注"}
        right={<span className="flex gap-1"><button className="btn btn-sm" disabled={busy} onClick={() => relabel("auto")} data-testid="relabel">{busy ? "标注中…" : d.annotation ? "重新标注" : "开始标注"}</button></span>}>
        {!d.annotation ? <Empty>点击「开始标注」：硬规则初筛 → 按评分标准分模态标注 → 复核</Empty> : <AnnotationView d={d} />}
      </Card>
    </div>
  );
}

function AnnotationView({ d }: { d: any }) {
  const a = d.annotation;
  const l1 = a.results.filter((x: any) => x.layer === 1);
  const l2 = a.results.filter((x: any) => x.layer === 2);
  const film = a.film || {};
  return (
    <div className="space-y-3 text-[13px]">
      <div className="flex flex-wrap items-center gap-2">
        <span>Reward × 100　<b className="num">{a.score}</b></span><span className="faint text-xs">硬性项未全过记 0 · 70 分仅供人工抽检参考</span><span>硬性项 {a.hard_pass ? <Chip tone="good">全部通过</Chip> : <Chip tone="bad">未通过</Chip>}</span>
        <span>硬门禁 <V v={a.verdict} /></span>{a.failure_stage && <span>主要失败环节 <Chip tone="bad">{a.failure_stage}</Chip></span>}
        {!a.models && <Chip tone="warn" title="没有调用 qwen4-max / qwen3.8-omni-flash：在有 Key 的机器上点「重新标注」">离线标注</Chip>}
      </div>
      <div data-demo-target="funnel-l1">
        <div className="font-semibold mb-1">第一层 · 确定性硬规则（零成本）</div>
        <div className="text-[12px] faint mb-1">成片 {film.duration_s ?? "—"} 秒 · {film.width}x{film.height} · {film.has_audio ? "有音轨" : "无音轨"} · 黑屏 {(film.black || []).length} 处 · 静帧 {(film.freeze || []).length} 处{film.simulated ? " · 演示数据（模拟）" : ""}</div>
        <Items rows={l1} />
        {a.board && <div className="text-[12px] muted mt-1">分镜字段：{a.board.ok === true ? "每镜一个事件、起止状态齐全" : a.board.reason}</div>}
      </div>
      <div data-demo-target="funnel-l2">
        <div className="font-semibold mb-1">第二层 · 按任务评分标准分模态标注 · 本条 {l2.filter((x:any)=>x.source==="offline").length} 项未使用模型</div>
        {(a.calls || []).filter((c:any)=>c.error).map((c:any,i:number)=><p key={i}>{c.model} {c.slice} · {c.error}</p>)}
        {!a.models && <p>离线模式或演示数据</p>}
        <div className="text-[12px] faint mb-1">文本与轨迹 → qwen4-max；真实成片（画面 + 原生声音）→ qwen3.8-omni-flash，1-2 分钟整片按 15-20 秒切片送检后汇总</div>
        <Items rows={l2} />
      </div>
      <div>
        <div className="font-semibold mb-1">第三层 · 复核队列与入集门禁</div>
        {a.review_reasons?.length ? <div className="text-[12px] muted mb-1">{a.original_scoring_version!==a.scoring_version?"历史复核依据":"进入复核"}：{a.review_reasons.join("；")}</div> : <div className="text-[12px] muted mb-1">置信度、规则一致性和判定完整性均未触发复核</div>}
        {d.review && (
          <div className="rounded-lg p-2.5" style={{ background: "var(--panel-2)" }} data-testid="ai-review" data-demo-target="ai-review">
            <div className="flex items-center gap-2"><Chip tone="accent">AI 复核</Chip><span className="text-[12px] faint">{d.review.reviewer} · {d.review.source || "历史记录"} {d.review.fallback_reason}</span>
              <span>{d.review.decision === "confirm" ? "维持" : "改判"} → <V v={d.review.final_success ? "pass" : "fail"} /> <span className="num">Reward × 100　{d.review.final_score}</span></span></div>
            <div className="mt-1">{d.review.reason}</div>
            {(d.review.changes || []).map((c: any, i: number) => <div key={i} className="text-[12px] muted">· {c.code}：{c.from} → {c.to}，{c.why}</div>)}
          </div>)}
        <div className="text-[12px] mt-1">入集门禁：{d.gate.ok ? <Chip tone="good">可以入集</Chip> : <Chip tone="warn">不能入集</Chip>} <span className="muted">{d.gate.reason}</span></div>
      </div>
    </div>
  );
}

function Items({ rows }: { rows: any[] }) {
  return (
    <table className="tbl"><thead><tr><th>项</th><th>结论</th><th>理由与证据</th><th>失败归因</th><th className="text-right">置信度</th></tr></thead>
      <tbody>{rows.map((x: any) => (
        <tr key={x.code}>
          <td className="text-[12px] max-w-[180px]"><span className="mono faint">{x.code}</span> {x.title}</td>
          <td><V v={x.verdict} /></td>
          <td className="text-[12px] max-w-[320px]">{x.reason}{x.evidence?.length ? <div className="faint">证据：{x.evidence.join("、")}</div> : null}</td>
          <td className="text-[12px] whitespace-nowrap">{x.failure_stage ? `${x.failure_stage} · ${x.failure_owner === "model" ? "底层模型" : "Agent 流程"}` : "—"}</td>
          <td className="text-right num text-[12px]">{x.confidence}</td>
        </tr>))}</tbody></table>
  );
}

// ================================================================== B3 数据标注
export function LabelPanel() {
  const r = useApi<any>("/line/runs", 10000);
  const q = useQuery();
  const [sel, setSel] = useState("");
  React.useEffect(() => { if (q.get("id")) setSel(q.get("id") || ""); }, [q.get("id")]);
  const [busy, setBusy] = useState(false);
  const films = useApi<any>("/line/runs/candidates", 30000);
  const candidates = films.data?.candidates || [];
  const [msg,setMsg] = useState("");
  const [autoLabel,setAutoLabel]=useState(false);
  const run = async (items?:any[]) => {
    if(items&&autoLabel&&r.data?.online){
      const estimate=items.reduce((sum:number,x:any)=>sum+.18+.02*Math.max(1,Math.ceil((x.duration_s||0)/18)),0);
      if(!window.confirm("导入并标注 "+items.length+" 条，标注估算 ¥"+estimate.toFixed(2)+"。分类、参考图比对等另计，按实际用量计费。继续？"))return;
    }
    const pending = (r.data?.runs || []).filter((x:any)=>!x.demo && (!x.label_status || x.label_status==="pending"));
    if (!items && r.data?.online && pending.length) {
      const slices = pending.reduce((n:number,x:any)=>n + Math.max(1,Math.ceil((x.duration_s||0)/18)),0);
      const estimate = pending.length*.18 + slices*.02;
      if (!window.confirm("将标注 "+pending.length+" 条，约 "+slices+" 片，预计 ¥"+estimate.toFixed(2)+"，按实际用量计费。继续？")) return;
    }
    setBusy(true); setMsg("");
    try {
      if (items) {
        for (const item of items) await api("/line/runs/import",{body:{project_id:item.id,auto_label:autoLabel,confirm_cost:autoLabel&&!!r.data?.online}});
        setMsg("已导入 " + items.length + (autoLabel?" 条，已执行标注":" 条，待标注"));
      } else {
        const out = await api("/line/label/all",{body:{}});
        setMsg(out.skipped_reason || "已标注 " + out.labelled.length + " 条");
      }
    } catch(e:any) { setMsg(e.message); }
    finally { r.reload(); films.reload(); setBusy(false); }
  };
  if (!r.data) return <Loading label="加载中" />;
  const priority = (x:any) => !x.demo && !x.excluded && x.has_film ? (x.title==="拖鞋失踪案" ? 2 : x.title==="第七晚" ? 1 : 0) : 0;
  const rows = [...r.data.runs].sort((a,b)=>priority(b)-priority(a));
  const pick = sel || rows[0]?.id || "";
  return (
    <div data-testid="label-panel">
      <ErrorBox error={films.error} />
      {!!candidates.length && <Card title={"视频 Agent 有 "+candidates.length+" 条新成片尚未导入"} sub="导入 V6 后待标注。在线打标和标注会产生模型费用。">
        <label className="mr-4 text-sm"><input type="checkbox" checked={autoLabel} onChange={e=>setAutoLabel(e.target.checked)}/> 导入后自动标注及复核</label>
        <button className="btn btn-sm" disabled={busy} onClick={()=>run(candidates)}>全部导入</button>
        <div className="max-h-48 overflow-auto">{candidates.map((x:any)=><div key={x.id} className="flex items-center gap-3 py-1">
          <button className="btn btn-sm" disabled={busy} onClick={()=>run([x])}>导入</button>{x.title} · {x.duration_s} 秒 · ¥{x.cost_cny ?? "—"} · {when(x.finished_at)}
        </div>)}</div></Card>}
      {msg && <p role="status" className="my-2">{msg}</p>}
      <div className="flex items-center gap-2 mb-3"><SkillTag name="annotation" /><SkillTag name="review_arbiter" />
        <button className="btn btn-sm btn-primary ml-auto" onClick={()=>run()} disabled={busy} data-testid="label-all">{busy ? "标注中…" : "标注全部待标注样本"}</button></div>
      <div className="grid lg:grid-cols-[280px_minmax(0,1fr)] gap-3">
        <Card title="样本" pad={false}>
          {rows.map((x: any) => (
            <button key={x.id} onClick={() => setSel(x.id)} className="w-full text-left px-3 py-2 border-b hair"
              style={pick === x.id ? { background: "var(--accent-soft)" } : undefined}>
              <div className="flex items-center gap-1.5">{priority(x)>0 && <Chip tone="accent">推荐</Chip>}<Kind k={x.data_kind} /><b className="text-[13px] truncate">{x.title}</b>{x.excluded && <Chip tone="warn" title={x.excluded}>已排除</Chip>}</div>
              <div className="flex items-center gap-1.5 mt-1"><LabelStatus s={x.label_status} /><V v={x.verdict} />{x.review_kind && <span className="text-[11.5px] faint">{x.review_kind}</span>}</div>
            </button>))}
        </Card>
        {pick ? <RunDetail id={pick} key={pick} focus="label" /> : <Empty>没有样本</Empty>}
      </div>
    </div>
  );
}

function ShareBar({label, count, total}:{label:string; count:number; total:number}) {
  const pct = total ? count / total * 100 : 0;
  return <span className="block w-full text-[13px] my-1">
    <span className="flex justify-between"><span>{label}</span><b className="num">{count} · {Math.round(pct)}%</b></span>
    <span className="block h-2 mt-1 rounded-full overflow-hidden" style={{background:"var(--panel-2)"}}>
      <span className="block h-full rounded-full" style={{width:pct+"%",background:label==="底层模型"?"var(--warn)":"var(--accent)"}}/>
    </span>
  </span>;
}

export function AttributionPanel() {
  const r = useApi<any>("/line/attribution");
  const [kind, setKind] = useState<"真实数据" | "演示数据">("真实数据");
  const [stage, setStage] = useState("");
  if (!r.data) return <Loading label="统计中" />;
  const b = r.data[kind];
  const items = b.items.filter((x: any) => !stage || x.stage === stage);
  return (
    <div className="grid lg:grid-cols-[300px_minmax(0,1fr)] gap-3">
      <Card title="失败归因统计" attrs={{ "data-demo-target": "attr-owners" }} right={<span className="flex gap-1">{(["真实数据", "演示数据"] as const).map((k) => <button key={k} className="btn btn-sm" style={kind === k ? { background: "var(--accent-soft)", color: "var(--accent)" } : undefined} onClick={() => { setKind(k); setStage(""); }}>{k}</button>)}</span>}>
        <div className="text-[12.5px] font-semibold mb-1">按责任方</div>
        {Object.entries(b.owners).map(([k,v]:any)=><ShareBar key={k} label={k} count={v} total={b.items.length}/>)}
        <div className="text-[12.5px] font-semibold mt-3 mb-1">按环节（点击筛选）</div>
        {Object.entries(b.stages).sort((x: any, y: any) => y[1] - x[1]).map(([k, v]: any) => (
          <button key={k} onClick={() => setStage(stage === k ? "" : k)} className="w-full flex justify-between text-[13px] py-1 px-1 rounded"
            style={stage === k ? { background: "var(--accent-soft)" } : undefined}><ShareBar label={k} count={v} total={b.items.length}/></button>))}
        {Object.keys(b.stages).length === 0 && <Empty>没有失败项</Empty>}
      </Card>
      <Card title={`失败项 ${items.length} 条`} sub="区分 Agent 流程写坏和底层模型生成问题；每条带镜头号或时间戳">
        <table className="tbl"><thead><tr><th>样本</th><th>评分项</th><th>环节</th><th>理由与证据</th></tr></thead>
          <tbody>{items.map((x: any, i: number) => (
            <tr key={i}><td className="text-[12px]">{x.title}</td><td className="text-[12px]">{x.title_item}</td>
              <td className="text-[12px] whitespace-nowrap">{x.stage} · {x.owner}</td>
              <td className="text-[12px]">{x.reason}{x.evidence?.length ? <span className="faint">（{x.evidence.join("、")}）</span> : null}</td></tr>))}</tbody></table>
      </Card>
    </div>
  );
}

// ================================================================== B3+B4 数据集与交付
export function DatasetPanel() {
  const r = useApi<any>("/line/datasets");
  const [res, setRes] = useState<any>();
  const [busy, setBusy] = useState(false);
  const build = async () => { setBusy(true); try { setRes(await api("/line/datasets/build", { body: {} })); r.reload(); } finally { setBusy(false); } };
  if (!r.data) return <Loading label="加载中" />;
  const d = r.data;
  return (
    <div className="grid lg:grid-cols-2 gap-3" data-testid="dataset-panel">
      <Card title="入集门禁" attrs={{ "data-demo-target": "gate" }} sub="真实成片、标注和复核都完成的样本才能进入正式数据集版本，也才能导出；演示数据永远不进"
        right={<button className="btn btn-sm btn-primary" onClick={build} disabled={busy} data-testid="build-version">{busy ? "建版中…" : "建立新的正式版本"}</button>}>
        <table className="tbl"><thead><tr><th>数据</th><th>样本</th><th>标注</th><th>门禁</th></tr></thead>
          <tbody>{d.candidates.map((x: any) => (
            <tr key={x.id}><td><Kind k={x.data_kind} /></td><td className="text-[13px]">{x.title}</td><td><LabelStatus s={x.label_status} /></td>
              <td className="text-[12px]">{x.gate.ok ? <Chip tone="good">可入集</Chip> : <Chip tone="warn">挡住</Chip>} <span className="muted">{x.gate.reason}</span></td></tr>))}</tbody></table>
        {res && <div className="text-[13px] mt-2">{res.created ? `已建立 v${res.version}：${res.included.length} 条入集，${res.blocked.length} 条被挡住` : res.reason}</div>}
      </Card>
      <Card title={`正式版本 ${d.versions.length} 个`} sub="版本只增不改">
        {d.versions.length === 0 ? <Empty>还没有正式版本</Empty> : d.versions.map((v: any) => (
          <div key={v.id} className="py-2 border-b hair last:border-0">
            <div className="flex items-center gap-2"><b>v{v.version}</b><Chip tone="good">{v.status}</Chip><span className="faint text-[12px]">{when(v.created_at)} · {v.rubric_version}</span></div>
            <div className="text-[12.5px] muted">{v.changelog}</div>
            {v.samples.map((s: any) => s.split==="hidden" ? <div key={s.id}>隐藏测试 · 1 条 · {s.id}</div> : <div key={s.id} className="text-[12px] faint">· [{s.split === "hidden" ? "隐藏测试" : s.split}] {s.task} · {s.labels?.reward==null?"历史建版分":"Reward × 100"} {s.labels?.score} · {s.labels?.verdict} · {s.labels?.review}</div>)}
          </div>))}
      </Card>
    </div>
  );
}

const H_STEPS: [string, string][] = [["闭环走通", "真实成片 + 标注 + 评分"], ["导出", "任务包 + 轨迹 + 校验"], ["模型团队使用", "演示数据"], ["效果对比", "演示数据"]];

export function HarborPanel() {
  const r = useApi<any>("/line/harbor/steps");
  const [at, setAt] = useState(0);
  if (r.error) return <ErrorBox error={r.error} />;
  if (!r.data) return <Loading label="加载中" />;
  const st = r.data.steps;
  if (!r.data.ready) return <Card title="Harbor 交付演示"><Empty>{r.data.reason}：先在「数据集版本」里建立正式版本</Empty></Card>;
  const s = st[at];
  const titles = new Map<string,string>(st[0].rows.map((row:any)=>[row.task_id,row.title]));
  const filmTitle = (id:string) => <span className="block max-w-[240px]">
    {titles.has(id) && <b>《{titles.get(id)}》</b>}
    <small className="block mono faint">{id}</small>
  </span>;
  return (
    <div data-testid="harbor-panel">
      <div className="text-[12px] faint mb-2">Harbor 是 Terminal-Bench 团队开源的 Agent / 大模型评测与优化框架。当前阶段只做任务包格式校验与 Mock 运行，不依赖本机 Docker 和 Harbor CLI。</div>
      <Steps items={H_STEPS} at={at} onAt={setAt} target="harbor-steps" />
      <Card title={`第 ${at + 1} 步 · ${s.title}`} right={<Kind k={s.data_kind} />}>
        {at === 0 && (
          <table className="tbl"><thead><tr><th>样本</th><th>类别</th><th>成片</th><th>标注</th><th>硬门禁 / Reward × 100</th></tr></thead>
            <tbody>{s.rows.map((x: any) => <tr key={x.id}><td className="text-[13px]">{x.title}</td><td className="text-[12px]">{x.main_dim_zh} · {x.main_sub_zh}</td>
              <td className="text-[12px]">{x.duration_s} 秒 · ¥{x.cost_cny}</td><td className="text-[12px]">{x.review_kind}</td><td><V v={x.verdict} /> <span className="num text-[12px]">{x.score}</span></td></tr>)}</tbody></table>)}
        {at === 1 && (
          <div className="text-[13px]">
            <div className="flex items-center gap-2 mb-2">正式版本 v{s.manifest.version} · {s.manifest.tasks.length} 个任务包 · 隐藏测试样本 {s.manifest.hidden_excluded} 条不导出
              <Chip tone={s.validation.ok ? "good" : "bad"}>{s.validation.ok ? "校验通过" : "校验未通过"}</Chip>
              <a className="btn btn-sm ml-auto" href={`${API}/api/line/harbor/export.zip`} data-testid="harbor-zip">下载任务包与逐项标注</a></div>
            <table className="tbl"><thead><tr><th>任务</th><th>校验</th><th>结果</th><th>说明</th></tr></thead>
              <tbody>{s.validation.checks.map((c: any, i: number) => <tr key={i}><td>{filmTitle(c.task_id)}</td><td>{c.check}</td><td>{c.ok ? <Chip tone="good">通过</Chip> : <Chip tone="bad">失败</Chip>}</td><td className="text-[12px]">{c.detail}</td></tr>)}</tbody></table>
            <div className="text-[12px] faint mt-2">{s.validation.note}</div>
            <div className="text-[12px] muted mt-2">包内文件：{s.files.join("、")}</div>
          </div>)}
        {at === 2 && (
          <div>
            <div className="text-[13px] mb-2" style={{ color: "var(--warn)" }}>{s.note}</div>
            <table className="tbl"><thead><tr><th>任务</th><th>运行方</th><th className="text-right">采集轨迹</th></tr></thead>
              <tbody>{s.runs.map((x: any) => <tr key={x.task_id}><td>{filmTitle(x.task_id)}</td><td>{x.agent}</td><td className="text-right num">{x.trajectories}</td></tr>)}</tbody></table>
          </div>)}
        {at === 3 && (
          <div>
            <div className="text-[13px] mb-2" style={{ color: "var(--warn)" }}>{s.note}</div>
            <div className="flex gap-6 mb-3"><Kpi label="使用前平均通过率（演示）" value={`${Math.round(s.before_avg * 100)}%`} /><Kpi label="使用后平均通过率（演示）" value={`${Math.round(s.after_avg * 100)}%`} tone="good" /></div>
            {s.rows.map((x: any) => (
              <div key={x.task_id} className="flex items-center gap-2 text-[12px] py-1"><span className="w-[190px]">{filmTitle(x.task_id)}</span>
                <div className="flex-1 h-2.5 rounded relative" style={{ background: "var(--panel-2)" }}>
                  <div className="absolute h-2.5 rounded" style={{ width: `${x.after * 100}%`, background: "var(--good)", opacity: 0.45 }} />
                  <div className="absolute h-2.5 rounded" style={{ width: `${x.before * 100}%`, background: "var(--ink-3)" }} /></div>
                <span className="num w-[90px] text-right">{Math.round(x.before * 100)}% → {Math.round(x.after * 100)}%</span></div>))}
          </div>)}
      </Card>
      <div className="flex justify-between mt-3"><button className="btn btn-sm" disabled={at === 0} onClick={() => setAt(at - 1)}>上一步</button>
        <button className="btn btn-sm btn-primary" disabled={at === 3} onClick={() => setAt(at + 1)} data-testid="harbor-next">下一步</button></div>
    </div>
  );
}
