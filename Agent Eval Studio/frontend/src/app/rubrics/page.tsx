"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 评分标准
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { B2Rubric } from "@/components/V6Line";
import RubricsLegacy from "@/components/legacy/RubricsLegacy";

type K = "dyn" | "list";
const TABS: [K, string][] = [["dyn", "动态评分标准"], ["list", "全部评分标准"]];

export default function Page() {
  const q = useQuery();
  const tab = ((q.get("tab") as K) || "dyn");
  const setTab = (t: K) => setQuery({ tab: t === "dyn" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="评分标准" sub="B2：任务的主类别和辅类别 → 决定检查哪些方面 → 硬性和软性评分项、权重和理由；不同主类别的评分重点不同" />
      <div className="mb-4" data-testid="page-tabs"><Tabs value={TABS.some(([k]) => k === tab) ? tab : "dyn"} onChange={setTab} items={TABS} /></div>
      {tab === "dyn" && <B2Rubric />}
      {tab === "list" && <RubricsLegacy />}
    </div>
  );
}
