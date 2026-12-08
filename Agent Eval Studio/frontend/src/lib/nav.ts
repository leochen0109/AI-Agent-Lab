// 2026-12-08 IA restructure: grouped by the job people come to do (build and label data, evaluate models and agent
// versions, diagnose and iterate). Old routes keep working; "also" lists the pages a nav item stays active on.
export const NAV: { group: string; items: [string, string, string, string[]?][] }[] = [
  { group: "", items: [["/", "Overview", "M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM9 9h4v4H9z"]] },
  { group: "Data & labeling", items: [
    ["/tasks/", "Requirements & tasks", "M3 4h10M3 8h10M3 12h6", ["/requirements", "/taxonomy"]],
    ["/labeling/", "Data labeling", "M2.5 4h8v8h-8zM10.5 7l3-2v6l-3-2", ["/reviews"]],
    ["/rubrics/", "Rubrics", "M3 3.5h10v9H3zM5.5 6.5l1.2 1.2 2.3-2.4M5.5 10h5"],
    ["/datasets/", "Dataset versions", "M3 4.5c0-1 2.2-1.8 5-1.8s5 .8 5 1.8v7c0 1-2.2 1.8-5 1.8s-5-.8-5-1.8zM3 4.5c0 1 2.2 1.8 5 1.8s5-.8 5-1.8M3 8c0 1 2.2 1.8 5 1.8S13 9 13 8"],
  ] },
  { group: "Evaluation & benchmarks", items: [
    ["/models/", "Model evaluation", "M2.5 12.5h11M4 12.5V7M7 12.5V4M10 12.5V8.5M13 12.5V5.5"],
    ["/benchmarks/", "Agent version comparison", "M3 13V8M6.5 13V4M10 13V7M13.5 13V2.5", ["/workflow"]],
    ["/playground/", "Live debugging", "M5 3l8 5-8 5z"],
  ] },
  { group: "Diagnose & iterate", items: [
    ["/executions/", "Executions", "M3 8h3l2-4 2 8 2-4h1"],
    ["/failures/", "Failure attribution", "M8 2.5l6 10.5H2zM8 6.5v3M8 11v.2"],
    ["/improvements/", "Improvement loop", "M3 11l3.5-3.5 2.5 2.5L13.5 5M10 5h3.5v3.5"],
  ] },
];

/** The group and label of the sidebar item a route belongs to (the Guided Demo follows the sidebar top to bottom). */
export function navOf(href: string): { group: string; label: string } {
  for (const g of NAV) for (const [h, label] of g.items) if (h === href) return { group: g.group, label };
  return { group: "", label: "" };
}
