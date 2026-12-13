"use client";
import React,{useState} from "react";
import Link from "next/link";
import {Card, ErrorBox, Loading} from "@/components/ui";
import {API,api,useApi,useQuery} from "@/lib/api";

export function Elements({data:d}:{data:any}){
  const x=d.pdsa;
  if(!x) return null;
  const flow=[["需求语料",x.requests],["正式任务",d.tasks.published],["真实轨迹",d.runs.real],["已标注轨迹",x.annotated],["最新版本入集",d.dataset?.samples.length??0]];
  return <div className="grid gap-3 mb-4" data-testid="pdsa-overview">
    <Card title="各阶段存量" sub="按阶段统计存量 · 需求去重并排除编辑指令，入集取最新正式版">
      <div className="flex gap-2 overflow-auto">{flow.map(([label,count],i)=><div key={label} className="flex-1 min-w-[112px] p-3 rounded-lg" style={{background:"var(--accent-soft)"}}>
        <div className="text-xs faint">0{i+1}　{label}</div><div className="text-2xl font-semibold my-1 num">{count}</div>
        <div className="h-1 rounded-full" style={{background:"var(--accent)",width:(100*count/Math.max(1,...flow.map(r=>r[1])))+"%"}}/></div>)}</div>
    </Card>
    <div className="grid md:grid-cols-3 gap-3">
    {[
      ["Environment · 环境","万镜 Agent · 本地复刻",x.tasks+" 个任务 · 单轨均价 ¥"+(x.avg_cost??"—"),"/executions/"],
      ["Task · Taxonomy",d.tasks.covered+" / "+d.tasks.subclasses+" 个叶子已覆盖",d.tasks.gaps+" 个叶子待补足 · 查看分布","/tasks/"],
      ["Rubrics · 评分标准",x.rubrics+" 份 · "+x.generators.length+" 种生成规则","人工签审 "+x.reviewed+" / "+x.rubrics+" · "+x.generators.join(" / "),"/rubrics/"]
    ].map(([name,value,detail,href])=><Link key={name} href={href} className="card p-4 hover:opacity-80"><div className="text-xs font-semibold" style={{color:"var(--accent)"}}>{name} ↗</div><div className="my-2 text-base font-semibold">{value}</div><div className="text-xs faint">{detail}</div></Link>)}
    </div>
    <details className="text-sm"><summary>正式任务分布 · 驳回 {x.rejected} / {x.decisions} · 已记录相似度的任务中雷同 {x.near} / {x.similarity_n}</summary>
    {[x.forms,x.aspects,x.durations,x.rejects].map((obj,i)=><p className="py-2" key={i}>{["形式　","画幅　","时长（秒）　","驳回原因　"][i]}{Object.entries(obj).map(([k,n])=>k+" "+n).join("　")}</p>)}</details>
    <div className="flex flex-wrap items-center gap-3 text-sm"><span>Annotation · 标注成本未单独记账</span><Link className="btn btn-primary btn-sm ml-auto" href="/datasets/?tab=rl">比较轨迹与导出 JSONL →</Link></div>
  </div>
}

export function Rollouts(){
  const query=useQuery();
  const [kind,setKind]=useState("demo"),[id,setId]=useState("");
  const q=useApi<any>("/line/pdsa/groups?kind="+kind);
  const [who,setWho]=useState(""),[note,setNote]=useState(""),[err,setErr]=useState<any>(),[busy,setBusy]=useState(false);
  const post=async(path:string,body:any)=>{
    setBusy(true);setErr(undefined);
    try{await api("/line/pdsa/"+path,{body:{kind,...body}});setNote("");q.reload()}catch(e){setErr(e)}finally{setBusy(false)}
  };
  if(q.error)return <ErrorBox error={q.error}/>;
  const demo=kind==="demo";
  const groups=(q.data?.groups||[]).filter((x:any)=>x.kind===(demo?"synthetic_plan":"real"));
  const g=groups.find((x:any)=>x.rollout_group_id===(id||query.get("group")))||groups[0];
  return <div className="grid gap-3" data-testid="pdsa-rollouts">
  <Card title="同任务多轨迹 · Post-training Scaling" sub="硬性项失败时奖励归零。其余按加权分归一化。分差不足或复核未完成时不选最佳。">
  <div className="flex gap-2 items-center flex-wrap">
  <select className="select max-w-[215px]" aria-label="数据来源" value={kind} onChange={e=>{setKind(e.target.value);setId("")}}><option value="demo">离线 Demo · 规划轨迹</option><option value="real">真实运行组</option></select>
  {g&&<select className="select min-w-0 max-w-[360px] truncate" aria-label="任务组" value={g.rollout_group_id} onChange={e=>{setId(e.target.value);setNote("")}}>{groups.map((x:any)=><option key={x.rollout_group_id} value={x.rollout_group_id}>{x.title} · {x.rollout_group_id}</option>)}</select>}
  {g&&<a className="btn btn-primary btn-sm ml-auto" download href={API+"/api/line/pdsa/export.jsonl?kind="+kind}>导出全部 {groups.length} 组 JSONL</a>}</div>
  <div className="mt-3 text-sm">{demo?"离线规划样本 · 原题与派生任务采用合成脚本、规则评分。人工确认仅用于演示版，不进入正式数据集。":"按任务、评分标准及运行环境版本分组。"} 共 {groups.reduce((n:number,x:any)=>n+x.rollouts.length,0)} 条轨迹</div>
  <div className="mt-3 flex gap-2 flex-wrap items-center"><button className="btn btn-sm" disabled={busy||!groups.some((x:any)=>x.human_review)} onClick={()=>post("freeze",{})}>将已签审最佳轨迹建版</button>
  {(q.data?.releases||[]).map((id:string)=><a key={id} className="underline text-xs" href={API+"/api/line/pdsa/release/"+id} download>下载 {id}</a>)}</div>
  <ErrorBox error={err}/>
  </Card>
  {!q.data?<Loading/>:!g?<div className="card p-6">暂无可见轨迹组。</div>:<>
  <Card title={g.title} sub={g.prompt}>
    <p className="text-xs faint mb-3">{g.environment.id} · {g.environment.version}　{g.rubric_version}　首两名分差 {g.gap??"—"}　阈值 {g.threshold}　{g.review_reasons.join(" · ")}</p>
    <div className="mb-3 flex flex-wrap gap-2"><input aria-label="复核人" className="input w-32" value={who} placeholder="复核人" onChange={e=>setWho(e.target.value)}/><input className="input flex-1" aria-label="选优依据" value={note} placeholder="阅读下方逐项证据后填写选优依据" onChange={e=>setNote(e.target.value)}/></div>
    {g.human_review&&<p className="text-sm mb-2">已签审 · {g.human_review.reviewer} · {g.human_review.note}</p>}
    <div className="flex overflow-auto gap-3">{g.rollouts.map((r:any)=><div key={r.id} className="rounded-lg p-4 min-w-[230px] flex-1" style={{background:r.best?"var(--accent-soft)":"var(--panel-2)"}}>
    <b>#{r.rank}　轨迹 {r.rollout_index} {r.best?"· 最佳":""}</b>
    <div className="text-xl my-2 num">奖励 {r.reward}</div><p className="text-xs">原始分 {r.raw_score} · {r.pending?"待标注或复核":r.hard_pass?"硬性项通过":"硬性项未过"} · {r.reviewed?"已复核":"未复核"}</p>
    <button className="btn btn-sm mt-2" disabled={busy||!r.hard_pass||!who.trim()||!note.trim()||g.rollouts.some((x:any)=>x.pending)} onClick={()=>post("review",{group_id:g.rollout_group_id,signature:g.signature,reviewer:who,note,chosen:r.id})}>确认此条最佳</button>
    <details className="mt-3 text-sm"><summary>查看 {r.steps.length} 步轨迹</summary>{r.steps.map((s:any,i:number)=><p key={i} className="my-2">{s.stage??(s.start_s+"–"+s.end_s+"s")}　{s.action} {s.dialogue}</p>)}</details>
    </div>)}</div>
  </Card>
  <Card title="逐项标注与证据" sub="点击判定展开依据">
    <div className="overflow-auto"><table className="w-full text-left text-sm"><thead><tr><th>评分项 · 权重</th>{g.rollouts.map((r:any)=><th key={r.id}>轨迹 {r.rollout_index}</th>)}</tr></thead><tbody>
    {g.rubric.map((c:any)=><tr key={c.code} className="border-t hair align-top"><td className="py-3 pr-3 max-w-sm">{c.description}<div className="text-xs faint">{c.code} · {c.type==="hard"?"硬性":"软性"} · {c.weight}</div></td>
    {g.rollouts.map((r:any)=>{const v=r.results.find((a:any)=>a.code===c.code);return <td key={r.id} className="py-3 pr-4 min-w-[100px] max-w-xs"><details><summary style={{color:v?.verdict==="pass"?"var(--good)":"var(--warn)"}}>{v?.verdict==="pass"?"通过":v?.verdict==="fail"?"失败":"待定"}</summary>{v?.reason} {(v?.evidence||[]).join(" · ")}</details></td>})}</tr>)}
    </tbody></table></div>
  </Card></>}
  </div>
}


export function Audit({labels=false}:{labels?:boolean}){
  const a=useApi<any>("/line/pdsa/audit");
  const [who,setWho]=useState(""),[note,setNote]=useState(""),[busy,setBusy]=useState(false),[err,setErr]=useState<any>();
  if(a.error)return <ErrorBox error={a.error}/>;
  if(!a.data)return <Loading/>;
  const d=a.data, list=labels?d.labels:d.rubrics;
  const submit=async(id:string,code:string,decision:string)=>{
    setBusy(true);setErr(undefined);
    try{await api("/line/pdsa/audit",{body:{who,note,id,code,decision,type:labels?"label":"rubric"}});setNote("");a.reload()}catch(e){setErr(e)}finally{setBusy(false)}
  };
  return <div className="grid gap-3">
    <Card title={labels?"逐项校准 · Annotation":"抽样复核 · Rubrics"} sub={labels?"人工判断单独记录，保留历史模型结论。低于 80% 的一致率标红。":"修改单项或退回重生成将建立新版本。已有正式版本保持不变。"}>
      {!labels&&<p className="mb-3 text-sm">同批 {d.compared} 条可见标注 · 通用项失败 {d.base} 项 · 任务专属项额外检出 {d.extra} 项（按检查项计）</p>}
      {labels&&<div className="flex flex-wrap gap-2 mb-3">{d.agreement.length?d.agreement.map((x:any)=><span key={x.model+x.code} style={{color:x.rate<.8?"var(--bad)":"var(--good)"}}>{x.model} · {x.code} · {(100*x.rate).toFixed(1)}%（{x.n}）</span>):"暂无人工对照记录"}</div>}
      <div className="flex flex-wrap gap-2"><label className="grid gap-1 text-sm">审核人<input className="input max-w-40" aria-label="审核人" placeholder="填写姓名" value={who} onChange={e=>setWho(e.target.value)}/></label><label className="grid gap-1 flex-1 min-w-[180px] text-sm">审核说明<input className="input min-w-0" aria-label="审核说明" placeholder={labels?"审核依据":"新描述或退回原因"} value={note} onChange={e=>setNote(e.target.value)}/></label></div>
      <ErrorBox error={err}/>
    </Card>
    <Card title={"待审核 "+list.length+" 条"}>{list.map((t:any)=><details className="py-3 border-b hair text-sm" key={t.id}>
      <summary className="cursor-pointer list-none"><span className="text-xs mr-3" style={{color:"var(--accent)"}}>查看审核项</span>{t.title} · {t.id}</summary><p className="py-2">{t.prompt}</p>
      {labels&&t.has_film&&<video controls preload="metadata" className="max-w-md w-full max-h-72" src={API+"/api/line/film/"+t.execution+"#t=1.5"}/>}
      {t.rows.map((row:any)=><div key={row.code} className="py-2"><div>{row.code} · {row.description||row.title}</div>
      {labels&&<p className="text-xs my-1">{row.verdict} · {row.reason} · {(row.evidence||[]).join(" ")}</p>}
      <div className="flex gap-2">{(labels?[["pass","通过"],["fail","失败"],["uncertain","存疑"]]:[["edit","修改此项并建版"]]).map(([k,text])=><button className="btn btn-sm" key={k} disabled={!who.trim()||busy||(!labels&&!note.trim())} onClick={()=>submit(t.id,row.code,k)}>{text}</button>)}</div></div>)}
      {!labels&&t.rows.length>0&&<div className="flex gap-2"><button disabled={busy||!who.trim()} className="btn btn-primary btn-sm" onClick={()=>submit(t.id,t.rows[0].code,"approve")}>整份通过</button><button className="btn btn-sm" disabled={busy||!who.trim()||!note.trim()} onClick={()=>submit(t.id,t.rows[0].code,"return")}>退回重生成</button></div>}
    </details>)}</Card>
  </div>
}
