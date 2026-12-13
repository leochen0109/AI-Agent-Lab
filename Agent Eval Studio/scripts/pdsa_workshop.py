"""Bundle public planning groups and Studio's React component without a server."""
import json, os, sys, subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
os.environ["LDPS_OFFLINE"]="1"
from backend.services import pdsa as p
from backend.core.db import session

with session() as s:
    groups=p.demo(s)
    if not groups:
        raise ValueError("Missing or hidden seed")
    o=p.line.overview(s)
    ref=groups[0]["source"]["execution_id"]
    d=p.line.execution_detail(s,ref) if ref else {"score":None,"events":[]}
    s.rollback()

data=dict(tasks=o["tasks"],runs=o["runs"],pdsa={k:o["pdsa"][k] for k in ("requests","generators","rubrics","annotated")},
          dataset={"samples":[None]*len((o["dataset"] or {}).get("samples",[]))})
run=dict(score=d["score"],events=[dict(stage=x["stage"]) for x in d["events"]])
payload=json.dumps(dict(groups=groups,data=data,run=run,offline=True),ensure_ascii=False).replace("<","\\u003c")
ui=root/"frontend"
js=subprocess.check_output(["node","-e","""
const ts=require('typescript'),fs=require('fs');
const source=fs.readFileSync('src/components/Workshop.tsx','utf8');
process.stdout.write(ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.React,esModuleInterop:true}}).outputText);
"""],cwd=ui).decode()
bundle="const lib={}; function require(id){return lib[id]};\n"
for name in ("react","scheduler","react-dom","react-dom-client","workshop"):
    if name=="workshop":
        code=js
    else:
        pkg=ui/"node_modules"/("react-dom" if name=="react-dom-client" else name)
        code="/*"+(pkg/"LICENSE").read_text("utf8")+"*/\n"+(pkg/"cjs"/(name+".production.js")).read_text("utf8")
    bundle+=f"(function(exports){{\n{code}\n}})(lib['{name}']={{}});\n"
css=(ui/"src/app/workshop.css").read_text("utf8")
html="""<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PDSA Studio · Agent 后训练数据生产平台</title><style>body{background:#fafafa;font:14px system-ui,"Microsoft YaHei",sans-serif;margin:0 auto;padding:2.4vw;max-width:1240px}
"""+css+"""</style><main id="app"></main><script>"""+bundle.replace("</script","<\\/script")+"""
require('react-dom-client').createRoot(document.querySelector('#app')).render(require('react').createElement(require('workshop').default,"""+payload+"""));
</script></html>"""
Path(sys.argv[1]).write_text(html,encoding="utf8")
