"use client";
// V6 (2026-12-11): the post-training data loop on one page. taxonomy -> tasks -> rubric -> agent run -> score -> data.
// Copy is Chinese on purpose (defense audience); numbers and ids stay as they are.
import React, { useEffect, useState } from "react";
import { Chart, base } from "@/components/Chart";
import { Card, Empty, ErrorBox, Kpi, Loading, PageHead, Score, Status, Tabs } from "@/components/ui";
import { API, api, ago, fx, pct, setQuery, useApi, useQuery } from "@/lib/api";

type TabKey = "gen" | "rubric" | "loop" | "attr" | "valid" | "export";
const TABS: [TabKey, string][] = [["gen", "① 任务生成"], ["rubric", "② Rubric"], ["loop", "③ 闭环执行"], ["attr", "④ 横向归因"],
  ["valid", "⑤ 数据有效性"], ["export", "⑥ 导出"]];
const AXIS_ZH: Record<string, string> = { duration: "时长", aspect: "画幅", audio: "声音", detail: "详略", language: "语言" };
const VERDICT: Record<string, [string, string]> = { pass: ["通过", "var(--good)"], fail: ["未通过", "var(--bad)"], needs_review: ["待人工复核", "var(--warn)"] };

function Chip({ children, tone }: { children: React.ReactNode; tone?: "good" | "bad" | "warn" | "accent" }) {
  const c = tone ? `var(--${tone})` : "var(--ink-2)";
  const bg = tone ? (tone === "accent" ? "var(--accent-soft)" : `var(--${tone}-soft)`) : "var(--panel-2)";
  return <span className="pill" style={{ color: c, background: bg }}>{children}</span>;
}

function Flow({ tab, onTab }: { tab: TabKey; onTab: (t: TabKey) => void }) {
  const steps: [TabKey, string, string][] = [["gen", "分类树", "tax-v2 叶子"], ["gen", "任务", "按维度派生"], ["rubric", "Rubric", "硬性 + 软性，带理由"],
    ["loop", "Agent 执行", "视频 Agent V6 原生音视频"], ["loop", "打分", "wf-rules-v6"], ["valid", "训练数据", "有效性验证 → 导出"]];
  return (
    <div className="card p-3 mb-4 flex items-stretch gap-1.5 overflow-x-auto" data-testid="pt-flow">
      {steps.map(([k, t, s], i) => (
        <React.Fragment key={i}>
          <button onClick={() => onTab(k)} className="flex-1 min-w-[120px] rounded-lg px-3 py-2 text-left transition-colors"
            style={tab === k ? { background: "var(--accent-soft)", color: "var(--accent)" } : { background: "var(--panel-2)" }}>
            <div className="text-[13px] font-semibold">{t}</div><div className="text-[11.5px] faint">{s}</div>
          </button>
          {i < steps.length - 1 && <div className="self-center faint">›</div>}
        </React.Fragment>
      ))}
    </div>
  );
}

export default function PostTrain() {
  const q = useQuery();
  const tab = (q.get("tab") as TabKey) || "gen";
  const setTab = (t: TabKey) => setQuery({ tab: t === "gen" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="Agent 后训练数据生产平台" sub="为后训练提供多样任务、可解释的评测标准和带分数的执行轨迹：分类派生任务 → 自动生成 Rubric → Agent 执行 → 打分 → 验证数据有效性 → 导出" />
      <Flow tab={tab} onTab={setTab} />
      <div className="mb-4"><Tabs value={tab} onChange={setTab} items={TABS} /></div>
      {tab === "gen" && <GenTab />}
      {tab === "rubric" && <RubricTab />}
      {tab === "loop" && <LoopTab />}
      {tab === "attr" && <AttrTab />}
      {tab === "valid" && <ValidTab />}
      {tab === "export" && <ExportTab />}
    </div>
  );
}

// ------------------------------------------------------------------ ① task generation (B1)
function GenTab() {
  const lv = useApi<any>("/v6/leaves");
  const list = useApi<any>("/v6/tasks");
  const [leaf, setLeaf] = useState("product_feature");
  const [n, setN] = useState(4);
  const [llm, setLlm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [batch, setBatch] = useState<any>();
  if (!lv.data) return <Loading />;
  const leaves = lv.data.leaves.filter((l: any) => l.request);
  const cur = leaves.find((l: any) => l.code === leaf);
  const run = async () => {
    setBusy(true); setErr(undefined);
    try { setBatch(await api("/v6/taskgen", { body: { leaf, n, use_llm: llm } })); list.reload(); } catch (e: any) { setErr(e); } finally { setBusy(false); }
  };
  return (
    <div className="grid lg:grid-cols-[360px_1fr] gap-4">
      <Card title="从分类叶子派生任务" sub="每个任务在 时长 / 画幅 / 声音 / 详略 / 语言 上取不同组合，生成后自动回归分类器校验">
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-1.5" data-testid="pt-leaves">
            {leaves.map((l: any) => (
              <button key={l.code} onClick={() => setLeaf(l.code)} className="rounded-md px-2 py-1.5 text-left text-[12.5px] border hair"
                style={leaf === l.code ? { background: "var(--accent-soft)", color: "var(--accent)", borderColor: "var(--accent)" } : {}}>
                {l.zh}<div className="faint text-[10.5px] mono">{l.code}</div></button>))}
          </div>
          {cur && <div className="text-[12px] muted leading-relaxed rounded-md p-2" style={{ background: "var(--panel-2)" }}>{cur.definition}</div>}
          <div className="flex items-center gap-2 text-[12.5px]">
            <span className="muted">数量</span>
            <select className="select w-20" value={n} onChange={(e) => setN(+e.target.value)}>{[2, 3, 4, 5, 6, 8].map((x) => <option key={x}>{x}</option>)}</select>
            <label className="inline-flex items-center gap-1.5 ml-2"><input type="checkbox" checked={llm} onChange={(e) => setLlm(e.target.checked)} />用大模型写（无 Key 时用模板）</label>
          </div>
          <button className="btn btn-primary w-full justify-center" disabled={busy} onClick={run} data-testid="pt-generate">{busy ? "生成中…" : `生成 ${n} 个任务`}</button>
          <ErrorBox error={err} />
        </div>
      </Card>
      <div className="space-y-4">
        {batch && (
          <Card title={`本次生成：${batch.leaf_zh}（${batch.method === "llm" ? "大模型" : "模板"}）`}
            sub={<>分类器回归一致率 <b>{pct(batch.round_trip_rate, 0)}</b>{batch.note ? ` · ${batch.note}` : ""}</>}>
            <table className="tbl"><thead><tr><th>需求</th><th>维度组合</th><th>回归分类</th><th>近重复</th><th></th></tr></thead>
              <tbody>{batch.items.map((it: any, i: number) => (
                <tr key={i}><td className="max-w-[420px]">{it.brief}</td>
                  <td>{Object.entries(it.axes).filter(([k]) => k !== "subject").map(([k, v]) => <span key={k} className="mr-1"><Chip>{AXIS_ZH[k] || k} {String(v)}</Chip></span>)}</td>
                  <td>{it.round_trip_ok ? <Chip tone="good">✓ {it.round_trip_leaf}</Chip> : <Chip tone="warn">→ {it.round_trip_leaf}</Chip>}</td>
                  <td className="num">{fx(it.near_duplicate, 2)}</td>
                  <td>{it.task_id ? <a className="btn btn-sm" href={`?tab=rubric&task=${it.task_id}`}>看 Rubric</a> : <span className="faint text-[12px]">{it.reason}</span>}</td></tr>))}
              </tbody></table>
          </Card>)}
        <Card title="V6 生成的任务" sub="来自分类派生，带维度和最近一次闭环结果">
          {!list.data ? <Loading /> : !list.data.tasks.length ? <Empty>还没有生成任务，先在左侧选一个叶子生成。</Empty> :
            <table className="tbl"><thead><tr><th>任务</th><th>叶子</th><th>难度</th><th>最近一次</th><th></th></tr></thead>
              <tbody>{list.data.tasks.slice(0, 40).map((t: any) => (
                <tr key={t.id}><td className="max-w-[440px]">{t.prompt}<div className="faint mono text-[10.5px]">{t.id}</div></td>
                  <td><Chip tone="accent">{t.leaf}</Chip></td><td>{t.difficulty}</td>
                  <td>{t.last_run ? <span style={{ color: VERDICT[t.last_run.verdict]?.[1] }}>{VERDICT[t.last_run.verdict]?.[0]} · {fx(t.last_run.score, 2)}</span> : <span className="faint">未运行</span>}</td>
                  <td className="whitespace-nowrap"><a className="btn btn-sm" href={`?tab=rubric&task=${t.id}`}>Rubric</a> <a className="btn btn-sm" href={`?tab=loop&task=${t.id}`}>执行</a></td></tr>))}
              </tbody></table>}
        </Card>
      </div>
    </div>
  );
}

function TaskPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const list = useApi<any>("/v6/tasks");
  useEffect(() => { if (!value && list.data?.tasks?.length) onChange(list.data.tasks[0].id); }, [list.data, value]);
  return (
    <select className="select" style={{ width: "auto", maxWidth: 560 }} value={value} onChange={(e) => onChange(e.target.value)} data-testid="pt-task">
      {(list.data?.tasks || []).map((t: any) => <option key={t.id} value={t.id}>[{t.leaf}] {t.prompt.slice(0, 48)}</option>)}
    </select>
  );
}

// ------------------------------------------------------------------ ② rubric (B2)
function RubricTab() {
  const q = useQuery();
  const task = q.get("task") || "";
  const { data: rb, error, reload } = useApi<any>(task ? `/v6/rubric/${task}` : null);
  const regen = async () => { await api(`/v6/rubric/${task}/regenerate`, { method: "POST" }); reload(); };
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap"><TaskPicker value={task} onChange={(id) => setQuery({ task: id }, true)} />
        {task && <button className="btn btn-sm" onClick={regen}>重新生成</button>}</div>
      <ErrorBox error={error} />
      {!task ? <Empty>先在「任务生成」里生成任务。</Empty> : !rb ? <Loading /> : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Kpi label="评测项" value={rb.criteria.length} sub={`${rb.generator} · v${rb.version}`} />
            <Kpi label="硬性权重" value={`${rb.hard_weight}%`} sub="来自需求里写明的约束和交付要求" />
            <Kpi label="软性权重" value={`${rb.soft_weight}%`} sub="来自分类叶子的目的" />
            <Kpi label="每条都有理由" value={rb.criteria.every((c: any) => c.rationale && c.weight_source) ? "是" : "否"} tone="good" sub="rationale + weight_source" />
          </div>
          <Card title="评测标准" sub="硬性项不过即失败；软性项按权重计分。每一条都说明为什么这样设、权重从哪来" pad={false}>
            <table className="tbl" data-testid="pt-rubric"><thead><tr><th>#</th><th>类型</th><th>维度</th><th>检查内容</th><th className="text-right">权重</th><th>为什么这样设</th><th>权重依据</th></tr></thead>
              <tbody>{rb.criteria.map((c: any) => (
                <tr key={c.id}><td className="mono">{c.code}</td><td>{c.type === "hard" ? <Chip tone="bad">硬性</Chip> : <Chip tone="accent">软性</Chip>}</td>
                  <td className="whitespace-nowrap">{c.dimension}<div className="faint mono text-[10.5px]">{c.verification}</div></td>
                  <td className="max-w-[280px]">{c.description}</td><td className="text-right num">{fx(c.weight, 1)}</td>
                  <td className="max-w-[300px] text-[12.5px]">{c.rationale}</td><td className="max-w-[260px] text-[11.5px] faint">{c.weight_source}</td></tr>))}
              </tbody></table>
          </Card>
        </>)}
    </div>
  );
}

// ------------------------------------------------------------------ ③ loop (B3)
function LoopTab() {
  const q = useQuery();
  const task = q.get("task") || "";
  const runs = useApi<any>(task ? `/v6/loop?task_id=${task}` : null);
  const meta = useApi<any>("/meta");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [media, setMedia] = useState<"mock" | "real">("mock");
  const [pid, setPid] = useState("");
  const [sel, setSel] = useState(0);
  const run = async () => {
    if (media === "real" && !confirm("真实媒体会调用 HappyWan 生成视频并产生费用（720P 约 ¥0.72/秒）。确认继续？")) return;
    setBusy(true); setErr(undefined);
    try { await api(`/v6/loop/${task}`, { body: { media, confirm_cost: media === "real" } }); setSel(0); runs.reload(); } catch (e: any) { setErr(e); } finally { setBusy(false); }
  };
  const imp = async () => {
    setBusy(true); setErr(undefined);
    try { await api(`/v6/loop/${task}/import`, { body: { project_id: pid.trim() } }); setSel(0); runs.reload(); } catch (e: any) { setErr(e); } finally { setBusy(false); }
  };
  const r = runs.data?.runs?.[sel];
  const agentOk = meta.data?.video_agent?.ok;
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        <TaskPicker value={task} onChange={(id) => setQuery({ task: id }, true)} />
        <select className="select" style={{ width: "auto" }} value={media} onChange={(e) => setMedia(e.target.value as any)}>
          <option value="mock">模拟媒体（只跑文本阶段，¥0 媒体费）</option><option value="real">真实媒体（HappyWan，付费）</option></select>
        <button className="btn btn-primary" disabled={busy || !task || !agentOk} onClick={run} data-testid="pt-run">{busy ? "执行中…（约 1-3 分钟）" : "▶ 运行闭环"}</button>
        <span className="text-[12px]" style={{ color: agentOk ? "var(--good)" : "var(--bad)" }}>● 视频 Agent {agentOk ? "在线" : "离线（先启动 Video agent）"}</span>
        <span className="ml-auto flex items-center gap-1.5"><input className="input w-[230px]" placeholder="或导入已有项目 id（如真实成片）" value={pid} onChange={(e) => setPid(e.target.value)} />
          <button className="btn btn-sm" disabled={!pid || busy} onClick={imp}>导入打分</button></span>
      </div>
      <ErrorBox error={err} />
      {!task ? <Empty>先生成任务。</Empty> : !runs.data ? <Loading /> : !runs.data.runs.length ? <Empty>这个任务还没有运行过，点「运行闭环」。</Empty> : (
        <>
          {runs.data.runs.length > 1 && <div className="flex gap-1.5 flex-wrap">{runs.data.runs.map((x: any, i: number) => (
            <button key={x.id} className="btn btn-sm" style={i === sel ? { borderColor: "var(--accent)", color: "var(--accent)" } : {}} onClick={() => setSel(i)}>
              {ago(x.created_at)} · {VERDICT[x.score.verdict]?.[0]} {fx(x.score.weighted_score, 2)}</button>))}</div>}
          {r && <RunView r={r} />}
        </>)}
    </div>
  );
}

function RunView({ r }: { r: any }) {
  const [v, color] = VERDICT[r.score.verdict] || [r.score.verdict, "var(--ink)"];
  const film = r.film && r.project_id ? `${r.agent_url}/files/${r.project_id}/${r.film}` : "";
  return (
    <div className="grid xl:grid-cols-[minmax(340px,420px)_1fr] gap-4">
      <Card title="全程时间线" sub={`${r.media === "real" ? "真实媒体" : "模拟媒体"} · 用时 ${r.latency_s}s · 项目 ${r.project_id}`}>
        <ol className="relative border-l hair ml-2 space-y-3" data-testid="pt-timeline">
          {r.timeline.map((e: any, i: number) => (
            <li key={i} className="ml-4">
              <span className="absolute -left-[5px] w-2.5 h-2.5 rounded-full mt-1.5" style={{ background: e.lane === "studio" ? "var(--accent)" : "var(--s3)" }} />
              <div className="text-[13px] font-medium">{e.label} <span className="faint text-[11px]">{e.lane === "studio" ? "Studio" : "视频 Agent"}</span></div>
              <div className="text-[12px] muted break-words">{e.detail}</div>
            </li>))}
        </ol>
      </Card>
      <div className="space-y-4">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Kpi label="结论" value={<span style={{ color }}>{v}</span>} sub={r.score.failure_category ? `首个失败阶段：${r.score.failure_category}` : "硬性检查全部通过"} />
          <Kpi label="加权分" value={fx(r.score.weighted_score, 2)} sub="≥ 0.70 且硬性全过才算成功" />
          <Kpi label="片段 / 镜头" value={`${r.segments.length} / ${r.segments.reduce((a: number, g: any) => a + (g.shots?.length || 0), 0)}`} sub="一次生成一个片段" />
          <Kpi label="判分规则" value="wf-rules-v6" sub="只读 Agent 的产物，不信任其自检" />
        </div>
        {film && <Card title="成片（执行证据，不参与打分）"><video src={film+"#t=1.5"} preload="metadata" controls className="w-full max-h-[360px] rounded-lg bg-black" /></Card>}
        <Card title="逐项打分" pad={false}>
          <table className="tbl"><thead><tr><th>维度</th><th>类型</th><th className="text-right">权重</th><th>分数</th><th>证据</th></tr></thead>
            <tbody>{r.rows.map((x: any) => (
              <tr key={x.code}><td className="whitespace-nowrap">{x.dimension}</td><td>{x.type === "hard" ? "硬性" : "软性"}</td><td className="text-right num">{fx(x.weight, 1)}</td>
                <td><Score v={x.score} threshold={x.type === "hard" ? 1 : 0.6} /></td><td className="text-[12px] max-w-[420px]">{x.evidence}</td></tr>))}
            </tbody></table>
        </Card>
        <Card title="发给 HappyWan 的片段提示词" sub="Agent 的中间产物，打分时检查台词和参考图是否齐全">
          <div className="space-y-2">{r.segments.map((g: any) => (
            <details key={g.id} className="rounded-md border hair p-2"><summary className="cursor-pointer text-[12.5px]">{g.id} · {g.duration}s · {g.shots?.length} 个镜头 · <Status s={g.status === "done" ? "done" : g.status || "pending"} /></summary>
              <pre className="text-[11.5px] whitespace-pre-wrap mt-2 muted">{g.prompt}</pre></details>))}</div>
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ ④ attribution (B5)
function AttrTab() {
  const { data: d, error } = useApi<any>("/v6/attribution?limit=3");
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  const flips = Object.entries<number>(d.stage_flip_counts || {});
  return (
    <div className="space-y-4">
      <Card title="横向评测归因" sub={`${d.method}。共 ${d.total_disagreements} 组「同一任务、两个版本结论相反」`}>
        {flips.length > 0 && <Chart height={200} option={(t) => ({ ...base(t), grid: { left: 90, right: 20, top: 10, bottom: 24 },
          xAxis: { type: "value", ...base(t).axis }, yAxis: { type: "category", data: flips.map(([k]) => k).reverse(), ...base(t).axis },
          series: [{ type: "bar", data: flips.map(([, v]) => v).reverse(), itemStyle: { color: t.accent }, barWidth: 14 }] })} />}
      </Card>
      {!d.cases.length ? <Empty>还没有两个版本在同一任务上结论相反的记录。</Empty> : d.cases.map((c: any, i: number) => (
        <Card key={i} title={`案例 ${i + 1}：${c.prompt}`} sub={c.explanation}>
          <div className="grid md:grid-cols-2 gap-3 mb-3">
            {[["之前", c.before], ["之后", c.after]].map(([l, x]: any) => (
              <div key={l} className="rounded-lg p-3" style={{ background: x.success ? "var(--good-soft)" : "var(--bad-soft)" }}>
                <div className="text-[12px] muted">{l}</div>
                <div className="font-semibold">{x.version} · {x.success ? "通过" : "未通过"} · {fx(x.score, 2)}</div>
                {x.failure_category && <div className="text-[12px]">失败阶段：{x.failure_category}</div>}
                <a className="text-[11px] mono faint" href={`/executions/?id=${x.execution_id}`}>{x.execution_id}</a>
              </div>))}
          </div>
          <table className="tbl" style={{ tableLayout: "fixed" }}><colgroup><col style={{ width: 110 }} /><col /><col /></colgroup><thead><tr><th>翻转的阶段</th><th>之前</th><th>之后</th></tr></thead>
            <tbody>{c.flipped_stages.map((f: any) => (
              <tr key={f.stage}><td className="font-medium">{f.stage}</td>
                <td className="text-[12px]"><Chip tone={f.before === "pass" ? "good" : "bad"}>{f.before}</Chip> {f.before_evidence}</td>
                <td className="text-[12px]"><Chip tone={f.after === "pass" ? "good" : "bad"}>{f.after}</Chip> {f.after_evidence}</td></tr>))}
            </tbody></table>
        </Card>))}
    </div>
  );
}

// ------------------------------------------------------------------ ⑤ validity (B6)
function ValidTab() {
  const { data: d, error } = useApi<any>("/v6/validity");
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  const cov = d.checks.find((c: any) => c.key === "coverage")?.per_leaf || {};
  const sep = d.separation?.rates || {};
  const ds = d.downstream;
  return (
    <div className="space-y-4">
      <Card title="这批数据为什么有用" sub={d.method}>
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3" data-testid="pt-checks">
          {d.checks.map((c: any) => (
            <div key={c.key} className="rounded-lg border hair p-3">
              <div className="text-[12px] muted flex justify-between">{c.label}{c.ok === true ? <Chip tone="good">达标</Chip> : c.ok === false ? <Chip tone="warn">未达标</Chip> : <Chip>暂无数据</Chip>}</div>
              <div className="text-[22px] font-semibold mt-1">{c.value == null ? "–" : typeof c.value === "number" && c.value <= 1 && c.key !== "hidden_split" ? pct(c.value, c.value > 0.99 && c.value < 1 ? 1 : 0) : c.value}</div>
              <div className="text-[11.5px] faint">{c.target != null ? `目标 ${c.key === "hidden_split" ? c.target : pct(c.target, 0)} · ` : ""}{c.detail}</div>
            </div>))}
        </div>
      </Card>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="分类覆盖" sub={`${d.tasks} 个视频任务（其中 V6 生成 ${d.generated} 个）在各叶子的分布`}>
          <Chart height={260} option={(t) => ({ ...base(t), grid: { left: 120, right: 20, top: 10, bottom: 24 },
            xAxis: { type: "value", ...base(t).axis }, yAxis: { type: "category", data: Object.keys(cov), ...base(t).axis },
            series: [{ type: "bar", data: Object.values(cov), itemStyle: { color: t.s3 }, barWidth: 12 }] })} />
        </Card>
        <Card title="能区分 Agent 版本" sub={d.separation?.detail}>
          <Chart height={260} option={(t) => ({ ...base(t), grid: { left: 130, right: 30, top: 10, bottom: 24 },
            xAxis: { type: "value", max: 1, ...base(t).axis, axisLabel: { ...base(t).axis?.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
            yAxis: { type: "category", data: Object.keys(sep), ...base(t).axis },
            series: [{ type: "bar", data: Object.values(sep), itemStyle: { color: t.accent }, barWidth: 12,
              label: { show: true, position: "right", color: t["ink-2"], formatter: (p: any) => `${Math.round(p.value * 100)}%` } }] })} />
        </Card>
      </div>
      <Card title={<span>下游效果 <span className="pill ml-1" style={{ color: "var(--warn)", background: "var(--warn-soft)" }}>{ds.label}</span></span>}
        sub="用来说明预期，不是实际训练结果：曲线上限由上面测得的数据质量指标缩放">
        <Chart height={280} option={(t) => ({ ...base(t), legend: { top: 0, textStyle: { color: t["ink-2"] } }, grid: { left: 50, right: 20, top: 36, bottom: 30 },
          xAxis: { type: "category", data: ds.steps.map((s: number) => `${s}`), name: "训练步数（示意）", ...base(t).axis },
          yAxis: { type: "value", min: 0.4, max: 1, ...base(t).axis, axisLabel: { ...base(t).axis?.axisLabel, formatter: (v: number) => `${Math.round(v * 100)}%` } },
          series: ds.series.map((s: any, i: number) => ({ type: "line", name: s.name, data: s.values, smooth: true, symbol: "none",
            lineStyle: { width: 2, type: i ? "dashed" : "solid", color: i ? t["ink-3"] : t.accent }, itemStyle: { color: i ? t["ink-3"] : t.accent } })) })} />
        <ul className="text-[12px] muted list-disc pl-5 mt-2">{ds.assumptions.map((a: string, i: number) => <li key={i}>{a}</li>)}</ul>
      </Card>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card title="生成任务的维度分布" sub="每个维度的取值尽量均匀，保证训练分布够宽">
          {Object.entries<any>(d.axes).map(([k, v]) => (
            <div key={k} className="flex items-center gap-2 py-1 text-[12.5px]"><span className="w-12 muted">{AXIS_ZH[k] || k}</span>
              {Object.entries<number>(v).map(([val, n]) => <Chip key={val}>{val} × {n}</Chip>)}{!Object.keys(v).length && <span className="faint">–</span>}</div>))}
        </Card>
        <Card title="难度分布">
          <div className="flex gap-2 flex-wrap">{Object.entries<number>(d.difficulty).map(([k, v]) => <Chip key={k}>{k} × {v}</Chip>)}</div>
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ ⑥ export (B8)
function ExportTab() {
  const { data: d, error } = useApi<any>("/v6/export/harbor.json");
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Loading />;
  return (
    <div className="space-y-4">
      <Card title="Harbor 风格导出" sub={d.note} right={<a className="btn btn-primary" href={`${API}/api/v6/export/harbor.json`} download="v6_tasks_harbor.json">⬇ 下载 JSON</a>}>
        <div className="text-[13px] muted mb-2">{d.count} 个任务 · 隐藏测试集 {d.hidden_excluded} 条已排除 · 每个任务含 instruction / environment / tests（Rubric）/ reward / trajectories</div>
        {d.tasks[0] ? <pre className="text-[11.5px] whitespace-pre-wrap rounded-lg p-3 max-h-[520px] overflow-auto" style={{ background: "var(--panel-2)" }}>
          {JSON.stringify(d.tasks[0], null, 2)}</pre> : <Empty>还没有 V6 任务可导出。</Empty>}
      </Card>
    </div>
  );
}
