"""Build a portable read-only viewer from the exported demo, with no external assets."""
import json
import sys
from pathlib import Path

source=Path(sys.argv[1])
groups=[json.loads(line) for line in source.read_text("utf8").splitlines()]
assert groups and all(g["kind"]=="synthetic_plan" for g in groups)
html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PDSA · 轨迹审阅</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1180px;padding:32px;background:#f4f6f8;color:#1d3041;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}
header,nav,.line{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}header{border-bottom:1px solid #ced9df;padding-bottom:16px}header b{letter-spacing:2px}small,footer{color:#53697b}h1{margin:22px 0 0;font-size:30px}p{margin:6px 0 15px}
nav{justify-content:start;margin:20px 0}button{font:inherit;color:inherit;cursor:pointer;border:1px solid #d1dbe4;border-radius:8px;padding:6px 16px;background:white}button.active{background:#183652;color:white}article,section{padding:20px;border-radius:14px;border:1px solid #dce2e9;background:#fff}
article.best{border-top:4px solid #067361;background:#f3fffb}article{border-top:4px solid #95a9bd}
#grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:20px 0}.score{font-size:32px;font-weight:650;font-variant-numeric:tabular-nums}
meter{width:100%;height:14px}summary{cursor:pointer;padding:5px 0}.ok{color:#066b55}.bad{color:#ac3c1d}
section{overflow:auto}table{width:100%;text-align:left;border-collapse:collapse;min-width:600px}td,th{padding:10px;border-bottom:1px solid #ebeff2;vertical-align:top}td{width:20%}td:first-child{width:40%}
footer{margin:16px 0}@media(max-width:760px){body{padding:16px}#grid{grid-template-columns:1fr}}
</style>
<header><b>PDSA　/　POST-TRAINING</b><small id="total"></small></header>
<nav></nav><h1 id="title"></h1><p id="prompt"></p><small id="meta"></small>
<div id="grid"></div><section><div class="line"><b>逐项对照</b><small>展开判定查看证据</small></div><table></table></section>
<footer>离线合成规划 · 规则偏好，未经人工签审。硬性项未通过时奖励归零。分差不足 0.05 或复核未完成时暂缓选优。分数仅用于演示流程。</footer>
<script>
const data=__DATA__;
const el=(tag,parent,text="",cls="")=>{const x=document.createElement(tag);x.textContent=text;x.className=cls;parent.append(x);return x};
const q=s=>document.querySelector(s);
q("#total").textContent=data.length+" 个任务　/　"+data.flatMap(g=>g.rollouts).length+" 条规划轨迹　/　¥0";
data.forEach((g,i)=>el("button",q("nav"),g.title).onclick=()=>show(i));
function show(i){
 const g=data[i];document.querySelectorAll("button").forEach((x,j)=>x.classList.toggle("active",i===j));
 q("#title").textContent=g.title;q("#prompt").textContent=g.prompt;
 q("#meta").textContent=(g.source.derived?"派生自《第七晚》":"原题 · 金标候选")+"　·　"+g.category.main_sub+"　·　"+g.rubric_version+"　·　首两名分差 "+g.gap;
 q("#grid").replaceChildren();q("table").replaceChildren();
 const head=el("tr",q("table"));el("th",head,"评分标准 / 权重");
 for(const r of g.rollouts){
 const a=el("article",q("#grid"),"",r.best?"best":"");el("th",head,"轨迹 "+r.rollout_index);
 el("b",a,"#"+r.rank+"　轨迹 "+r.rollout_index+(r.best?"　·　规则最佳":""));
 el("div",a,r.reward.toFixed(2),"score");const m=el("meter",a);m.value=r.reward;
 el("p",a,"原始分 "+r.raw_score+"　·　"+(r.hard_pass?"硬性项通过":"硬性项失败"),r.hard_pass?"ok":"bad");
 const d=el("details",a);el("summary",d,"查看规划步骤");d.open=i===0;
 for(const s of r.steps){el("small",d,s.start_s+"–"+s.end_s+" 秒");el("p",d,s.action+(s.dialogue?"「"+s.dialogue+"」":""))}
 }
 for(const c of g.rubric){const tr=el("tr",q("table"));const td=el("td",tr,c.description);el("div",td,c.code+" · "+c.weight+" 分");
 for(const r of g.rollouts){const x=r.results.find(x=>x.code===c.code);const d=el("details",el("td",tr));el("summary",d,x.verdict==="pass"?"通过":"失败",x.verdict==="pass"?"ok":"bad");el("small",d,x.evidence.join(" · "))}}
}
show(0)
</script></html>"""
source.with_name("PDSA-demo.html").write_text(html.replace("__DATA__",json.dumps(groups,ensure_ascii=False).replace("<","\\u003c")),encoding="utf8")
