// 2026-12-12 V6 Rev 4 (产品优化方案 第三章): six Chinese pages, top to bottom is the demo order.
// Hidden from the sidebar (routes still open by URL): Agent 版本对比 (/benchmarks), 改进闭环 (/improvements), 模型测评 (/models),
// 后训练闭环 (/posttrain, folded into the pages below), 实时调试 (/playground), 失败归因 (/failures, now a tab of 数据标注).
export const NAV: { group: string; items: [string, string, string, string[]?][] }[] = [
  { group: "", items: [["/", "总览", "M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM9 9h4v4H9z"]] },
  { group: "后训练数据闭环", items: [
    ["/tasks/", "任务与分类", "M3 4h10M3 8h10M3 12h6", ["/requirements", "/taxonomy"]],
    ["/rubrics/", "评分标准", "M3 3.5h10v9H3zM5.5 6.5l1.2 1.2 2.3-2.4M5.5 10h5"],
    ["/executions/", "任务执行", "M5 3l8 5-8 5z", ["/playground"]],
    ["/labeling/", "数据标注", "M2.5 4h8v8h-8zM10.5 7l3-2v6l-3-2", ["/reviews", "/failures"]],
    ["/datasets/", "数据集与交付", "M3 4.5c0-1 2.2-1.8 5-1.8s5 .8 5 1.8v7c0 1-2.2 1.8-5 1.8s-5-.8-5-1.8zM3 4.5c0 1 2.2 1.8 5 1.8s5-.8 5-1.8M3 8c0 1 2.2 1.8 5 1.8S13 9 13 8", ["/models"]],
  ] },
];

/** The group and label of the sidebar item a route belongs to (the Guided Demo follows the sidebar top to bottom). */
export function navOf(href: string): { group: string; label: string } {
  for (const g of NAV) for (const [h, label] of g.items) if (h === href) return { group: g.group, label };
  return { group: "", label: "" };
}
