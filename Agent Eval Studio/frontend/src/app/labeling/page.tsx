"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 数据标注
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { AttributionPanel, LabelPanel } from "@/components/V6Line";
import LabelingLegacy from "@/components/legacy/LabelingLegacy";

type K = "auto" | "attr" | "manual";
const TABS: [K, string][] = [["auto", "自动标注与复核"], ["attr", "失败归因统计"], ["manual", "人工标注入口"]];

export default function Page() {
  const q = useQuery();
  const raw = q.get("tab") || "";
  const legacy = ["task","reference","stage","review","spot"].includes(raw);
  const tab: K = legacy ? "manual" : raw === "manual" || raw === "attr" ? raw : "auto";
  React.useEffect(() => {
    if (legacy) setQuery({tab:"manual", ltab:["reference","stage"].includes(raw) ? raw : "task"});
  }, [raw, legacy]);
  const setTab = (t: K) => setQuery({ tab: t === "auto" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="数据标注" sub="B3 后半：三层漏斗自动标注 → AI 复核（Demo 阶段替代人工复核，人工入口保留）→ 失败归因" />
      <div className="mb-4" data-testid="page-tabs"><Tabs value={TABS.some(([k]) => k === tab) ? tab : "auto"} onChange={setTab} items={TABS} /></div>
      {tab === "auto" && <LabelPanel />}
      {tab === "attr" && <AttributionPanel />}
      {tab === "manual" && <LabelingLegacy />}
    </div>
  );
}
