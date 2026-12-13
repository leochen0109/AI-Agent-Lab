"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 评分标准
import {Audit} from "@/components/Pdsa";
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { B2Rubric } from "@/components/V6Line";


type K = "dyn" | "audit";
const TABS: [K, string][] = [["dyn", "动态评分标准"], ["audit","抽样复核"]];

export default function Page() {
  const q = useQuery();
  const tab: K = q.get("tab") === "audit" ? "audit" : "dyn";
  const setTab = (t: K) => setQuery({ tab: t === "dyn" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="自动评分标准 · Rubrics" sub="按主/次叶子与内容形式动态装配 100 分标准，跨任务对照与全局抽样复核" />
      <div className="mb-4" data-testid="page-tabs"><Tabs value={tab} onChange={setTab} items={TABS} /></div>
      {tab === "dyn" && <B2Rubric />}
      {tab === "audit" && <Audit />}
    </div>
  );
}
