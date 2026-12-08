"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import React, { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import { LangProvider, useLang, useT } from "@/lib/i18n";
import { GuidedDemoButton, GuidedDemoProvider } from "@/components/GuidedDemo";

// 2026-12-08 IA restructure: grouped by the job people come to do (build and label data, evaluate models and agent
// versions, diagnose and iterate). Old routes keep working; "also" lists the pages a nav item stays active on.
const NAV: { group: string; items: [string, string, string, string[]?][] }[] = [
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

function NavIcon({ d }: { d: string }) {
  return <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round"><path d={d} /></svg>;
}

export function Shell({ children }: { children: React.ReactNode }) {
  return <LangProvider><GuidedDemoProvider><ShellInner>{children}</ShellInner></GuidedDemoProvider></LangProvider>;
}

function ShellInner({ children }: { children: React.ReactNode }) {
  const { lang, setLang } = useLang();
  const tr = useT();
  const path = usePathname() || "/";
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [navOpen, setNavOpen] = useState(false);
  useEffect(() => { setNavOpen(false); }, [path]);
  const meta = useApi("/meta", 15000);
  const reviews = useApi<any[]>("/reviews", 10000);
  // 2026-12-08 cleanup: the badge counts the release in focus; legacy V4 items wait behind the toggle on /reviews/
  const pendingReviews = (reviews.data || []).filter((r) => !r.legacy).length;

  useEffect(() => {
    const t = (localStorage.getItem("ldps-theme") as any) || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    setTheme(t);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("ldps-theme", theme); } catch {}
  }, [theme]);

  const active = (href: string, also: string[] = []) => (href === "/" ? path === "/"
    : [href.replace(/\/$/, ""), ...also].some((h) => path.startsWith(h)));
  const m = meta.data;
  const agentOk = m?.video_agent?.ok;

  return (
    <div className="min-h-screen flex">
      {/* below md the sidebar is a drawer opened from a top bar, so a phone-width page keeps its full width */}
      {navOpen && <div className="fixed inset-0 z-30 bg-black/40 md:hidden" onClick={() => setNavOpen(false)} data-testid="nav-backdrop" />}
      <aside className={`w-[232px] shrink-0 border-r hair fixed md:sticky top-0 left-0 z-40 h-screen flex flex-col transition-transform md:translate-x-0 ${navOpen ? "translate-x-0" : "-translate-x-full"}`}
        style={{ background: "var(--panel)" }} data-testid="sidebar">
        <div className="px-4 h-14 flex items-center gap-2.5 border-b hair">
          <div className="w-7 h-7 rounded-lg grid place-items-center text-white text-[13px] font-bold" style={{ background: "linear-gradient(135deg,var(--accent),var(--s7))" }}>E</div>
          <div className="leading-tight">
            <div className="text-[13.5px] font-semibold tracking-[-0.01em]">Agent Eval Studio</div>
            <div className="text-[11px] faint">LLM Data Processing Solution</div>
          </div>
        </div>
        <div className="px-2.5 pt-3"><GuidedDemoButton className="btn btn-sm w-full justify-center demo-trigger" testId="demo-open-sidebar" /></div>
        <nav className="flex-1 overflow-y-auto scroll-thin px-2.5 py-3 space-y-4">
          {NAV.map((g) => (
            <div key={g.group}>
              {g.group && <div className="px-2 mb-1 text-[11px] font-medium uppercase tracking-[.06em] faint">{tr(g.group)}</div>}
              {g.items.map(([href, label, d, also]) => (
                <Link key={href} href={href} className="flex items-center gap-2.5 px-2 h-8 rounded-md text-[13px] transition-colors"
                  data-testid={`nav-${href.replace(/\//g, "") || "overview"}`} style={active(href, also) ? { background: "var(--accent-soft)", color: "var(--accent)", fontWeight: 600 } : { color: "var(--ink-2)" }}>
                  <NavIcon d={d} />
                  <span className="flex-1">{tr(label)}</span>
                  {label === "Data labeling" && pendingReviews > 0 && (
                    <span className="text-[11px] num px-1.5 rounded-full" data-testid="nav-review-count" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>{pendingReviews}</span>
                  )}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        <div className="p-3 border-t hair space-y-2 text-[12px]">
          <Link href="/settings/" data-testid="nav-settings" className="flex items-center gap-2 px-1 h-7 rounded-md hover:bg-[var(--panel-2)]"
            style={active("/settings/") ? { color: "var(--accent)", fontWeight: 600 } : { color: "var(--ink-2)" }}>
            <NavIcon d="M8 5.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5zM8 1.8v1.7M8 12.5v1.7M1.8 8h1.7M12.5 8h1.7M3.6 3.6l1.2 1.2M11.2 11.2l1.2 1.2M3.6 12.4l1.2-1.2M11.2 4.8l1.2-1.2" />
            <span>{tr("Settings")}</span></Link>
          <div className="flex items-center gap-2" title={m?.video_agent?.url}>
            <span className="dot" style={{ background: agentOk ? "var(--good)" : "var(--ink-3)" }} />
            <span className="muted">{tr("Real agent (万镜)")}</span>
            <span className="ml-auto faint">{tr(agentOk ? "online" : "offline")}</span>
          </div>
          <div className="flex items-center gap-2">
            <span className="dot" style={{ background: m?.llm_available ? "var(--good)" : "var(--ink-3)" }} />
            <span className="muted">{tr("Qwen LLM / VLM judge")}</span>
            <span className="ml-auto faint">{m ? tr(m.llm_available ? "on" : m.offline ? "offline" : "no key") : "…"}</span>
          </div>
          <div className="flex items-center justify-between pt-1">
            <span className="faint mono text-[11px]">{m?.platform_version ? `v${m.platform_version}` : ""} · {m?.database ?? ""}</span>
            <span className="flex items-center gap-1">
              <button className="btn btn-sm btn-ghost" onClick={() => setLang(lang === "zh" ? "en" : "zh")} title={tr("Language")} aria-label={tr("Language")}>
                {lang === "zh" ? "EN" : "中文"}
              </button>
            <button className="btn btn-sm btn-ghost" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} title={tr("Toggle theme")} aria-label={tr("Toggle theme")}>
              {theme === "dark" ? "☀" : "☾"}
            </button>
            </span>
          </div>
        </div>
      </aside>
      <main className="flex-1 min-w-0">
        <div className="md:hidden sticky top-0 z-20 h-12 px-3 flex items-center gap-2 border-b hair" style={{ background: "var(--panel)" }}>
          <button className="btn btn-sm btn-ghost" onClick={() => setNavOpen(!navOpen)} aria-label={tr("Menu")} aria-expanded={navOpen} data-testid="nav-toggle">☰</button>
          <span className="text-[13px] font-semibold">Agent Eval Studio</span>
        </div>
        <div className="max-w-[1440px] mx-auto px-4 md:px-7 py-6">{children}</div>
      </main>
    </div>
  );
}
