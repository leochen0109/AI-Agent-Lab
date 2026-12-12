"use client";
import Link from "next/link";
import React, { useEffect, useMemo, useState } from "react";
import { Agent, Card, ErrorBox, Icon, Json, Origin, PageHead, Score, Status, Toast, Verdict, Video } from "@/components/ui";
import { api, ago, fx, pct, secs, setQuery, useApi, useQuery, usd } from "@/lib/api";
import { useLang, useT } from "@/lib/i18n";
import { ModelSelector } from "@/components/ModelSelector";

const EXAMPLES: [string, string][] = [
  ["Beach demo", "Generate a 10-second cinematic video of a person running on a beach at sunset, with a 16:9 aspect ratio."],
  ["竖屏 + 字幕", "生成一段 8 秒的竖屏 9:16 短视频：一只小狗在公园草地上奔跑，写实风格，配上字幕。"],
  ["Product ad", "Make a 6-second 1:1 product video of a sneaker rotating on a white background, commercial style, 1080p."],
  ["Edge: 0.5 s", "Generate a 0.5-second cinematic video of a person running on a beach at sunset, 16:9."],
  ["Under-specified", "Make a video of a dog swimming."],
];

const CODE_EXAMPLES: [string, string][] = [
  ["Bug fix", "Fix the off-by-one error in app/pagination.py and run tests/test_pagination.py. No new dependencies."],
  ["Refactor", "Rename `timeout` to `timeout_s` in app/config.py and app/client.py. Do not touch migrations. Run tests/test_client.py."],
];
const DEFAULTS: Record<string, string[]> = {
  "video_agent|film": ["mock-video-agent@1.0", "mock-video-agent@2.0"], "video_agent|workflow": ["mock-video-agent@1.0", "mock-video-agent@2.0"],
  "coding_agent|workflow": ["mock-coding-agent@1.0", "mock-coding-agent@2.0"],
};

// spec v5.1 UI51-2: the Beach demo in Chinese, the default prompt when the UI is in Chinese
const BEACH_ZH = "生成一段 10 秒的电影感视频：日落时分，一个人在海滩上奔跑，画面比例 16:9。";
const exampleText = (label: string, text: string, lang: string) => (lang === "zh" && label === "Beach demo" ? BEACH_ZH : text);
const STAGE_NAMES = ["Requirement Parsing", "Taxonomy Classification", "Task Decomposition", "Rubric Generation", "Agent Execution",
  "Artifact Generation", "AI Evaluation", "Final Report"];
// workflow mode scores what the agent writes and calls, so stages 6 and 7 say so (the film copy is about rendered media)
const WORKFLOW_HINT: Record<number, string> = { 5: "Script, anchors, storyboard & prompts", 6: "Independent rules + text judge" };
const hintFor = (i: number, mode: string) => (mode === "workflow" && WORKFLOW_HINT[i]) || STAGE_HINT[i];

const STAGE_HINT = [
  "Structured goal, constraints, missing info", "Taxonomy node, difficulty, capabilities", "Independently checkable subtasks",
  "Weighted acceptance criteria (hard / soft)", "Mock and / or real agents run the task", "Videos, manifests, subtitles",
  "Rule + heuristic / VLM judges score every criterion", "Verdicts, failure reasons, next actions",
];

export default function Playground() {
  const tr = useT();
  const q = useQuery();
  const runId = q.get("run");
  const agents = useApi<any[]>("/agents");
  const runs = useApi<any[]>("/playground/runs");
  const { lang } = useLang();
  const [text, setText] = useState(EXAMPLES[0][1]);
  // a fresh page follows the UI language; once the user typed, picked a preset or opened a run, the text is theirs
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (touched || runId || domain !== "video_agent") return;
    setText(exampleText("Beach demo", EXAMPLES[0][1], lang));
  }, [lang, touched, runId]); // eslint-disable-line
  const [sel, setSel] = useState<string[]>(["mock-video-agent@1.0", "mock-video-agent@2.0"]);
  const [useLlm, setUseLlm] = useState(true);
  const [domain, setDomain] = useState("video_agent");
  const [mode, setMode] = useState<"film" | "workflow">("workflow");
  const doms = useApi<any[]>("/domains");
  function choose(d: string, m: "film" | "workflow") {
    const mm = d === "video_agent" ? m : "workflow";
    setDomain(d); setMode(mm); setSel(DEFAULTS[`${d}|${mm}`] || []);
    if (d === "coding_agent") setText(CODE_EXAMPLES[0][1]); else if (domain === "coding_agent") setText(exampleText("Beach demo", EXAMPLES[0][1], lang));
  }
  const shown = (agents.data || []).filter((a) => (a.domain_id || "video_agent") === domain && (a.key === "wanjing-workflow@current"
    ? mode === "workflow" : a.selectable && (mode === "film" || a.kind === "mock")));
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const run = useApi<any>(runId ? `/playground/runs/${runId}` : null, (d) => (d && d.status !== "running" ? false : 700));

  useEffect(() => { if (run.data?.text) setText(run.data.text); }, [run.data?.text]);
  useEffect(() => { if (run.data && run.data.status !== "running") runs.reload(); }, [run.data?.status]); // eslint-disable-line

  async function start() {
    if (sel.includes("wanjing-workflow@current") && !confirm(tr("WF-LIVE calls the agent's real language model (paid) with media mocked. Continue?"))) return;
    if (realAgent && sel.includes(realAgent.key) && !confirm(tr("Start a paid run of the real agent? It is cancelled if the estimated cost passes the cap."))) return;
    setErr(undefined); setBusy(true);
    try {
      const r = await api<{ id: string }>("/playground/runs", { body: { text, agents: sel, use_llm: useLlm, mode, domain_id: domain } });
      setQuery({ run: r.id });
    } catch (e: any) { setErr(e); } finally { setBusy(false); }
  }

  const realAgent = agents.data?.find((a) => a.kind === "real" && a.selectable);
  const running = run.data?.status === "running";

  return (
    <div className="fade-in">
      <PageHead title={tr("Live Evaluation Playground")} sub={tr("Type a requirement and watch the whole pipeline run for real: parse → classify → decompose → rubric → execute → evaluate → report.")} />
      <div className="grid grid-cols-1 xl:grid-cols-[1fr_300px] gap-3">
        <Card attrs={{ "data-demo-target": "playground-input" }}>
          <textarea className="textarea text-[14.5px] leading-relaxed" rows={3} value={text} onChange={(e) => { setTouched(true); setText(e.target.value); }} placeholder={tr("Describe the video you want…")} />
          <div className="flex flex-wrap items-center gap-2 mt-2.5" data-testid="playground-mode">
            <select className="select w-auto" aria-label={tr("Domain")} value={domain} onChange={(e) => choose(e.target.value, mode)}>
              {(doms.data || []).filter((d) => d.id === "video_agent" || d.id === "coding_agent").map((d) => <option key={d.id} value={d.id}>{tr(d.name)}</option>)}
            </select>
            {domain === "video_agent" && <div className="flex gap-1">
              {(["workflow", "film"] as const).map((m) => <button key={m} className={`btn btn-sm ${mode === m ? "btn-primary" : ""}`} onClick={() => choose(domain, m)}
                title={tr(m === "workflow" ? "Scores the agent's workflow stages (script, anchors, storyboard, prompts, tools)" : "Legacy film demo: rule checks on the delivered file")}>
                {tr(m === "workflow" ? "Workflow mode" : "Film demo")}</button>)}
            </div>}
            <span className="faint text-[12px]">{tr(mode === "workflow" ? "Runs offline with mock agents by default ($0)." : "Mock film agents run offline; the real agent is paid.")}</span>
          </div>
          <div className="flex flex-wrap gap-1.5 mt-2.5">
            {(domain === "coding_agent" ? CODE_EXAMPLES : EXAMPLES).map(([l, t]) => (
              <button key={l} className="tag hover:border-[var(--line-strong)] cursor-pointer" onClick={() => { setTouched(true); setText(exampleText(l, t, lang)); }}>{tr(l)}</button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 mt-4 pt-3 border-t hair">
            <span className="text-[12px] faint">{tr("Agents")}</span>
            {shown.map((a) => {
              const off = a.kind === "real" && (!a.health?.ok || !a.selectable);   // WF-LIVE needs mock media (global or per project)
              return (
                <label key={a.key} className={`flex items-center gap-2 text-[13px] ${off ? "opacity-50" : "cursor-pointer"}`} title={off ? tr("Real agent offline ({e}). Start 万镜 Agent first.", { e: a.health?.error || "" }) : tr(a.description || "")}>
                  <input type="checkbox" disabled={off} checked={sel.includes(a.key)} onChange={(e) => setSel(e.target.checked ? [...sel, a.key] : sel.filter((x) => x !== a.key))} />
                  <Agent label={a.label} keyName={a.key} />
                  <span className="faint text-[12px]">{a.kind === "real" ? `万镜@${a.health?.version_tag || "?"}` : a.key.replace(/mock-(video|coding)-agent@/, "mock@")}</span>
                  <Origin o={a.kind === "real" ? (a.key.startsWith("wanjing-workflow") ? "workflow" : "real") : "mock"} />
                </label>
              );
            })}
            <label className="flex items-center gap-2 text-[13px] cursor-pointer ml-auto" title={tr("Refine the rule parser with Qwen when a DashScope key is configured")}>
              <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />{" "}{tr("Qwen parser")}
            </label>
            {useLlm && <ModelSelector role="llm_model" compact />}
            <button className="btn btn-primary" disabled={busy || running || !text.trim() || !sel.length} onClick={start}>
              {busy || running ? <Icon k="run" className="spin" /> : "▶"} {running ? tr("Running…") : tr("Run evaluation")}
            </button>
          </div>
          {realAgent && sel.includes(realAgent.key) && (
            <div className="mt-3 text-[12.5px] rounded-lg px-3 py-2" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
              {tr("The real agent calls paid DashScope models (Wan video, Qwen image / TTS) and usually takes 5–20 minutes. Its result is labelled REAL.")}
            </div>
          )}
          <ErrorBox error={err} />
        </Card>
        <Card title={tr("Recent runs")} pad={false} attrs={{ "data-demo-target": "playground-runs" }}>
          <div className="max-h-[210px] overflow-auto scroll-thin py-1">
            {(runs.data || []).map((r) => (
              <button key={r.id} onClick={() => setQuery({ run: r.id })} className="w-full text-left px-4 py-2 hover:bg-[var(--panel-2)] flex items-center gap-2"
                style={r.id === runId ? { background: "var(--accent-soft)" } : undefined}>
                <span className="flex-1 min-w-0 truncate text-[12.5px]">{r.text}</span>
                <span className="faint text-[11px] whitespace-nowrap">{ago(r.created_at)}</span>
              </button>
            ))}
            {!runs.data?.length && <div className="faint text-[12.5px] px-4 py-3">{tr("No runs yet.")}</div>}
          </div>
        </Card>
      </div>

      {run.data && <RunView run={run.data} />}
      {!runId && <Pipeline stages={STAGE_NAMES.map((name) => ({ name, status: "pending" }))} mode={mode} />}
    </div>
  );
}

/** spec v5.1 UI51-2: the eight stages as one connected pipeline. Each step shows its state (pending, running with a
 *  pulse, done, failed) and jumps to that stage's output when clicked. */
function Pipeline({ stages, mode }: { stages: any[]; mode: string }) {
  const tr = useT();
  return (
    <div className="card p-3 mt-3 pipe" data-testid="pipeline" data-demo-target="pipeline" data-mode={mode}>
      {stages.map((s, i) => {
        const st = s.status || "pending";
        const c = st === "done" ? "var(--good)" : st === "running" ? "var(--accent)" : st === "failed" ? "var(--bad)" : "var(--ink-3)";
        const dur = s.started && s.ended ? s.ended - s.started : null;
        return (
          <React.Fragment key={i}>
            {i > 0 && <span className="pipe-arrow" aria-hidden style={{ color: stages[i - 1].status === "done" ? "var(--good)" : undefined }}>→</span>}
            <a href={`#stage-${i}`} className="pipe-step" data-testid={`pipe-step-${i + 1}`} data-state={st}
              onClick={(e) => { const el = document.getElementById(`stage-${i}`); if (el) { e.preventDefault(); el.scrollIntoView({ behavior: "smooth", block: "start" }); } }}>
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold" style={{ color: c }}>
                {st === "running" ? <span className="pulse-dot" /> : <Icon k={st === "done" ? "ok" : st === "failed" ? "bad" : "idle"} size={12} />}
                <span className="num">{i + 1}</span>
                {st === "failed" && <span className="pill text-[10.5px]" style={{ color: "var(--bad)", background: "var(--panel)" }}>{tr("failed")}</span>}
                {dur !== null && <span className="faint font-normal ml-auto num">{dur < 1 ? `${Math.round(dur * 1000)}ms` : `${dur.toFixed(1)}s`}</span>}
              </div>
              <div className="text-[12.5px] mt-0.5 leading-tight font-medium" style={{ color: st === "pending" ? "var(--ink-2)" : "var(--ink)" }}>{tr(s.name)}</div>
              <div className="text-[11px] faint mt-0.5 leading-snug" data-testid={`pipe-hint-${i + 1}`}>{tr(hintFor(i, mode))}</div>
            </a>
          </React.Fragment>
        );
      })}
    </div>
  );
}

function RunView({ run }: { run: any }) {
  const tr = useT();
  const st = run.stages;
  const o = (i: number) => st[i]?.output || {};
  const [toast, setToast] = useState<string>();
  return (
    <>
      {run.hidden && <div className="card p-3 mt-3 text-[12.5px]" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>{tr("This run's task is now part of the hidden test set, so its content is masked.")}</div>}
      <Pipeline stages={st} mode={run.report?.mode || "film"} />
      {run.status === "failed" && <div className="mt-3"><ErrorBox error={new Error(`Pipeline failed: ${run.error}`)} /></div>}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 mt-3">
        {st[0].status !== "pending" && <ParseCard i={0} o={o(0)} />}
        {st[1].status !== "pending" && <ClassCard o={o(1)} />}
        {st[2].status !== "pending" && <DecompCard o={o(2)} />}
        {st[3].status !== "pending" && <RubricCard o={o(3)} />}
      </div>
      {st[4].status !== "pending" && <ExecCard o={o(4)} arts={o(5).artifacts} evals={o(6).evaluations} />}
      {run.status === "done" && run.report && <ReportCard run={run} onToast={setToast} />}
      <Toast msg={toast} onDone={() => setToast(undefined)} />
    </>
  );
}

function StageCard({ i, title, children, right }: { i: number; title: string; children: React.ReactNode; right?: React.ReactNode }) {
  const tr = useT();
  return (
    <section id={`stage-${i}`} className="card fade-in">
      <div className="card-h">
        <div className="card-t flex items-center gap-2"><span className="faint num font-normal">{i + 1}</span>{title}</div>
        {right}
      </div>
      <div className="p-4">{children}</div>
    </section>
  );
}

const FIELDS: [string, string][] = [["subject", "Subject"], ["setting", "Setting"], ["time_of_day", "Time"], ["action", "Action"], ["style", "Style"],
  ["duration_s", "Duration (s)"], ["aspect_ratio", "Aspect ratio"], ["resolution", "Resolution"], ["subtitles", "Subtitles"], ["narration", "Narration"], ["music", "Music"], ["operation", "Operation"]];

function ParseCard({ o }: { i: number; o: any }) {
  const tr = useT();
  if (!o.parsed) return <StageCard i={0} title={tr("Requirement Parsing")}><div className="faint text-[13px] pulse">{tr("Parsing…")}</div></StageCard>;
  const p = o.parsed;
  return (
    <StageCard i={0} title={tr("Requirement Parsing")} right={<span className="tag mono">{o.parser}</span>}>
      <div className="text-[13.5px] font-medium">{o.intent}</div>
      <div className="text-[12px] faint mb-3">{tr("Scenario")}: {tr(o.scenario)}</div>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
        {FIELDS.filter(([k]) => p[k] !== undefined && p[k] !== null && p[k] !== false && p[k] !== "").map(([k, l]) => (
          <div key={k} className="rounded-lg px-2.5 py-1.5" style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}>
            <div className="text-[11px] faint">{tr(l)}</div>
            <div className="text-[13px] font-medium truncate">{p[k] === true ? "✓" : String(p[k])}{k === "duration_s" && p.duration_approx ? " " + tr("(approx.)") : ""}</div>
          </div>
        ))}
      </div>
      {(o.missing_info?.length > 0 || o.ambiguities?.length > 0) && (
        <div className="mt-3 space-y-1 text-[12.5px]">
          {o.missing_info?.length > 0 && <div style={{ color: "var(--warn)" }}><Icon k="warn" size={12} /> {tr("Missing:")} {o.missing_info.join(", ")} {tr("→ the agent will use defaults; scored as N/A where not specified")}</div>}
          {o.ambiguities?.map((a: string) => <div key={a} style={{ color: "var(--warn)" }}><Icon k="warn" size={12} /> {a}</div>)}
        </div>
      )}
    </StageCard>
  );
}

function ClassCard({ o }: { o: any }) {
  const tr = useT();
  if (!o.subcategory) return <StageCard i={1} title={tr("Taxonomy Classification")}><div className="faint text-[13px] pulse">{tr("Classifying…")}</div></StageCard>;
  const scores = Object.entries<number>(o.scores || {}).sort((a, b) => b[1] - a[1]).slice(0, 4);
  const max = Math.max(1, ...scores.map((s) => s[1]));
  return (
    <StageCard i={1} title={tr("Taxonomy Classification")} right={<span className="tag mono">{o.taxonomy_version}</span>}>
      <div className="flex items-center gap-2 text-[14px]">
        <span className="muted">{tr(o.parent)}</span><span className="faint">/</span><span className="font-semibold">{tr(o.subcategory)}</span>
        <span className="tag ml-2">{tr("difficulty:")} {tr(o.difficulty)}</span>
      </div>
      <div className="flex flex-wrap gap-1.5 mt-2">{o.capabilities?.map((c: string) => <span key={c} className="tag">{tr(c)}</span>)}</div>
      <div className="mt-3 space-y-1.5">
        {scores.map(([k, v]) => (
          <div key={k} className="flex items-center gap-2 text-[12px]">
            <span className="w-[170px] truncate muted">{tr(k.split(" / ").pop() || k)}</span>
            <span className="flex-1 h-1.5 rounded-full" style={{ background: "var(--line)" }}><span className="block h-full rounded-full" style={{ width: `${(v / max) * 100}%`, background: "var(--s1)" }} /></span>
            <span className="num faint w-8 text-right">{fx(v, 1)}</span>
          </div>
        ))}
      </div>
      <div className="text-[12px] faint mt-3">
        {tr("Task")}{" "}<Link className="underline" href={`/tasks/?tab=tasks&id=${o.task_id}`}>{o.task_id}</Link>{" "}{o.reused_existing_task ? tr("(same fingerprint as an existing task, reused)") : tr("(new)")}
      </div>
    </StageCard>
  );
}

function DecompCard({ o }: { o: any }) {
  const tr = useT();
  return (
    <StageCard i={2} title={tr("Task Decomposition")}>
      {!o.subtasks ? <div className="faint text-[13px] pulse">{tr("Decomposing…")}</div> : (
        <ol className="space-y-1.5">
          {o.subtasks.map((s: any) => (
            <li key={s.id} className="flex items-center gap-2.5 text-[13px]">
              <span className="w-5 h-5 rounded-full grid place-items-center text-[11px] num shrink-0" style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}>{s.order}</span>
              <span className="flex-1">{tr(s.description)}</span>
              <span className="tag">{tr(s.check_type === "rule" ? "rule check" : "visual check")}</span>
            </li>
          ))}
        </ol>
      )}
    </StageCard>
  );
}

function RubricCard({ o }: { o: any }) {
  const tr = useT();
  const r = o.rubric;
  return (
    <StageCard i={3} title={tr("Rubric Generation")} right={r && <Link className="btn btn-sm" href={`/rubrics/?task=${r.task_id}`}>{tr("Edit rubric")}</Link>}>
      {!r ? <div className="faint text-[13px] pulse">{tr("Generating…")}</div> : (
        <>
          <div className="overflow-auto scroll-thin"><table className="tbl">
            <thead><tr><th>#</th><th>{tr("Criterion")}</th><th>{tr("Type")}</th><th className="text-right">{tr("Weight")}</th><th>{tr("Verified by")}</th></tr></thead>
            <tbody>
              {r.criteria.map((c: any) => (
                <tr key={c.id}>
                  <td className="faint num">{c.code}</td>
                  <td>{tr(c.description)}</td>
                  <td><span className="pill" style={c.type === "hard" ? { color: "var(--bad)", background: "var(--bad-soft)" } : { color: "var(--accent)", background: "var(--accent-soft)" }}>{tr(c.type.toUpperCase())}</span></td>
                  <td className="text-right num">{fx(c.weight, 1)}</td>
                  <td className="mono text-[11.5px] faint">{c.verification}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <div className="text-[12px] faint mt-2">
            {tr("v{v} · {g} · Σ weight {w} · success = all HARD pass ∧ weighted score ≥ 0.70", { v: r.version, g: r.generator, w: fx(r.criteria.reduce((a: number, c: any) => a + c.weight, 0), 0) })}
          </div>
        </>
      )}
    </StageCard>
  );
}

function ExecCard({ o, arts, evals }: { o: any; arts?: any; evals?: any }) {
  const tr = useT();
  const agents = Object.entries<any>(o.agents || {});
  return (
    <section id="stage-4" className="card mt-3 fade-in">
      <div className="card-h"><div className="card-t"><span className="faint num font-normal mr-2">5–7</span>{tr("Agent Execution · Artifacts · AI Evaluation")}</div></div>
      <div className={`p-4 grid gap-3 ${agents.length > 1 ? "md:grid-cols-2" : ""} ${agents.length > 2 ? "2xl:grid-cols-3" : ""}`}>
        {agents.map(([key, a]) => {
          const label = !key.startsWith("mock-") ? "REAL" : key.includes("@1.0") ? "V1" : key.includes("@2.0") ? "V2" : "V3";
          const vid = (arts?.[key] || []).find((x: any) => x.kind === "video");
          const ev = evals?.[key];
          return (
            <div key={key} className="rounded-xl border hair p-3" style={{ background: "var(--panel-2)" }}>
              <div className="flex items-center gap-2 mb-2">
                <Agent label={label} keyName={key} />
                <span className="faint text-[12px] mono">{key}</span>
                <span className="ml-auto"><Status s={a.status} /></span>
              </div>
              {vid ? <Video artifact={vid} /> : (
                <div className="rounded-lg aspect-video grid place-items-center text-[12px] faint" style={{ border: "1px dashed var(--line-strong)" }}>
                  {a.status === "running" ? <span className="pulse">{tr("rendering…")}</span> : tr(a.status === "failed" ? "no artifact (execution failed)" : "waiting")}
                </div>
              )}
              {vid && <div className="text-[11.5px] faint mt-1.5 num">{vid.width}×{vid.height} · {secs(vid.duration_s)} · {tr(vid.has_audio ? "audio" : "no audio")} · {(vid.bytes / 1024).toFixed(0)} KB</div>}
              <div className="mono text-[11px] leading-[1.6] mt-2 max-h-[96px] overflow-auto scroll-thin muted">
                {(a.events || []).map((e: string, i: number) => <div key={i} className="truncate">{e}</div>)}
              </div>
              {a.status === "running" && a.execution_id && <CancelRun id={a.execution_id} />}
              {ev && <EvalTable ev={ev} />}
              {a.execution_id && <Link className="btn btn-sm mt-2" href={`/executions/?id=${a.execution_id}`}>{tr("Open trace →")}</Link>}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function CancelRun({ id }: { id: string }) {
  const tr = useT();
  const [state, setState] = useState("");
  async function cancel() {
    try { await api(`/executions/${id}/cancel`, { body: {} }); setState(tr("Cancel requested: the run stops at its next step.")); }
    catch (e: any) { setState(e.message); }
  }
  return (
    <div className="mt-2 flex items-center gap-2">
      <button className="btn btn-sm" onClick={cancel} disabled={!!state} style={{ color: "var(--bad)" }}>{tr("Cancel run")}</button>
      {state && <span className="text-[12px] faint">{state}</span>}
    </div>
  );
}

function EvalTable({ ev }: { ev: any }) {
  const tr = useT();
  return (
    <div className="mt-3 fade-in">
      <div className="flex items-center gap-2 mb-1.5">
        <Verdict success={ev.success} verdict={ev.verdict} />
        <Score v={ev.weighted_score} />
        <span className="faint text-[11.5px] ml-auto">{tr("confidence")} {fx(ev.confidence)}</span>
      </div>
      <table className="w-full text-[12px]">
        <tbody>
          {ev.results.map((r: any) => (
            <tr key={r.code} className="border-t hair" title={r.evidence}>
              <td className="py-1 pr-2 w-6"><Icon k={r.na ? "idle" : r.passed ? "ok" : "bad"} size={12} className={r.na ? "faint" : ""} /></td>
              <td className="py-1 pr-2">{tr(r.dimension)}{r.type === "hard" && <span className="faint text-[10.5px] ml-1">{tr("HARD")}</span>}</td>
              <td className="py-1 pr-2 faint truncate max-w-[180px]">{tr(r.evidence)}</td>
              <td className="py-1 text-right num">{r.na ? "N/A" : fx(r.score)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {ev.failure_category && <div className="text-[12px] mt-1.5" style={{ color: "var(--bad)" }}>{tr(ev.failure_category)}: {tr(ev.failure_reason || "")}</div>}
    </div>
  );
}

function ReportCard({ run, onToast }: { run: any; onToast: (m: string) => void }) {
  const tr = useT();
  const rep = run.report;
  const [adding, setAdding] = useState(false);
  const best = rep.agents.find((a: any) => a.key === rep.best);
  async function add() {
    setAdding(true);
    try {
      const r = await api(`/playground/runs/${run.id}/add-to-dataset`, { body: { dataset: "Playground additions" } });
      onToast(r.already_present ? tr("Task is already in the latest version.") : tr("Added to “Playground additions” v{v} ({s} split).", { v: r.version, s: tr(r.split) }));
    } catch (e: any) { onToast(e.message); } finally { setAdding(false); }
  }
  return (
    <section id="stage-7" className="card mt-3 fade-in">
      <div className="card-h">
        <div className="card-t"><span className="faint num font-normal mr-2">8</span>{tr("Final Report")}</div>
        <div className="flex gap-2">
          <Link className="btn btn-sm" href={`/tasks/?tab=tasks&id=${rep.task_id}`}>{tr("Task")}</Link>
          <button className="btn btn-sm btn-primary" disabled={adding} onClick={add}>{tr("＋ Add task to dataset")}</button>
        </div>
      </div>
      <div className="p-4">
        <div className="overflow-auto scroll-thin"><table className="tbl">
          <thead><tr><th>{tr("Agent")}</th><th>{tr("Data")}</th><th>{tr("Verdict")}</th><th>{tr("Quality")}</th><th>{tr("Hard constraints")}</th><th>{tr("Failure")}</th><th className="text-right">{tr("Latency")}</th><th className="text-right">{tr("Cost")}</th><th>{tr("Review")}</th><th></th></tr></thead>
          <tbody>
            {rep.agents.map((a: any) => (
              <tr key={a.execution_id}>
                <td><Agent label={a.label} keyName={a.key} /></td>
                <td><Origin o={a.origin} /></td>
                <td>{a.verdict ? <Verdict success={a.success} verdict={a.verdict} /> : <Status s={a.status} />}</td>
                <td><Score v={a.verdict ? a.score : null} /></td>
                <td>{!a.verdict ? <span className="faint">{tr("not scored")}</span> : a.hard_pass ? <span style={{ color: "var(--good)" }}>{tr("all pass")}</span> : <span style={{ color: "var(--bad)" }}>{tr("violated")}</span>}</td>
                <td className="text-[12.5px] max-w-[300px]">{a.failure_category ? <><b className="font-semibold">{tr(a.failure_category)}</b><div className="faint">{tr(a.failure_reason || "")}</div></> : <span className="faint">–</span>}</td>
                <td className="text-right num">{secs(a.latency_s)}</td>
                <td className="text-right num">{usd(a.cost_usd)}</td>
                <td>{a.review_reasons?.length ? <Link href={`/reviews/?id=${a.execution_id}`} className="tag" style={{ color: "var(--warn)" }}>{a.review_reasons.map((x: string) => tr(x)).join(", ")}</Link> : <span className="faint">–</span>}</td>
                <td><Link className="btn btn-sm" href={`/executions/?id=${a.execution_id}`}>{tr("Trace")}</Link></td>
              </tr>
            ))}
          </tbody>
        </table></div>
        {best && (
          <div className="mt-3 text-[13px] rounded-lg px-3 py-2.5" style={{ background: "var(--panel-2)", border: "1px solid var(--line)" }}>
            {tr("Best:")}{" "}<b className="font-semibold">{best.label}</b> ({pct(best.score, 0)} {tr("quality")}{tr(best.success ? ", all hard constraints met" : ", still failing")}).
            {rep.agents.some((a: any) => !a.success) && <>{" "}{tr("Next:")}{" "}<Link className="underline" href="/failures/">{tr("failure analysis")}</Link> → <Link className="underline" href="/improvements/">{tr("improvement tracker")}</Link>.</>}
          </div>
        )}
      </div>
    </section>
  );
}
