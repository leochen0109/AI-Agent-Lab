"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 数据集与交付
import {Rollouts} from "@/components/Pdsa";
import {BranchStatus} from "@/components/MainlineStudio";
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { DatasetPanel, HarborPanel } from "@/components/V6Line";

type K = "rl" | "ver" | "harbor";
const TABS: [K, string][] = [["ver", "数据集版本"], ["rl","轨迹排名与奖励"], ["harbor", "Harbor 交付演示"]];

export default function Page() {
  const q = useQuery();
  const tab = ((q.get("tab") as K) || "ver");
  const setTab = (t: K) => setQuery({ tab: t === "ver" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="数据集与交付" sub="正式数据集、规划轨迹与奖励排名、Harbor 交付包" />
      <BranchStatus/>
      <div className="mb-4" data-testid="page-tabs"><Tabs value={TABS.some(([k]) => k === tab) ? tab : "ver"} onChange={setTab} items={TABS} /></div>
      {tab === "rl" && <Rollouts />}
      {tab === "ver" && <DatasetPanel />}
      {tab === "harbor" && <HarborPanel />}
    </div>
  );
}
