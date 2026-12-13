"use client";
import React,{useState} from "react";

const phases=["种子增广","任务验收","评分验证","轨迹选优","数据交付"];
const dims=["顾客","道具","出现时间","目的地","揭晓动作"];
const samples=["合格需求","重复种子","缺少时长","缺少揭晓"];
function grams(s:string){
  const t=s.replace(/\s+/g,"");
  return new Set(t.length<2?[t]:Array.from(t.slice(1),(_,i)=>t.slice(i,i+2)));
}
function similar(a:string,b:string){
  const x=grams(a),y=grams(b);
  return [...x].filter(k=>y.has(k)).length/new Set([...x,...y]).size;
}
function parts(g:any){
  const a=g.rollouts.find((r:any)=>r.raw_score===100).steps;
  const buy=a[0].action.match(/雨打店窗，(.+?)，(.+?)把(.+?)放上收银台/);
  return [buy[2],buy[3],buy[1],a[2].action.split("走到")[1].split("，")[0],g.rubric[1].description.split(" · ")[1]];
}
function save(rows:any[],name:string){
  const url=URL.createObjectURL(new Blob([rows.map(x=>JSON.stringify(x)).join("\n")+"\n"],{type:"application/x-ndjson"}));
  const link=document.createElement("a");link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
}
function preference(groups:any[]){
  return groups.flatMap(g=>{
    const [first,...others]=g.rollouts;
    return others.filter((x:any)=>first.reward>x.reward).map((r:any)=>({
      kind:"synthetic_plan",preference_source:first.judge,task_id:g.task_id,seed:g.source.task_id,prompt:g.prompt,
      chosen:first.steps,rejected:r.steps,chosen_id:first.id,rejected_id:r.id,margin:first.reward-r.reward
    }));
  });
}

export default function Workshop({data:d,groups,run,apiBase="",offline=false}:{data:any,groups:any[],run?:any,apiBase?:string,offline?:boolean}){
  const [step,phase]=useState(0),[idx,pick]=useState(1),[example,test]=useState(0);
  const [cut,remove]=useState(false),[trial,edit]=useState<string|null>(null);
  const [closing,revise]=useState<string|null>(null);
  const [track,select]=useState(0);
  if(!groups.length)return null;
  const root=groups[0],g=groups[idx]||root,orig=parts(root),target=parts(g),pairs=preference(groups);
  const count=groups.reduce((n,x)=>n+x.rollouts.length,0);
  const plan=g.rollouts[0];
  const steps=plan.steps.map((x:any,i:number)=>i===3?{...x,action:closing??(cut?x.action.replace(target[4],"停在门口"):x.action)}:x);
  const ok=steps[2].action.includes("第七天")&&steps[2].action.includes("跟随")&&steps[3].action.includes(target[4]);
  const ending=plan.steps[3].action.split(target[4]).pop().replace(/^。/,"");
  const verdict:Record<string,boolean>={
    "H-FORM":plan.aspect==="16:9"&&steps[3].end_s===45&&steps.filter((s:any)=>s.dialogue).length>=3,
    "H-PLOT":ok,
    "S-LINK":steps.slice(0,3).every((x:any)=>x.action.includes(target[1])),
    "S-DELAY":!steps[0].dialogue.includes(target[3]),
    "S-CLOSE":steps[3].dialogue===plan.steps[3].dialogue&&steps[3].action.includes(ending)
  };
  const checks=g.rubric.map((c:any)=>({...c,pass:verdict[c.code]}));
  const score=checks.reduce((s:number,c:any)=>s+(c.pass?c.weight:0),0);
  const reward=checks.some((c:any)=>c.type==="hard"&&!c.pass)?0:score/100;
  const prompts=[g.prompt,root.prompt,g.prompt.replace(/45\s*秒/,""),g.prompt.split("发现对方")[0].split("结果发现")[0]+"。对白为主。"];
  const text=trial??prompts[example];
  const sim=Math.max(0,...groups.filter(x=>x!==g||example===1).map(x=>similar(text,x.prompt)));
  const tests=[
    ["重复性","与本批其他需求比较，字符二元组相似度 "+(sim*100).toFixed(1)+"% · 阈值 50%",sim<.5],
    ["完整性","包含时长、画幅及声音要求",/\d+\s*秒/.test(text)&&/横屏|竖屏/.test(text)&&/对白|旁白/.test(text)],
    ["能力保持","第七天跟随，并交代真实动机",/第七天/.test(text)&&/跟/.test(text)&&/发现对方|结果发现/.test(text)],
    ["可评测性","指定道具和揭晓目标能关联证据",text.includes(target[1])&&text.includes(target[3])&&checks.length===5]
  ];
  const status=!tests[0][2]?"拦截重复":tests.every(x=>x[2])?"通过":"待复核";
  const row=g.rollouts[track];
  function change(i:number){pick(i);remove(false);revise(null);select(0);test(0);edit(null)}
  const link=(url:string,label:string)=>offline?label:<a href={url}>{label} ↗</a>;
  const stat=(v:any,t:string)=><div key={t}><strong>{v}</strong>{t}</div>;
  return <div className="pd-work" data-testid="pdsa-overview">
    <div className="pw-heading"><div><small>PDSA STUDIO　 /　POST-TRAINING</small><h1>后训练闭环总览</h1></div>
    <span className="pw-badge" title="预置合成规划样本与正式数据集隔离，不触发模型调用">受控增广演示 · 离线可复现 · ¥0 现场调用</span></div>
    <div className="pw-assets" data-demo-target="v6-kpis">
      <div><small>01　Environment</small><b>{link("/executions/?tab=list&id="+root.source.execution_id,"万镜 Agent（本地复刻）")}</b>{d.runs.real_films} 部真实带声成片 · {run?.tool_calls ? "本片工具调用 "+run.tool_calls.length+" 次" : "执行轨迹"}</div>
      <div><small>02　Task · 广度 × 深度</small><b>{link("/tasks/?tab=tree","Taxonomy 分类树")}</b>10 域覆盖 {d.tasks.covered}/{d.tasks.subclasses} 叶 · 广度补缺 × 同能力裂变 1→{groups.length}</div>
      <div><small>03　Rubrics → Annotation</small><b>{link("/labeling/","三层看片漏斗与归因")}</b>规划 plan-v1 → 成片 rubric-video-v2 · 动态 100 分</div>
    </div>
    <div className="pw-strip"><div><small>本批增广　 /　合成规划</small><h2>《{root.title}》</h2></div>
      {stat(1,"种子需求")}{stat(groups.length-1,"新增任务")}{stat(count,"规划轨迹")}{stat(pairs.length,"规则偏好对")}
      <button onClick={()=>{change(1);phase(0)}}>从种子开始 →</button>
    </div>
    <div className="pw-panel" data-demo-target="v6-flow">
      <nav>{phases.map((x,i)=><button key={x} aria-pressed={step===i} onClick={()=>phase(i)}>0{i+1}　{x}</button>)}</nav>
      <div className="pw-body">
      <div className="pw-row"><h2>{phases[step]}</h2>
        <select value={idx} aria-label="演示任务" onChange={e=>change(+e.target.value)}>{groups.map((x,i)=><option value={i} key={x.task_id}>{i?"派生 "+i:"原题"} · {x.title}</option>)}</select>
        <span className="pw-muted">室内场景 / 零售店铺 · {g.category.main_sub}</span></div>
      {step===0&&<>
        <div className="pw-duo">
          <section><small>种子原文 · 金标候选《{root.title}》</small>
            {run?.film_url&&!offline&&<video className="pw-film" controls playsInline preload="metadata" src={apiBase+run.film_url+"#t=1.8"}/>}
            <p><b>万镜 Agent 真实成片</b> {run?.duration_s && run.duration_s+" 秒"} {run?.score!=null&&" · 原片 "+run.score+" 分"} {run?.cost_cny!=null&&" · 历史费用 ¥"+run.cost_cny}</p>
            <div className="pw-row pw-stages">{[...new Set<string>((run?.events||[]).map((e:any)=>e.stage))].map(x=><span className="pw-badge" key={x}>{({script:"剧本",anchors:"主体设计",segments:"分镜",video_call:"片段生成",assembly:"合成"} as Record<string,string>)[x]||x} × {run.events.filter((e:any)=>e.stage===x).length}</span>)}</div>
            {link("/executions/?tab=list&id="+root.source.execution_id,"查看完整真实轨迹与三层标注")}
            <p>{root.prompt}</p>
          </section>
          <section><small>{idx?"派生 "+idx+" · ":"原题 · "}{g.title}</small><p>{g.prompt}</p>
            <div className="pw-changes">{dims.map((x,i)=><div key={x}><small>{x}</small>{idx!==0&&<span>{orig[i]} → </span>}<b>{target[i]}</b></div>)}</div>
            <p><b>保留能力</b>　重复行为引发误解 → 第七天跟随 → 揭晓动机。保持 45 秒、横屏、对白为主。</p>
          </section>
        </div>
      </>}
      {step===1&&<>
        <p>在本批副本中测试规则，测试输入不会存入任务池。编辑文本后即时复查。</p>
        <div className="pw-row">{samples.map((x,i)=><button key={x} aria-pressed={example===i} onClick={()=>{test(i);edit(null)}}>{x}</button>)}<b className={status==="通过"?"pw-good":"pw-warn"}>{status}</b></div>
        <textarea aria-label="验收需求" rows={3} value={text} onChange={e=>edit(e.target.value)}/>
        {tests.map(([x,y,z])=><div key={String(x)} className="pw-check"><b>{x}</b><span>{y}</span><b className={z?"pw-good":"pw-warn"}>{z?"通过":"未通过"}</b></div>)}
      </>}
      {step===2&&<>
        <p>规划期用 plan-v1 零成本筛查剧本结构。成片期用 rubric-video-v2 动态装配 100 分标准，检查跨镜一致性与音画同步。{link("/rubrics/?task="+root.source.task_id,"查看原片评分标准")}</p>
        <p>{g.prompt}</p>
        <div className="pw-row"><button className="pw-primary" onClick={()=>{remove(!cut&&closing===null);revise(null)}}>{cut||closing!==null?"恢复揭晓动作":"移除关键揭晓"}</button>
        <b>原始分 {score} / 100</b><b className={ok?"pw-good":"pw-warn"}>奖励 {reward.toFixed(2)}</b><span>{!ok?"硬性项 H-PLOT 失败 · 奖励归零":"临时副本 · 按原文匹配"}</span></div>
        <section><small>第 4 步 · 33–45 秒</small><textarea rows={2} aria-label="结尾动作" value={steps[3].action} onChange={e=>revise(e.target.value)}/>「{steps[3].dialogue}」</section>
        {checks.map((c:any,i:number)=><div key={c.code} className="pw-check"><b>{c.code}<small>{c.type==="hard"?"硬性":"软性"} · {c.weight} 分</small></b><span>{c.description}<small>{["时长、画幅、对白段数","第 3、4 步","前 3 步","开场对白","结尾回应与动作"][i]}</small></span><b className={c.pass?"pw-good":"pw-warn"}>{c.pass?"通过":"失败"}</b></div>)}
        <p className="pw-muted">仅重算当前规划，不覆盖原始排名与导出。{link("/rubrics/?tab=audit","评分标准抽检")}</p>
      </>}
      {step===3&&<>
        <p>相同任务 · plan-v1 · 首两名奖励差 {g.gap}。硬性失败归零，分差小于 {g.threshold} 暂缓自动选优。</p>
        <div className="pw-tracks">{g.rollouts.map((r:any,i:number)=><button key={r.id} onClick={()=>select(i)} aria-pressed={i===track}>
          <b>#{r.rank}　轨迹 {r.rollout_index}　{r.best?(g.human_review?"人工选中":"规则最佳"):""}</b>
          <strong>{r.reward.toFixed(2)}</strong>原始分 {r.raw_score} · {r.hard_pass?"硬性通过":"硬性失败"}</button>)}</div>
        <div className="pw-duo"><section><small>规划步骤 · 轨迹 {row.rollout_index}</small>{row.steps.map((s:any)=><p key={s.start_s}><b>{s.start_s}–{s.end_s}s</b>　{s.action}{s.dialogue&&"「"+s.dialogue+"」"}</p>)}</section>
        <section><small>Annotation · 判定与证据</small>{row.results.map((r:any,i:number)=><details key={row.id+r.code} open={!r.score}><summary className={r.score?"pw-good":"pw-warn"}>{r.score?"通过":"失败"} · {checks[i].description}</summary>{r.evidence.join(" ")}</details>)}</section></div>
        <p>本批采用受控缺陷注入，用完整揭晓、提前泄底、缺失跟随三档对照验证硬性门禁与软性分差。{link("/datasets/?tab=rl&group="+g.task_id,"人工选优与建版")}</p>
      </>}
      {step===4&&<>
        <p>导出本批全部任务。规划来自离线模板，偏好按规则奖励差生成。人工签审 {groups.filter(x=>x.human_review).length} 组，演示数据不进入正式数据集。</p>
        <div className="pw-duo"><section><h2>分组轨迹 · {groups.length} 行</h2><p>保留任务、环境、Rubric、步骤、证据及奖励排名。</p>
        <button className="pw-primary" onClick={()=>save(groups,"rl-rollouts-v1-demo.jsonl")}>下载轨迹 JSONL</button></section>
        <section><h2>规则偏好对 · {pairs.length} 行</h2><p>同题最高奖励轨迹分别与低分轨迹配对。</p>
        <button className="pw-primary" onClick={()=>save(pairs,"preference-demo.jsonl")}>下载偏好对 JSONL</button></section></div>
        <p>{link("/datasets/?tab=harbor","查看正式版本的 Harbor 交付演示")} · 通过率变化为模拟推演。</p>
        <details><summary>预览当前任务组 · {g.task_id}</summary><pre>{JSON.stringify(g,null,2)}</pre></details>
        <details><summary>预览当前偏好对</summary><pre>{JSON.stringify(pairs.find(p=>p.task_id===g.task_id),null,2)}</pre></details>
      </>}
      <div className="pw-row pw-bottom"><span>步骤 {step+1} / 5　·　{g.title}</span>
        {step>0&&<button onClick={()=>phase(step-1)}>上一步</button>}
        <button className="pw-primary" onClick={()=>{if(step===4){change(1)}phase((step+1)%5)}}>{step===4?"重新演示":phases[step+1]+" →"}</button></div>
      </div>
    </div>
    <details data-demo-target="v6-skills"><summary>各阶段存量与规则版本 · 查看统计口径</summary>
    <p>需求 {d.pdsa.requests} · 正式任务 {d.tasks.published} · 真实轨迹 {d.runs.real} · 已标注真实轨迹 {d.pdsa.annotated} · 最新正式版 {d.dataset?.samples?.length??0} 条。各阶段来源不同，不能据此计算转化率。</p>
    <p>{d.pdsa.generators.join(" / ")} · 未达目标的叶子 {d.tasks.gaps} 个。{link("/tasks/?tab=tree","查看分类覆盖")}</p></details>
  </div>
}
