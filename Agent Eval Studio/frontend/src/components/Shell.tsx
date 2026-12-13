"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import React, { useEffect, useState } from "react";
import { useApi } from "@/lib/api";
import { LangProvider, useT } from "@/lib/i18n";
import { GuidedDemoButton, GuidedDemoProvider, useGuidedDemo } from "@/components/GuidedDemo";
import { NAV } from "@/lib/nav";

function NavIcon({ d }: { d: string }) {
  return <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round"><path d={d} /></svg>;
}

export function Shell({ children }: { children: React.ReactNode }) {
  return <LangProvider><GuidedDemoProvider><ShellInner>{children}</ShellInner></GuidedDemoProvider></LangProvider>;
}

function ShellInner({ children }: { children: React.ReactNode }) {
  const tr = useT();
  const path = usePathname() || "/";
  const { activeNav } = useGuidedDemo();
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [navOpen, setNavOpen] = useState(false);
  useEffect(() => { setNavOpen(false); }, [path]);
  const meta = useApi("/meta", 15000);
  const branch=NAV[1].items.some(([href,,,also])=>[href,...(also||[])].some(h=>path.startsWith(h.replace(/\/$/,""))));
  const [expanded,expand]=useState(branch);
  useEffect(()=>{if(branch) expand(true)},[branch]);
  const reviews=useApi<any>(expanded?"/line/runs":null,30000);
  const pendingReviews=(reviews.data?.runs||[]).filter((r:any)=>!r.demo&&r.has_film&&!r.excluded&&r.label_status==="needs_review").length;

  useEffect(() => {
    const t = (localStorage.getItem("ldps-theme-v62") as any) || "light";
    setTheme(t);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("ldps-theme-v62", theme); } catch {}
  }, [theme]);

  const active = (href: string, also: string[] = []) => (href === "/" ? path === "/"
    : [href.replace(/\/$/, ""), ...also].some((h) => path.startsWith(h)));
  const m = meta.data;
  const agentOk = m?.video_agent?.ok;

  return (
    <div className="min-h-screen flex">
      {/* below md the sidebar is a drawer opened from a top bar, so a phone-width page keeps its full width */}
      {navOpen && <div className="fixed inset-0 z-30 bg-black/40 md:hidden" onClick={() => setNavOpen(false)} data-testid="nav-backdrop" />}
      <aside className={`w-[240px] shrink-0 border-r hair fixed md:sticky top-0 left-0 z-40 h-screen flex flex-col transition-transform md:translate-x-0 ${navOpen ? "translate-x-0" : "-translate-x-full"}`}
        style={{ background: "var(--panel)" }} data-testid="sidebar">
        <div className="px-4 h-14 flex items-center gap-2.5 border-b hair">
          <div className="w-8 h-8 rounded-lg grid place-items-center text-[14px] font-bold" style={{ background: "var(--accent)", color: "var(--accent-ink)" }}>P</div>
          <div className="leading-tight">
            <div className="text-[13.5px] font-semibold tracking-[-0.01em]">PDSA Studio</div>
            <div className="text-[11.5px] faint">Agent 后训练数据生产平台</div>
          </div>
        </div>
        <div className="px-2.5 pt-3"><GuidedDemoButton className="btn btn-sm w-full justify-center demo-trigger" testId="demo-open-sidebar" /></div>
        <nav className="flex-1 overflow-y-auto scroll-thin px-2.5 py-3 space-y-4">
          {NAV.map((g,i) => (
            <div key={g.group}>
              {i===0 ? <div className="px-2 mb-1 text-[12px] font-semibold">{g.group}</div> :
                <button className="px-2 mb-1 text-[12px] faint h-8" aria-expanded={expanded} onClick={()=>expand(!expanded)}>{expanded?"▾":"▸"} {g.group}</button>}
              {(i===0||expanded) && g.items.map(([href, label, d, also]) => (
                <Link key={href} href={href} className="flex items-center gap-2.5 px-2.5 h-9 rounded-md text-[13.5px] transition-colors hover:bg-[var(--panel-2)]"
                  data-testid={`nav-${href.replace(/\//g, "") || "overview"}`} data-demo-nav={activeNav === href ? "on" : undefined}
                  style={{ ...(active(href, also) ? { background: "var(--accent-soft)", color: "var(--accent)", fontWeight: 600 } : { color: "var(--ink-2)" }),
                    ...(activeNav === href ? { boxShadow: "0 0 0 2px var(--accent)" } : {}) }}>
                  <NavIcon d={d} />
                  <span className="flex-1">{tr(label)}</span>
                  {href==="/labeling/" && pendingReviews > 0 && (
                    <span className="text-[11px] num px-1.5 rounded-full" data-testid="nav-review-count" style={{ background: "var(--panel-2)", color: "var(--ink-3)" }}>{pendingReviews}</span>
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
            <span className="muted">运行环境：{agentOk?"万镜 Agent 已连接":"独立模式"}</span>
          </div>
          <div className="flex items-center gap-2">
            <span className="dot" style={{ background: m?.llm_available ? "var(--good)" : "var(--ink-3)" }} />
            <span className="muted">{tr("Qwen LLM / VLM judge")}</span>
            <span className="ml-auto faint">{m ? tr(m.llm_available ? "on" : m.offline ? "offline" : "no key") : "…"}</span>
          </div>
          <div className="flex items-center justify-between pt-1">
            <span className="faint mono text-[11px]">{m?.platform_version ? `v${m.platform_version}` : ""} · {m?.database ?? ""}</span>
            <span className="flex items-center gap-1">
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
          <span className="text-[13px] font-semibold">PDSA Studio</span>
        </div>
        <div className="max-w-[1440px] mx-auto px-4 md:px-7 py-6">{children}</div>
      </main>
    </div>
  );
}
