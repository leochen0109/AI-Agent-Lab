"use client";
import React from "react";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { ErrorBox, Loading } from "./ui";
import "./mainline.css";

const endpoint = "/line/studio/";

export function BranchStatus() {
  const { data } = useApi<any>(endpoint + "state");
  if (!data || data.films) return null;
  return (
    <aside className="ml-empty">
      <b>{data.runs ? "已保留执行记录，未找到本地成片" : "独立模式 · 暂无本地成片"}</b>
      <p>接入万镜 Agent 并导入成片后可查看视频与标注；主线（Taxonomy / Rubrics / Scaling）不受影响。</p>
      <Link href="/">返回总览 ↗</Link>
    </aside>
  );
}

export default function MainlineStudio() {
  const q = useApi<any>(endpoint + "state");
  const meta = useApi<any>("/meta", 30000);
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return <Loading label="加载中" />;
  const d = q.data;
  const connected = !!meta.data?.video_agent?.ok;
  const leaves = d.domains.flatMap((dom: any) => dom.leaves);
  const covered = leaves.filter((x: any) => d.counts[x.id]).length;
  const gaps = leaves.length - covered;

  return (
    <div className="ml-studio" data-testid="overview-v6">
      <header className="ml-row">
        <div>
          <small>PDSA STUDIO</small>
          <h1>后训练数据自动化生产总览</h1>
          <p>少量真实 User Query → 通过 Taxonomy 分类树与自动化 Rubrics 规模化产出高质量 Task，再交给下游环境跑测与标注</p>
        </div>
        <Link href="/executions/" className="ml-status">
          {connected ? "万镜 Agent 已连接" : "独立模式"}
          {d.runs ? ` · ${d.runs} 条轨迹` : ""} ↗
        </Link>
      </header>

      {/* Core Mainlines */}
      <section data-demo-target="v6-kpis">
        <div className="ml-sec-head">
          <b>核心主线 · 高质量 Task 生成器</b>
          <Link href="/scaling/" className="btn btn-sm btn-primary">进入 Scaling 演示（1 种子 → 10 候选 → 高质量 Task） →</Link>
        </div>
        <div className="ml-trio" data-demo-target="v6-flow">
          <Link href="/tasks/" className="ml-card-link">
            <small className="ml-tag">主线 ① · TAXONOMY</small>
            <h2>任务生成树 ↗</h2>
            <p><b>{d.domains.length} 个一级域 · {leaves.length} 个叶子</b>（已覆盖 {covered} · 缺口 {gaps}），明确任务分布与扩充方向。</p>
          </Link>
          <Link href="/rubrics/" className="ml-card-link">
            <small className="ml-tag">主线 ② · RUBRICS</small>
            <h2>自动评分标准 ↗</h2>
            <p>纯代码确定性规则自动生成 <b>100 分专属标准</b>，人工仅需做抽样 Review，无需重新出题。</p>
          </Link>
          <Link href="/scaling/" className="ml-card-link">
            <small className="ml-tag">主线 ③ · SCALING</small>
            <h2>规模化增广漏斗 ↗</h2>
            <p>1 条种子 Query → 批量生成 <b>10 条候选</b> → 门禁淘汰低质样本 → 产出 <b>2–3 个完整高质量 Task</b>。</p>
          </Link>
        </div>
      </section>

      {/* Branches */}
      <section className="ml-branches" data-demo-target="v6-skills">
        <div className="ml-branch-label">
          可选支线 · 下游落地（上游造出高质量 Task 后 → 进环境跑出 Trajectory 轨迹 → 按 Rubric 产出 Annotation 交付算法）
        </div>
        <div className="ml-trio">
          <Link href="/executions/" className="ml-branch-card">
            <small>支线 ① · Environment</small>
            <b>万镜 Agent 环境 ↗</b>
            <p>复现产品 Agent 作为跑测考场，沉淀成片与完整轨迹</p>
          </Link>
          <Link href="/labeling/" className="ml-branch-card">
            <small>支线 ② · Annotation</small>
            <b>标注与归因 ↗</b>
            <p>三层标注漏斗抓穿帮，区分 Agent 流程与底层模型责任</p>
          </Link>
          <Link href="/datasets/" className="ml-branch-card">
            <small>支线 ③ · Delivery</small>
            <b>数据集交付 ↗</b>
            <p>正式数据集建版、多轨迹排序与 Harbor 标准交付包</p>
          </Link>
        </div>
      </section>
    </div>
  );
}
