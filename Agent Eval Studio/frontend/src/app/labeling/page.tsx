"use client";
// V6 Rev 4 six-page navigation (产品优化方案 第三章): 数据标注
import {Audit} from "@/components/Pdsa";
import {BranchStatus} from "@/components/MainlineStudio";
import React from "react";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { AttributionPanel, LabelPanel } from "@/components/V6Line";
import LabelingLegacy from "@/components/legacy/LabelingLegacy";

type K = "audit" | "auto" | "attr" | "manual";
const TABS: [K, string][] = [["auto", "自动标注与复核"], ["attr", "失败归因统计"], ["manual", "人工标注入口"], ["audit","模型校准"]];

export default function Page() {
  const q = useQuery();
  const raw = q.get("tab") || "";
  const legacy = ["human","task","reference","stage","review","spot"].includes(raw);
  const tab: K = legacy ? "manual" : raw === "manual" || raw === "attr" || raw === "audit" ? raw : "auto";
  React.useEffect(() => {
    if (legacy) setQuery({tab:"manual", ltab:["reference","stage"].includes(raw) ? raw : "task"});
  }, [raw, legacy]);
  const setTab = (t: K) => setQuery({ tab: t === "auto" ? null : t }, true);
  return (
    <div className="fade-in">
      <PageHead title="数据标注结果 · Annotation" sub="三要素跑测产出 · 自动标注、人工抽检、模型校准与失败归因" />
      <BranchStatus/>
      <div className="mb-4" data-testid="page-tabs"><Tabs value={TABS.some(([k]) => k === tab) ? tab : "auto"} onChange={setTab} items={TABS} /></div>
      {tab === "auto" && <LabelPanel />}
      {tab === "attr" && <AttributionPanel />}
      {tab === "manual" && <LabelingLegacy />}
      {tab === "audit" && <Audit labels/>}
    </div>
  );
}
