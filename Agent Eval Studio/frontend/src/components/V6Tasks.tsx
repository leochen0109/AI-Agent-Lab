"use client";
// V6.2 (Spec 11, T1/T2): the 任务列表 tab on tax-video-v1. One list of the video tasks with Chinese filters, and a detail drawer
// opened in the page at /tasks/?tab=tasks&id=... (reload and the browser back button keep it).
import Link from "next/link";
import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Card, Empty, ErrorBox, Loading } from "@/components/ui";
import { API, setQuery, useApi, useQuery, when } from "@/lib/api";
import { Chip, V } from "@/components/V6Line";

/** The one address of a task (V6.2): every page links here. */
export const taskHref = (id: string) => `/tasks/?tab=tasks&id=${encodeURIComponent(id)}`;

const SPLIT_ZH: Record<string, string> = { dev: "开发集", val: "验证集", hidden: "隐藏测试集", train: "训练集", test: "测试集" };
const LABEL_ZH: Record<string, [string, "good" | "warn" | "accent" | undefined]> = {
  pending: ["待标注", undefined], annotated: ["已标注", "accent"], needs_review: ["复核中", "warn"], reviewed: ["已完成", "good"],
};

type Filters = { q: string; dom: string; leaf: string; form: string; src: string; st: string; film: boolean; ds: boolean };
const EMPTY: Filters = { q: "", dom: "", leaf: "", form: "", src: "", st: "", film: false, ds: false };
const KEYS: (keyof Filters)[] = ["q", "dom", "leaf", "form", "src", "st", "film", "ds"];

function readFilters(q: URLSearchParams): Filters {
  return { q: q.get("q") || "", dom: q.get("dom") || "", leaf: q.get("leaf") || "", form: q.get("form") || "", src: q.get("src") || "",
           st: q.get("st") || "", film: q.get("film") === "1", ds: q.get("ds") === "1" };
}

export function TaskListV6() {
  const q = useQuery();
  const r = useApi<any>("/line/tasks");
  const f = readFilters(q);
  const [search, setSearch] = useState(f.q);
  useEffect(() => { setSearch(f.q); }, [f.q]);
  const set = (k: keyof Filters, v: string | boolean) => {
    const patch: Record<string, string | null> = { [k]: v === true ? "1" : v ? String(v) : null };
    if (k === "dom") patch.leaf = null;
    setQuery(patch, true);
  };
  const d = r.data;
  const leafName = useMemo(() => {
    const m: Record<string, string> = {};
    (d?.domains || []).forEach((x: any) => x.leaves.forEach((l: any) => { m[l.id] = `${x.name}·${l.name}`; }));
    return m;
  }, [d]);
  if (r.error) return <ErrorBox error={r.error} />;
  if (!d) return <Loading label="加载中" />;
  const kw = f.q.trim().toLowerCase();
  const req = q.get("requirement_id") || "";
  const rows = [...d.tasks].sort((a: any, b: any) => (b.runs > 0 ? 1 : 0) - (a.runs > 0 ? 1 : 0) || b.created_at - a.created_at).filter((t: any) =>
    (!kw || `${t.title} ${t.prompt}`.toLowerCase().includes(kw))
    && (!f.dom || t.leaves.some((x: string) => x.startsWith(f.dom)))
    && (!f.leaf || t.leaves.includes(f.leaf))
    && (!f.form || t.form_zh === f.form)
    && (!f.src || t.source === f.src)
    && (!f.st || t.status === f.st)
    && (!f.film || t.runs > 0)
    && (!f.ds || t.in_dataset)
    && (!req || t.requirement_id === req));
  const dom = d.domains.find((x: any) => x.id === f.dom);
  const active = KEYS.some((k) => f[k]);
  const sel = q.get("id") || "";
  return (
    <div data-testid="task-list-v6">
      <Card attrs={{ "data-testid": "task-filters" }}>
        <div className="flex flex-wrap items-center gap-2">
          <input className="input" style={{ width: 200 }} placeholder="搜索标题或需求原文" value={search} data-testid="task-search"
            onChange={(e) => setSearch(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") set("q", search); }}
            onBlur={() => search !== f.q && set("q", search)} />
          <select className="select" style={{ width: 120 }} value={f.dom} onChange={(e) => set("dom", e.target.value)} data-testid="task-filter-dom">
            <option value="">全部一级域</option>
            {d.domains.map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
          <select className="select" style={{ width: 128 }} value={f.leaf} onChange={(e) => set("leaf", e.target.value)} disabled={!dom} data-testid="task-filter-leaf"
            title={dom ? "" : "先选一级域"}>
            <option value="">{dom ? "全部叶子" : "叶子（先选域）"}</option>
            {(dom?.leaves || []).map((l: any) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
          <select className="select" style={{ width: 104 }} value={f.form} onChange={(e) => set("form", e.target.value)} data-testid="task-filter-form">
            <option value="">全部形式</option>
            {d.forms.map((x: string) => <option key={x} value={x}>{x}</option>)}
          </select>
          <select className="select" style={{ width: 104 }} value={f.src} onChange={(e) => set("src", e.target.value)}>
            <option value="">全部来源</option>
            <option value="real">真实需求</option><option value="expert">专家编写</option>
            <option value="synthetic">派生</option><option value="edge_case">边界用例</option>
          </select>
          <select className="select" style={{ width: 96 }} value={f.st} onChange={(e) => set("st", e.target.value)}>
            <option value="">全部状态</option><option value="published">已发布</option><option value="draft">草稿</option>
          </select>
          <label className="inline-flex items-center gap-1.5 text-[12.5px] cursor-pointer">
            <input type="checkbox" checked={f.film} onChange={(e) => set("film", e.target.checked)} data-testid="task-filter-film" />有真实运行</label>
          <label className="inline-flex items-center gap-1.5 text-[12.5px] cursor-pointer">
            <input type="checkbox" checked={f.ds} onChange={(e) => set("ds", e.target.checked)} />已入集</label>
          {req && <button className="pill" style={{ background: "var(--accent-soft)", color: "var(--accent)" }} onClick={() => setQuery({ requirement_id: null }, true)}>来自同一条需求 ✕</button>}
          {active && <button className="btn btn-sm btn-ghost" onClick={() => setQuery(Object.fromEntries(KEYS.map((k) => [k, null])), true)}>清除筛选</button>}
          <span className="ml-auto text-[12px] faint whitespace-nowrap" data-testid="task-count">
            {rows.length} / {d.tasks.length} 个任务{d.counts.draft ? `（草稿 ${d.counts.draft}）` : ""}
          </span>
        </div>
      </Card>
      <Card className="mt-3" pad={false}>
        {rows.length === 0 ? <div className="p-6"><Empty>没有符合条件的任务</Empty></div> : (
          <div className="overflow-x-auto">
            <table className="tbl" data-testid="task-table">
              <thead><tr><th style={{ minWidth: 240 }}>任务</th><th>主叶子</th><th>其他叶子</th><th>形式</th><th>来源</th>
                <th>真实运行</th><th>数据集</th></tr></thead>
              <tbody>{rows.map((t: any) => (
                <tr key={t.id} className="click" data-testid={`task-row-${t.id}`} onClick={() => setQuery({ tab: "tasks", id: t.id })}
                  style={sel === t.id ? { background: "var(--accent-soft)" } : undefined}>
                  <td style={{ maxWidth: 340 }}>
                    <div className="text-[13px] font-semibold truncate">{t.title}</div>
                    {!t.prompt.startsWith(t.title.replace(/…$/, "")) || t.title.endsWith("…") ? <div className="text-[12px] faint truncate">{t.prompt}</div> : null}
                  </td>
                  <td className="whitespace-nowrap"><Chip tone="accent">{t.main_zh}</Chip></td>
                  <td className="text-[12px] muted" style={{ maxWidth: 150 }}>
                    <div className="truncate" title={t.secondary.map((x: any) => x.name).join("、")}>{t.secondary.map((x: any) => leafName[x.id]?.split("·")[1] || x.name).join("、") || "—"}</div>
                  </td>
                  <td className="text-[12px] whitespace-nowrap">{t.form_zh}</td>
                  <td className="whitespace-nowrap"><Chip tone={t.source === "real" ? "good" : undefined}>{t.source_zh}</Chip>
                    {t.status === "draft" && <> <Chip tone="warn">草稿</Chip></>}</td>
                  <td className="whitespace-nowrap">{t.runs === 0 ? <span className="faint text-[12px]">{t.demo_runs ? "只有演示样本" : "—"}</span>
                    : <span className="inline-flex items-center gap-1"><V v={t.verdict} />{t.score != null && <span className="num text-[12px] muted">{t.score}</span>}
                      {t.runs > 1 && <span className="text-[11px] faint">共 {t.runs} 次</span>}{t.excluded && <Chip tone="warn">已排除</Chip>}</span>}</td>
                  <td className="whitespace-nowrap text-[12px]">{t.in_dataset ? <Chip tone="good">v{d.dataset_version} · {SPLIT_ZH[t.split] || t.split}</Chip> : <span className="faint">—</span>}</td>
                </tr>))}</tbody>
            </table>
          </div>)}
      </Card>
      {sel && <TaskDrawer id={sel} onClose={() => setQuery({ id: null, tab: "tasks" }, true)} />}
    </div>
  );
}

function Section({ title, children, right }: { title: string; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="py-4 border-b hair last:border-0">
      <div className="flex items-center justify-between mb-2"><div className="text-[12px] font-semibold faint tracking-wide">{title}</div>{right}</div>
      {children}
    </div>
  );
}

export function TaskDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const r = useApi<any>(`/line/tasks/${encodeURIComponent(id)}`);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  const t = r.data;
  const [host, setHost] = useState<HTMLElement | null>(null);
  useEffect(() => { setHost(document.body); }, []);
  if (!host) return null;
  return createPortal(
    <div className="fixed inset-0 z-50" data-testid="task-drawer">
      <div className="absolute inset-0 bg-black/30" onClick={onClose} />
      <aside className="absolute right-0 top-0 h-full w-full max-w-[600px] overflow-y-auto shadow-xl" style={{ background: "var(--panel)" }}>
        <div className="sticky top-0 z-10 flex items-start gap-3 px-5 py-4 border-b hair" style={{ background: "var(--panel)" }}>
          <div className="flex-1 min-w-0">
            <div className="text-[11.5px] faint mono">{id}</div>
            <div className="text-[16px] font-semibold leading-snug" data-testid="task-drawer-title">{t ? t.title : "加载中…"}</div>
            {t && <div className="flex flex-wrap gap-1.5 mt-1.5">
              {t.parent_id&&<Chip>派生自 {t.parent_id}</Chip>}<Chip tone={t.source === "real" ? "good" : undefined}>{t.source_zh}</Chip>
              <Chip tone={t.status === "draft" ? "warn" : undefined}>{t.status_zh}</Chip>
              {t.dataset && <Chip tone="good">正式数据集 v{t.dataset.version} · {SPLIT_ZH[t.dataset.split] || t.dataset.split}</Chip>}
            </div>}
          </div>
          <button className="btn btn-sm" onClick={onClose} data-testid="task-drawer-close" aria-label="关闭">关闭</button>
        </div>
        <div className="px-5">
          {r.error ? <div className="py-6"><ErrorBox error={r.error} /></div> : !t ? <div className="py-6"><Loading label="加载中" /></div> : (<>
            <Section title="需求原文">
              <div className="text-[13px] leading-relaxed whitespace-pre-wrap">{t.prompt}</div>
            </Section>
            <Section title="视频 Taxonomy 分类" right={<span className="text-[11.5px] faint">{t.tag_source === "model" ? "qwen4-max 打标" : "判定线索打标"}{t.confidence != null ? ` · 置信度 ${t.confidence}` : ""}</span>}>
              <div className="grid grid-cols-[72px_1fr] gap-y-1.5 text-[13px]">
                <span className="faint">主叶子</span><span><Chip tone="accent">{t.main_zh}</Chip></span>
                <span className="faint">其他叶子</span><span className="flex flex-wrap gap-1">{t.secondary.length ? t.secondary.map((x: any) => <Chip key={x.id}>{x.name}</Chip>) : <span className="faint">—</span>}</span>
                <span className="faint">内容形式</span><span>{t.form_zh}</span>
              </div>
              {t.reason && <div className="text-[12px] muted mt-2 leading-relaxed">{t.reason}</div>}
            </Section>
            <Section title="评分标准" right={<Link className="btn btn-sm" href={`/rubrics/?task=${encodeURIComponent(t.id)}`} data-testid="task-open-rubric">打开评分标准</Link>}>
              {!t.rubric ? <Empty>还没有评分标准</Empty> : (
                <div className="text-[13px]">
                  <div>v{t.rubric.version} · <span className="mono text-[12px]">{t.rubric.generator}</span> · 硬性 {t.rubric.hard} 项、软性 {t.rubric.soft} 项</div>
                  {t.rubric.why && <div className="text-[12px] muted mt-1">{t.rubric.why}</div>}
                </div>)}
            </Section>
            <Section title={`执行与标注（${t.runs.length}）`}>
              {t.runs.length === 0 ? <Empty>还没有执行。可以在「任务执行」发起真实成片运行。</Empty> : (
                <div className="space-y-2">{t.runs.map((e: any, i: number) => (
                  <div key={e.id} className="rounded-lg border hair p-3" data-testid={`task-run-${e.id}`}>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <b className="text-[13px] mr-1" title={e.id}>第 {i + 1} 次运行</b>
                      <Chip tone={e.demo ? "warn" : "good"}>{e.demo ? "演示数据" : "真实数据"}</Chip>
                      {e.excluded && <Chip tone="warn" title={e.excluded}>已排除</Chip>}
                      <V v={e.verdict} />{e.score != null && <span className="num text-[12px] muted">{e.score} 分</span>}
                      {e.label_status && <Chip tone={LABEL_ZH[e.label_status]?.[1]}>{LABEL_ZH[e.label_status]?.[0] || e.label_status}</Chip>}
                    </div>
                    {e.has_film && !e.demo && (
                      <video src={`${API}/api/line/film/${encodeURIComponent(e.id)}#t=1.5`} controls preload="metadata" className="w-full rounded-md mt-2"
                        style={{ background: "#000", maxHeight: 260 }} data-testid={`task-film-${e.id}`} />)}
                    <div className="text-[12px] faint mt-1">
                      {[e.duration_s ? `成片 ${e.duration_s} 秒` : "", e.cost_cny != null ? `¥${e.cost_cny}` : "", e.created_at ? when(e.created_at) : ""].filter(Boolean).join(" · ")}
                    </div>
                    <div className="flex gap-2 mt-2">
                      <Link className="btn btn-sm" href={`/executions/?tab=list&id=${encodeURIComponent(e.id)}#t=1.5`}>查看执行</Link>
                      {e.label_status && <Link className="btn btn-sm" href={`/labeling/?id=${encodeURIComponent(e.id)}#t=1.5`}>查看标注</Link>}
                    </div>
                  </div>))}</div>)}
            </Section>
          </>)}
        </div>
      </aside>
    </div>, host);
}
