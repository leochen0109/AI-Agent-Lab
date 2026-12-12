"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 任务与分类
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { B1Flow } from "@/components/V6Line";
import TasksLegacy from "@/components/legacy/TasksLegacy";
import RequirementsLegacy from "@/components/legacy/RequirementsLegacy";
import TaxonomyLegacy from "@/components/legacy/TaxonomyLegacy";
import { VideoTaxonomy } from "@/components/VideoTaxonomy";

type K = "flow" | "tree" | "tasks" | "reqs" | "legacy-tree";
// V6.1: the tax-v2 tree is legacy (still opens with ?tab=legacy-tree, not listed)
const TABS: [K, string][] = [["flow", "五步演示流"], ["tree", "视频 Taxonomy"], ["tasks", "任务列表"], ["reqs", "需求语料"]];

export default function Page() {
  const q = useQuery();
  const tab = ((q.get("tab") as K) || "flow");
  const setTab = (t: K) => setQuery({ tab: t === "flow" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="任务与分类" sub="B1：真实需求 → 视频 Taxonomy（10 个一级域、56 个叶子）→ 主叶子和其他叶子 → 各叶子数量和缺口 → 针对缺口派生新任务" />
      <div className="mb-4" data-testid="page-tabs"><Tabs value={TABS.some(([k]) => k === tab) ? tab : "flow"} onChange={setTab} items={TABS} /></div>
      {tab === "flow" && <B1Flow />}
      {tab === "tasks" && <TasksLegacy />}
      {tab === "reqs" && <RequirementsLegacy />}
      {tab === "tree" && <VideoTaxonomy />}
      {tab === "legacy-tree" && <TaxonomyLegacy />}
    </div>
  );
}
