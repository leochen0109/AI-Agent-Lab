"""Evidence-based consistency attribution. Never infer that a sent image caused a defect merely from its name."""
import base64
import json
import re
from pathlib import Path

CODES = {"S-ITEM","S-LOOK","S-SPACE","S-FACE","S-PROP"}
FINDINGS = Path(__file__).with_name("reference_findings.json")


def eligible(item):
    return (item.get("code") in CODES and item.get("verdict")=="fail"
            and item.get("failure_stage")!="片段提示词")


def evidence(project,item):
    text = " ".join(item.get("evidence") or [])
    times = [60*int(m)+int(s) for m,s in re.findall(r"(\d+):(\d+)",text)]
    start, refs, ids = 0, set(), []
    for seg in project.get("segments",[]):
        end = start + float(seg.get("duration") or 0)
        if any(start<=x<end for x in times) or any(i in text for i in [seg["id"],*seg.get("shot_ids",[])]):
            refs.update(seg.get("sent_refs") or [])
            ids.append(seg["id"])
        start = end
    return ids,refs,times


def apply(item,reason,ids,source):
    return {**item,"failure_stage":"主体设计","failure_owner":"agent","original_stage":item.get("failure_stage"),
            "reference_check":dict(source=source,segments=ids),"reason":reason+"。"+item.get("reason","")}


def cached(project_id,results):
    findings=json.loads(FINDINGS.read_text("utf8"))
    return [apply(x,f["reason"],f["segments"],"offline_visual_review")
            if eligible(x) and (f:=findings.get(project_id,{}).get(x["code"])) and f["evidence"]==x.get("evidence")
            and f["original_reason"]==x.get("reason") else x for x in results]


def compare(folder,project,item,film,call,slice_clip):
    if not eligible(item):
        return item
    ids,refs,times = evidence(project,item)
    if not refs or not times or not film:
        return item
    images,names=[],[]
    for a in project["anchors"]:
        if a["id"] not in refs or not a.get("image"):
            continue
        path=(folder/a["image"]).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file() or path.suffix.lower() not in (".png",".jpg",".jpeg",".webp"):
            continue
        mime={".png":"png",".webp":"webp"}.get(path.suffix.lower(),"jpeg")
        images.append("data:image/"+mime+";base64,"+base64.b64encode(path.read_bytes()).decode())
        names.append(a["name"])
    if not images:
        return item
    prompt=("核对一致性缺陷。实际发送的参考图依次为"+str(names)+"。证据："+item["reason"]+
            "。仅在参考图已显示该问题或彼此冲突时返回 JSON {\"conflict\":true,\"reason\":\"可见依据\"}，否则 conflict=false。")
    start=max(0,min(times)-1)
    reply=call(prompt,slice_clip(film,start,min(16,max(times)-start+1)),images=images)
    if isinstance(reply,dict) and reply.get("conflict") is True and reply.get("reason"):
        return apply(item,str(reply["reason"])[:300],ids,"omni")
    return item
