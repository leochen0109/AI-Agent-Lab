// Core Mainline (4 items) + Collapsible Branches (3 items)
export const NAV: { group: string; items: [string, string, string, string[]?][] }[] = [
  { group: "核心主线 · 高质量 Task 生成", items: [
    ["/", "总览", "M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM9 9h4v4H9z"],
    ["/tasks/", "任务生成树 · Taxonomy", "M3 4h10M3 8h10M3 12h6", ["/requirements", "/taxonomy"]],
    ["/rubrics/", "自动评分标准 · Rubrics", "M3 3.5h10v9H3zM5.5 6.5l1.2 1.2 2.3-2.4M5.5 10h5"],
    ["/scaling/", "规模化增广 · Scaling", "M2.5 12.5h11M4 10V7M8 10V4.5M12 10V2.5"],
  ] },
  { group: "支线 · 环境跑测与下游", items: [
    ["/executions/", "万镜 Agent 环境", "M5 3l8 5-8 5z", ["/playground"]],
    ["/labeling/", "标注与归因", "M2.5 4h8v8h-8zM10.5 7l3-2v6l-3-2", ["/reviews", "/failures"]],
    ["/datasets/", "数据集交付", "M3 4.5c0-1 2.2-1.8 5-1.8s5 .8 5 1.8v7c0 1-2.2 1.8-5 1.8s-5-.8-5-1.8zM3 4.5c0 1 2.2 1.8 5 1.8s5-.8 5-1.8M3 8c0 1 2.2 1.8 5 1.8S13 9 13 8", ["/models"]],
  ] },
];

/** The group and label of the sidebar item a route belongs to (the Guided Demo follows the sidebar top to bottom). */
export function navOf(href: string): { group: string; label: string } {
  for (const g of NAV) for (const [h, label] of g.items) if (h === href) return { group: g.group, label };
  return { group: "", label: "" };
}
