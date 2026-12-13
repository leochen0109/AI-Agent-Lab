"""Native pre-render safeguards. No model calls, project writes or review gates."""
import re

from .agents import craft

VERSION = "prop-p0-v2"
DIRECTOR = """道具使用与连续性：
1. 每件工具先判断握持端、工作端、作用目标和机位实际能看见的面。把朝向写在动作和起止状态里，不能为展示道具而把工作端反转。拍照时区别后摄和自拍；夹取先夹稳再抬起；倾倒先对准再转动。
2. 同一物件即使改称、变湿、折叠或翻面，也逐镜在 props 绑定原锚点或指定变体。prop_states 写明可见面、握持位置、支撑点。动作中不翻面换字，必须翻面时明确前后状态。
3. 有字道具先确定文字属于哪一面。移动中拍无字背面、边缘或局部虚焦，落稳后硬切指定面特写。仅在指定面复用原字，不在另一面复制、透印或镜像；有明确背面文字时按背面原文。
4. 多个接触动作不要挤在一镜。只留关键动作，其他用出画、反应或硬切结果。难以表现的工具可只拍局部并用声音交代结果。"""

# Match short descriptions to nearby explicit citations, never to an arbitrary global anchor.
FAMILIES = (
    ("标签", "纸片", "纸条", "便签", "字条", "纸签"),
    ("票根", "小票", "票据", "收据", "发票"),
    ("卡片", "名片", "证件", "门禁卡", "工牌", "卡牌"),
    ("文件", "档案", "文档", "合同", "协议书"),
    ("钥匙", "钥匙串", "匙柄"),
    ("相片", "照片", "相纸"),
    ("招牌", "纸板", "价签", "标牌", "牌子", "告示牌"),
    ("手机", "智能机", "移动电话"),
    ("水杯", "杯子", "玻璃杯", "茶杯", "杯身", "杯口"),
    ("水瓶", "瓶子", "玻璃瓶", "瓶身", "瓶口"),
    ("包装袋", "纸袋", "袋子", "袋口"),
    ("包装盒", "纸盒", "盒子", "盒盖"),
)
PAPER = re.compile("标签|纸片|纸条|便签|字条|小票|票据|收据|纸签|卡片|名片|证件|工牌|照片|相片|招牌|纸板|标牌|价签|包装|书封|海报")
BACK = re.compile("背面|反面|背页")
MOVING = re.compile("夹起|夹着|挑出|捞出|捡起|提起|拎起|递给|接过|抽出|甩动|飘动|晃动|举起")
READ = re.compile("正面|读出|看清|清晰|可读|字样|字迹|印着|写着|露出.{0,6}字")


def visible(shot):
    return "，".join(shot.get(k) or "" for k in ("action", "start_state", "end_state"))


def bind(shots, anchors, fresh):
    """Resolve only unique matches in the same scene, including a following reveal."""
    props = {a["name"] for a in anchors if a.get("type") == "prop"}
    cited = [set(s.get("props", [])) & props for s in shots]
    notes = []
    for i, s in enumerate(shots):
        if s["segment"] not in fresh:
            continue
        text = visible(s)
        nearby = set()
        for j in (i - 1, i + 1):
            if 0 <= j < len(shots) and shots[j].get("scene") == s.get("scene"):
                nearby.update(cited[j])
        for family in FAMILIES:
            words = [w for w in family if w in text]
            if not words or any(w in name for name in s["props"] for w in family):
                continue
            matches = {name for name in nearby if any(w in name for w in family)}
            if len(matches) == 1 and not re.search("另一|别的|第二张|新的", text):
                name = next(iter(matches))
                s["props"].append(name)
                notes.append(f"{s.get('id') or f'S{i+1:02d}'} 根据相邻镜头将「{words[0]}」绑定为「{name}」")
    return notes


def lettering(project):
    """Index unique, already validated text by exact prop identity and printed side."""
    fields = {}
    def add(name, raw):
        field = craft.screen_text(raw)
        if field:
            key = (name, bool(BACK.search(field["position"])))
            fields.setdefault(key, {})[field["text"]] = field
    for a in project.get("anchors", []):
        if a["type"] == "prop":
            add(a["name"], a.get("screen_text"))
    for s in project.get("shots", []):
        names = s.get("props") or []
        field = craft.screen_text(s.get("screen_text"))
        if field and len(names) == 1 and not re.search("字幕|屏幕|画面左|画面右", field["position"]):
            add(names[0], field)
    return {key: next(iter(values.values())) for key, values in fields.items() if len(values) == 1}


def tool_rules(text, action=None):
    rules = []
    if re.search("手机|相机|平板电脑", text) and re.search("拍照|拍摄|拍下|拍图|照相|合影|扫码|扫描|录像|自拍|快门", text):
        if re.search("自拍|前置摄像", text):
            rules.append("前置镜头与屏幕同侧，朝向自拍者")
        elif "手机" in text or "平板电脑" in text:
            down = "俯拍桌面时后摄朝下、屏幕朝上，" if re.search("桌面|桌上|台面|平摊", text) else ""
            rules.append("后置镜头对准被摄物，屏幕朝操作者；" + down + "从屏幕侧只见屏幕或侧缘，不露后摄，机身不翻转")
        else:
            rules.append("相机镜头朝被摄物，取景器朝拍摄者")
    if re.search("筷子|筷尖|镊子|夹钳|夹子", text) and re.search("夹(?!钳|子)|挑|捞|提起|捡|拨", text):
        rules.append("手握柄端，两尖端分居物体两侧，先夹稳再抬起，物体不穿透或悬空")
    if re.search("杯|瓶|壶|罐", text):
        if re.search("饮用|喝|啜|饮下", text):
            rules.append("容器开口贴近嘴唇再倾斜，底部向外抬起，不穿过嘴唇")
        elif re.search("倒入|倒出|倾倒|斟|注入|倒水", text):
            rules.append("出液口对准接收容器后再倾斜，液流下落，回正即停止")
    if re.search("笔尖|钢笔|铅笔|毛笔|记号笔", text) and re.search("写(?!的|着|有|好|过)|绘制|画出|画了|划线|签名", text):
        rules.append("手握笔杆，笔尖接触书写面才留下笔迹，抬笔即停")
    if re.search("钥匙.{0,10}(?:插入|插进|开锁|拧动|转动)|(?:拧动|转动|插入|插进).{0,6}钥匙", text if action is None else action):
        rules.append("手握匙柄，钥匙齿端沿锁孔插入到位再转动")
    return rules


def protect(shot, fields):
    """Derive prompt-only constraints so edits cannot accumulate stale instructions."""
    text = visible(shot)
    names = shot.get("props") or []
    rules = tool_rules(text + "，" + "、".join(names), shot.get("action") or "")
    risks = shot.get("risk") or []
    risks = list(risks) if isinstance(risks, list) else [risks]
    for tag, words in craft.RISK_KEYWORDS.items():
        if any(w in (shot.get("action") or "") for w in words):
            risks.append(tag)
    if rules or (MOVING.search(text) and (names or PAPER.search(text))):
        risks.append("hand_fine")
    if re.search("纸片|纸条|纸张|湿标签|布料|衣摆", text):
        risks.append("soft_material")
    field = craft.screen_text(shot.get("screen_text"))
    printed = [n for n in names if PAPER.search(n) or (n, True) in fields or (n, False) in fields]
    if printed or PAPER.search(text):
        # End state wins over the initial side in a turnover shot.
        sides = re.findall("正面|背面|反面|背页", text)
        back = bool(sides and sides[-1] != "正面")
        if field and back and "正面" in field["position"] and not re.search("翻|转动", text):
            field = {}
        if not field and len(printed) == 1 and (READ.search(text) or back) and not MOVING.search(text):
            field = fields.get((printed[0], back))
        if field:
            side = "背面" if BACK.search(field["position"]) else "正面"
            rules.append(f"字样仅限指定{side}，另一面不复制、不透印、不镜像")
        elif back:
            rules.append("背面不复制正面字样，未指定背面字则留白，不透印")
        elif MOVING.search(text):
            rules.append("移动中只见无字边缘或虚焦表面，不翻面、不透字；落稳后再切字面")
        else:
            rules.append("保持同一物件正反面与印刷位置，非指定字面虚焦，不新增文字")
    if risks and not any("不" in c or c.startswith(("无", "未", "没有")) for c in shot.get("physics") or []) and not rules:
        rules.append("关键动作分清起止，接触后再移动，落稳停一拍，不穿透")
    return {**shot, "screen_text": field, "_guard": "；".join(rules), "_risks": list(dict.fromkeys(risks))}
