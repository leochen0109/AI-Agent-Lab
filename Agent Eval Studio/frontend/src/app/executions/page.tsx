"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 任务执行
import {BranchStatus} from "@/components/MainlineStudio";
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { RunList, RunStart } from "@/components/V6Line";

type K = "start" | "list";
const TABS: [K, string][] = [["start", "发起运行"], ["list", "执行记录"]];

export default function Page() {
  const q = useQuery();
  const tab = ((q.get("tab") as K) || "start");
  const setTab = (t: K) => setQuery({ tab: t === "start" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="万镜 Agent 环境" sub="复现产品 Agent 作为跑测考场，沉淀真实成片与执行轨迹" />
      <BranchStatus/>
      <div className="mb-4" data-testid="page-tabs"><Tabs value={TABS.some(([k]) => k === tab) ? tab : "start"} onChange={setTab} items={TABS} /></div>
      {tab === "start" && <RunStart />}
      {tab === "list" && <RunList />}
    </div>
  );
}
