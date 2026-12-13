"use client";
import React, { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { api, useApi } from "@/lib/api";
import { ErrorBox, Loading, PageHead } from "./ui";
import "./mainline.css";

const endpoint = "/line/studio/";
const post = (path: string, body: any) => api(endpoint + path, { body });
const palette = ["#14796c", "#d48034", "#446db3", "#9272bb", "#c0577a", "#73903c"];

export default function ScalingStudio() {
  const q = useApi<any>(endpoint + "state");
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return <Loading label="加载中" />;
  return <ScalingInner d={q.data} />;
}

function ScalingInner({ d }: { d: any }) {
  const leaves = d.domains.flatMap((dom: any) => dom.leaves.map((x: any) => ({ ...x, domain: dom })));
  const leafName = (id: string) => {
    const found = leaves.find((x: any) => x.id === id);
    return found ? `${found.domain.name} · ${found.name}` : "未分类";
  };
  const formName = (id: string) => d.forms.find((f: any) => f.id === id)?.name || "剧情";

  const [query, setQuery] = useState<string>(d.examples[0] || "");
  const [res, setRes] = useState<any>(null);
  const [filter, setFilter] = useState<"all" | "pass" | "fail">("all");
  const [activeIndex, setActiveIndex] = useState<number>(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | undefined>();
  const didInit = useRef(false);

  async function runScale(promptText: string) {
    if (!promptText.trim()) return;
    setBusy(true);
    setError(undefined);
    try {
      const data = await post("scale", { prompt: promptText });
      setRes(data);
      setFilter("all");
      const firstPass = data.tasks?.[0]?.index || 1;
      setActiveIndex(firstPass);
    } catch (e: any) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (didInit.current || !d.examples[0]) return;
    didInit.current = true;
    runScale(d.examples[0]);
  }, [d.examples]);

  const list = (res?.candidates || []).filter((x: any) =>
    filter === "pass" ? x.passed : filter === "fail" ? !x.passed : true
  );
  const current = (res?.candidates || []).find((x: any) => x.index === activeIndex) || list[0];
  const blocks = current?.rubric ? Object.entries<number>(current.rubric.blocks) : [];

  return (
    <div className="ml-studio fade-in" data-testid="scaling-studio">
      <PageHead
        title="规模化增广 · Scaling"
        sub="1 条种子 Query → Taxonomy 批量生成 10 条候选 → 4 重门禁与 Rubric 筛选 → 产出带完整评分标准的高质量 Task（而不只是 Prompt）"
      />

      {/* Input Seed */}
      <article className="ml-box" data-demo-target="scaling-input">
        <div className="ml-row ml-flow-head">
          <b>输入种子 User Query（可随时改字或切换示例，不依赖本机视频）</b>
          <div className="ml-row">
            {d.examples.slice(0, 3).map((p: string, i: number) => (
              <button
                key={p}
                className={"btn btn-sm " + (query === p ? "btn-primary" : "")}
                disabled={busy}
                onClick={() => { setQuery(p); runScale(p); }}
              >
                {["第七晚 · 剧情", "无线耳机 · 推广", "向日葵 · 纪实"][i]}
              </button>
            ))}
          </div>
        </div>
        <div className="ml-row" style={{ marginTop: 10 }}>
          <textarea
            className="textarea"
            aria-label="种子 Query"
            rows={2}
            maxLength={2000}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button className="btn btn-primary" disabled={busy || !query.trim()} onClick={() => runScale(query)}>
            {busy ? "筛选中…" : "生成 10 条候选并筛选 →"}
          </button>
        </div>
        <ErrorBox error={error} />
      </article>

      {/* Funnel Summary Bar */}
      {res && (
        <section className="ml-funnel" data-demo-target="scaling-funnel">
          <div>
            <small>01 种子落树</small>
            <strong>1</strong>
            <span>{res.seed.leaf_name} · {res.seed.form_name}</span>
          </div>
          <div>
            <small>02 批量候选</small>
            <strong>{res.total}</strong>
            <span>基于 Taxonomy 衍生</span>
          </div>
          <div className="warn">
            <small>03 门禁淘汰</small>
            <strong>{res.rejected_count}</strong>
            <span>
              {Object.entries(res.reject_summary || {}).map(([k, v]) => `${k}×${v}`).join(" · ")}
            </span>
          </div>
          <div className="good">
            <small>04 高质量 Task</small>
            <strong>{res.passed_count}</strong>
            <span>Prompt + Taxonomy + 100 分 Rubric</span>
          </div>
        </section>
      )}

      {/* Split: 10 Candidates List + Selected Task Detail */}
      {res && (
        <div className="ml-split" data-demo-target="scaling-detail">
          {/* Left: 10 Candidates */}
          <article className="ml-box">
            <div className="ml-row ml-flow-head" style={{ marginBottom: 4 }}>
              <b>候选筛选明细（{res.total} 条）</b>
              <div className="ml-row">
                <button className={"btn btn-sm " + (filter === "all" ? "btn-primary" : "")} onClick={() => setFilter("all")}>全部 {res.total}</button>
                <button className={"btn btn-sm " + (filter === "pass" ? "btn-primary" : "")} onClick={() => setFilter("pass")}>高质量 Task {res.passed_count}</button>
                <button className={"btn btn-sm " + (filter === "fail" ? "btn-primary" : "")} onClick={() => setFilter("fail")}>已淘汰 {res.rejected_count}</button>
              </div>
            </div>
            <p style={{ fontSize: 11.5, color: "var(--ink-3)", margin: "0 0 10px" }}>
              注：本批含典型失败对照样例用于演示 4 重门禁拦截效果；实际规模化通过率随批量实验统计。
            </p>
            <div className="ml-cand-list">
              {list.map((item: any) => (
                <button
                  key={item.index}
                  className={"ml-case " + (current?.index === item.index ? "active" : "")}
                  onClick={() => setActiveIndex(item.index)}
                >
                  <span>
                    #{item.index} ·{" "}
                    <em className={item.passed ? "ok" : "bad"}>
                      {item.passed ? "✓ 高质量 Task（已配 100 分 Rubric）" : `× 淘汰 · ${item.fail_reason}`}
                    </em>
                  </span>
                  <p>{item.prompt}</p>
                </button>
              ))}
            </div>
          </article>

          {/* Right: Task Bundle Detail or Rejection Diagnosis */}
          <article className="ml-box">
            {current && (
              <>
                <div className="ml-step-head" style={{ marginBottom: 12 }}>
                  <small>
                    候选 #{current.index} · {current.passed ? "高质量 Task（三件套齐全）" : "未通过门禁（已淘汰）"}
                  </small>
                  {current.passed ? (
                    <Link href="/rubrics/">前往 Rubrics 人工复核 ↗</Link>
                  ) : (
                    <span style={{ fontSize: 12, color: "var(--bad)", fontWeight: 600 }}>不会进入任务池</span>
                  )}
                </div>

                {/* Part 1: Prompt */}
                <div className="ml-bundle-block">
                  <small>① Prompt（考题原文）</small>
                  <p style={{ color: "var(--ink)", fontSize: 13.5, margin: "4px 0 0" }}>{current.prompt}</p>
                </div>

                {/* Part 2: Taxonomy & 4 Gates */}
                <div className="ml-bundle-block">
                  <small>② Taxonomy 分类与 4 重验收门禁</small>
                  <div className="ml-row" style={{ margin: "6px 0 8px" }}>
                    <span className="pill" style={{ background: "var(--accent-soft)", color: "var(--accent)" }}>
                      主叶子：{leafName(current.category.main_sub)}
                    </span>
                    <span className="pill" style={{ background: "var(--panel-2)", color: "var(--ink-2)" }}>
                      形式：{formName(current.category.form)}
                    </span>
                  </div>
                  <div className="ml-gates-mini">
                    {current.gates.map(([name, ok, note]: any) => (
                      <div key={name} className={ok ? "ok" : "bad"}>
                        <b>{ok ? "✓" : "×"} {name}</b>
                        <span>{note}</span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Part 3: Full 100-pt Auto Rubric (for passing Tasks) */}
                {current.passed && current.rubric ? (
                  <div className="ml-bundle-block">
                    <div className="ml-row" style={{ justifyContent: "space-between", marginBottom: 4 }}>
                      <small>③ 自动装配 100 分专属 Rubric（{current.rubric.rows.length} 项可执行检查）</small>
                      <b style={{ color: "var(--accent)", fontSize: 13 }}>满分 {current.rubric.total} 分</b>
                    </div>
                    <div className="ml-bar">
                      {blocks.map(([name, v], i) => (
                        <span key={name} title={`${name} ${v} 分`} style={{ width: v + "%", background: palette[i % palette.length] }} />
                      ))}
                    </div>
                    <div className="ml-key" style={{ marginBottom: 8 }}>
                      {blocks.filter(([, v]) => v > 0).map(([name, v], i) => (
                        <span key={name}><i style={{ background: palette[i % palette.length] }} />{name} {v}</span>
                      ))}
                    </div>
                    <div className="ml-rubric-list">
                      {current.rubric.rows.map((r: any) => (
                        <div key={r.code} className="ml-rubric-item">
                          <b>{r.weight}分</b>
                          <span>[{r.block} · {r.method}] {r.description}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="ml-bundle-block" style={{ background: "var(--bad-soft)", borderColor: "var(--bad)" }}>
                    <small style={{ color: "var(--bad)" }}>③ 未装配 Rubric（门禁拦截说明）</small>
                    <p style={{ color: "var(--bad)", margin: "4px 0 0" }}>
                      该候选未通过「{current.fail_reason}」，系统直接拦截淘汰，不浪费下游环境跑测与人工复核成本。
                    </p>
                  </div>
                )}
              </>
            )}
          </article>
        </div>
      )}
    </div>
  );
}
