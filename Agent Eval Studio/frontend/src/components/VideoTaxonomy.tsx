"use client";
// V6.1 视频 Taxonomy (tax-video-v1): our video taxonomy with the 3DCodeFactory structure, 10 domains and 56 leaves.
// One sunburst (centre: the taxonomy, inner ring: domains, outer ring: leaves, every leaf the same size so empty ones show),
// the 3DCodeFactory Table S1 numbers under it, and the tasks of the picked domain or leaf.
import React, { useMemo, useState } from "react";
import { Chart, Theme } from "@/components/Chart";
import { Card, Empty, ErrorBox, Kpi, Loading } from "@/components/ui";
import { setQuery, useApi, useQuery } from "@/lib/api";
import { TaskDrawer } from "@/components/V6Tasks";
import { Chip } from "@/components/V6Line";

// one muted hue per domain, in id order (D01 … D10)
const HUES = ["#6B7FA8", "#4E8FB5", "#5E9C7E", "#7672B5", "#B7728A", "#8EA35E", "#9C7BB8", "#4FA3A0", "#C49A55", "#C4735C"];

function tint(hex: string, a: number) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

type Pick = { kind: "domain" | "leaf"; id: string } | null;

export function VideoTaxonomy() {
  const r = useApi<any>("/line/taxonomy/tree");
  const [pick, setPick] = useState<Pick>(null);
  const q = useQuery();
  const sel = q.get("id") || "";
  const resRef = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    const el = resRef.current;
    if (pick && el) { const r = el.getBoundingClientRect(); if (r.top < 0 || r.top > window.innerHeight - 120) el.scrollIntoView({ block: "start" }); }
  }, [pick]);
  const d = r.data;
  const hue = useMemo(() => {
    const m: Record<string, string> = {};
    (d?.domains || []).forEach((x: any, i: number) => { m[x.id] = HUES[i % HUES.length]; });
    return m;
  }, [d]);
  if (r.error) return <ErrorBox error={r.error} />;
  if (!d) return <Loading label="加载中" />;
  const leafOf: Record<string, any> = {};
  d.domains.forEach((x: any) => x.leaves.forEach((l: any) => { leafOf[l.id] = { ...l, domain: x }; }));
  const tasks = (d.tasks || []).filter((t: any) => !pick ? false
    : pick.kind === "leaf" ? t.leaves.includes(pick.id) : t.leaves.some((x: string) => leafOf[x]?.domain.id === pick.id));
  const pickName = !pick ? "" : pick.kind === "leaf" ? `${leafOf[pick.id].domain.name} · ${leafOf[pick.id].name}`
    : d.domains.find((x: any) => x.id === pick.id)?.name;
  const tt = d.totals;

  // V6.2 T7: the picked domain or leaf keeps full colour with an outline, the rest fades
  const hl = (id: string, kids: string[], parent?: string) => {
    if (!pick) return {};
    const on = pick.id === id || (pick.kind === "domain" && parent === pick.id) || (pick.kind === "leaf" && kids.includes(pick.id));
    return on ? (pick.id === id ? { borderColor: "#111827", borderWidth: 2.5 } : {}) : { opacity: 0.28 };
  };
  const option = (t: Theme) => ({
    tooltip: {
      confine: true, backgroundColor: t.panel, borderColor: t.line, textStyle: { color: t.ink, fontSize: 12 },
      extraCssText: "box-shadow:0 4px 16px rgba(0,0,0,.12);border-radius:8px;max-width:280px;white-space:normal;",
      formatter: (p: any) => {
        const m = p.data?.meta;
        if (!m) return `<b>${d.root}</b><br/>10 个一级域 · 56 个叶子`;
        if (m.kind === "domain") return `<b>${m.name}</b>（${m.leaves} 个叶子）<br/>任务 ${m.tasks} · 覆盖率 ${m.coverage}%<br/>真实成片 ${m.films} · 正式样本 ${m.samples} · 空叶子 ${m.empty}`;
        return `<b>${m.domain} · ${m.name}</b><br/><span style="color:${t["ink-2"]}">${m.description}</span><br/>`
          + `带这个标签的任务 ${m.tagged}（主叶子 ${m.main}）<br/>真实成片 ${m.films} · 正式样本 ${m.samples}`;
      },
    },
    series: [{
      type: "sunburst", radius: [0, "92%"], center: ["50%", "50%"], sort: undefined, nodeClick: false,
      emphasis: { focus: "ancestor" },
      itemStyle: { borderColor: t.panel, borderWidth: 1.5 },
      data: [{
        name: d.root, itemStyle: { color: t["panel-2"] }, label: { color: t.ink, fontSize: 12, fontWeight: 600, formatter: "视频\nTaxonomy", lineHeight: 16 },
        children: d.domains.map((x: any) => ({
          name: x.name, value: x.leaves.length, itemStyle: { color: hue[x.id], ...hl(x.id, x.leaves.map((l: any) => l.id)) },
          label: { color: "#fff", fontWeight: 600 },
          meta: { kind: "domain", id: x.id, name: x.name, leaves: x.leaves.length, tasks: x.tasks, coverage: x.coverage,
                  films: x.films, samples: x.samples, empty: x.empty },
          children: x.leaves.map((l: any) => ({
            name: l.name, value: 1,
            itemStyle: { color: l.tagged ? hue[x.id] : tint(hue[x.id], 0.18), ...hl(l.id, [], x.id) },
            label: { color: l.tagged ? "#fff" : t["ink-3"], formatter: l.tagged ? `${l.name}  ${l.tagged}` : l.name },
            meta: { kind: "leaf", id: l.id, domain: x.name, ...l },
          })),
        })),
      }],
      levels: [
        {},
        { r0: 0, r: "14%", label: { rotate: 0, fontSize: 13 } },
        { r0: "14%", r: "40%", label: { rotate: "radial", fontSize: 12.5 } },
        { r0: "40%", r: "92%", label: { rotate: "radial", fontSize: 11.5, align: "center", minAngle: 3 }, itemStyle: { borderWidth: 1 } },
      ],
    }],
  });

  return (
    <div data-testid="video-taxonomy">
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3 mb-4">
        <Kpi label="一级域" value={tt.domains} />
        <Kpi label="叶子" value={tt.leaves} sub={`其中空叶子 ${tt.empty_leaves} 个`} />
        <Kpi label="已发布任务" value={tt.tasks} />
        <Kpi label="平均每个任务的标签" value={tt.tags_per_task} sub="多标签，3DCodeFactory 为 3.79 个域" />
        <Kpi label="有真实成片的任务" value={tt.films} />
        <Kpi label="正式数据集样本" value={tt.samples} sub={tt.dataset_version ? `v${tt.dataset_version}` : "还没有版本"} />
      </div>
      <div className="grid xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-3">
        <Card title="分类树" sub="中心是视频 Taxonomy，内圈是 10 个一级域，外圈是 56 个叶子；每个叶子一样大，浅色是还没有任务的空叶子，数字是带这个标签的任务数。点击域或叶子查看任务。"
          attrs={{ "data-testid": "tax-sunburst" }}>
          <Chart height={560} option={option} onClick={(p: any) => {
            const m = p?.data?.meta;
            if (!m) return setPick(null);
            setPick(pick && pick.id === m.id ? null : { kind: m.kind, id: m.id });
          }} />
        </Card>
        <div className="space-y-3">
          <div ref={resRef} style={{ scrollMarginTop: 16 }}><Card title={pick ? `${pickName}：${tasks.length} 个任务` : "任务"} sub={pick ? "带这个标签的已发布任务（主叶子或其他叶子）；点击任务查看详情" : "点击分类树或下面表格里的域、叶子，在这里查看任务"}
            right={pick && <button className="btn btn-sm" onClick={() => setPick(null)}>清除</button>} attrs={{ "data-testid": "tax-tasks" }}>
            {!pick ? <Empty>还没有选择</Empty> : tasks.length === 0 ? <Empty>空叶子：还没有任务，后续按缺口派生补齐</Empty> : (
              <div className="max-h-[300px] overflow-auto">
                <table className="tbl" style={{ tableLayout: "fixed" }}><thead><tr><th style={{ width: "58%" }}>任务</th><th style={{ width: "26%" }}>主叶子</th><th style={{ width: "16%" }}>状态</th></tr></thead>
                  <tbody>{tasks.map((t: any) => (
                    <tr key={t.id} className="click" onClick={() => setQuery({ id: t.id })} data-testid={`tax-task-${t.id}`}>
                      <td className="text-[13px]">
                        <div className="truncate font-medium" title={t.prompt}>{t.source === "real" && <Chip tone="good">真实</Chip>} {t.title}</div>
                        <div className="truncate text-[11.5px] faint">{t.form_zh}{t.leaves.length > 1 ? ` · 其他叶子：${t.leaves.slice(1).map((x: string) => leafOf[x]?.name).filter(Boolean).join("、")}` : ""}</div>
                      </td>
                      <td className="text-[12px]"><div className="truncate">{leafOf[t.main] ? `${leafOf[t.main].domain.name}·${leafOf[t.main].name}` : "—"}</div></td>
                      <td className="whitespace-nowrap">{t.has_film && <Chip tone="accent">成片</Chip>} {t.in_dataset && <Chip tone="good">入集</Chip>}
                        {!t.has_film && !t.in_dataset && <span className="text-[11px] faint">—</span>}</td>
                    </tr>))}</tbody></table>
              </div>)}
          </Card></div>
          <Card title="各域统计" sub="口径与 3DCodeFactory 论文 Table S1 一致：任务、成片、样本都按「带这个域任意标签」的已发布任务计；覆盖率 = 任务 / 全部任务（多标签，合计超过 100%）"
            attrs={{ "data-testid": "tax-table" }}>
            <table className="tbl">
              <thead><tr><th>一级域</th><th className="text-right">叶子</th><th>叶子明细</th><th className="text-right">任务</th>
                <th className="text-right">覆盖率</th><th className="text-right" title="带这个域标签、有真实成片的任务">成片</th><th className="text-right" title="带这个域标签、在最新正式数据集里的任务">样本</th></tr></thead>
              <tbody>
                {d.domains.map((x: any) => (
                  <tr key={x.id} className="cursor-pointer" onClick={() => setPick(pick?.id === x.id ? null : { kind: "domain", id: x.id })}
                    style={pick?.id === x.id ? { background: "var(--panel-2)" } : undefined} data-testid={`tax-row-${x.id}`}>
                    <td className="whitespace-nowrap"><span className="inline-block w-2.5 h-2.5 rounded-sm mr-1.5 align-middle" style={{ background: hue[x.id] }} />
                      <b className="text-[13px]">{x.name}</b></td>
                    <td className="text-right num">{x.leaves.length}</td>
                    <td className="text-[12px] leading-5">{x.leaves.map((l: any, i: number) => (
                      <React.Fragment key={l.id}>{i > 0 && "、"}
                        <span className="cursor-pointer hover:underline" style={{ color: l.tagged ? undefined : "var(--ink-3)", fontWeight: pick?.id === l.id ? 700 : undefined }}
                          onClick={(e) => { e.stopPropagation(); setPick(pick?.id === l.id ? null : { kind: "leaf", id: l.id }); }}>{l.name}</span>
                      </React.Fragment>))}</td>
                    <td className="text-right num">{x.tasks}</td>
                    <td className="text-right num">{x.coverage}%</td>
                    <td className="text-right num">{x.films}</td>
                    <td className="text-right num">{x.samples}</td>
                  </tr>))}
                <tr style={{ borderTop: "1px solid var(--line)" }}>
                  <td><b className="text-[13px]">合计</b></td><td className="text-right num">{tt.leaves}</td>
                  <td className="text-[12px] muted">平均每个任务 {tt.tags_per_task} 个标签 · 空叶子 {tt.empty_leaves} 个</td>
                  <td className="text-right num">{tt.tasks}</td><td /><td className="text-right num">{tt.films}</td><td className="text-right num">{tt.samples}</td>
                </tr>
              </tbody>
            </table>
          </Card>
        </div>
      </div>
      <div className="text-[12px] faint mt-3">
        结构来源：<a className="underline" href={d.source.repo} target="_blank" rel="noreferrer">3DCodeFactory</a> {d.source.file}（提交 <span className="mono">{String(d.source.commit).slice(0, 8)}</span>，{d.source.license}），
        保留 10 个一级域和 56 个叶子的结构与编号；中文名称、说明、判定线索和内容形式是我们的。版本 <span className="mono">{d.version}</span> · {d.skill}
      </div>
      {sel && <TaskDrawer id={sel} onClose={() => setQuery({ id: null }, true)} />}
    </div>
  );
}
