"use client";
// V6 six-page navigation (产品优化方案 第三章): 任务与分类. V6.2 (Spec 11): the task list is the V6 list with an in-page detail
// drawer; old addresses (/tasks/?id=…, ?category=, ?requirement_id=, ?tab=reqs) land on the right tab; the demo step is in the URL.
import React from "react";
import Link from "next/link";
import { PageHead, Tabs } from "@/components/ui";
import { setQuery, useQuery } from "@/lib/api";
import { B1Flow } from "@/components/V6Line";
import TaxonomyLegacy from "@/components/legacy/TaxonomyLegacy";
import { VideoTaxonomy } from "@/components/VideoTaxonomy";
import { TaskListV6 } from "@/components/V6Tasks";

type K = "tree" | "tasks" | "flow" | "legacy-tree";
const TABS: [K, string][] = [["tree", "视频 Taxonomy"], ["tasks", "任务列表"]];
// only the tab's own parameters survive a tab switch
const OWN = ["step", "id", "q", "dom", "leaf", "form", "src", "st", "film", "ds", "category", "requirement_id"];

function resolveTab(q: URLSearchParams): K {
  const t = q.get("tab");
  if (t === "reqs") return "flow";                            // 需求语料 is step 1 of the demo flow now
  if (t === "tree" || t === "tasks" || t === "flow" || t === "legacy-tree") return t;
  if (q.get("step")) return "flow";
  if (q.get("id") || q.get("category") || q.get("requirement_id")) return "tasks";   // old task links
  return "tree";
}

export default function Page() {
  const q = useQuery();
  const tab = resolveTab(q);
  const setTab = (t: K) => setQuery({ tab: t === "tree" ? null : t, ...Object.fromEntries(OWN.map((k) => [k, null])) }, false);
  return (
    <div className="fade-in">
      <PageHead title="任务生成树 · Taxonomy" sub="10 个一级域 · 56 个叶子覆盖全景、全量任务列表与缺口派生治理" />
      <div className="mb-4 flex items-center gap-3" data-testid="page-tabs">
        <Tabs value={tab} onChange={setTab} items={TABS} />
        {tab === "legacy-tree" && <span className="text-[12px] faint">旧分类 tax-v1/v2（只读，已由视频 Taxonomy 取代）· <Link className="underline" href="/tasks/">回到视频 Taxonomy</Link></span>}
      </div>
      {q.ready && tab === "tree" && <VideoTaxonomy />}
      {q.ready && tab === "tasks" && <TaskListV6 />}
      {q.ready && tab === "flow" && <B1Flow />}
      {q.ready && tab === "legacy-tree" && <TaxonomyLegacy />}
    </div>
  );
}
