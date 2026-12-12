"""HappyWan capability probe (paid, run by Leo on his own machine).

    python -m app.tools.probe_happywan            # all three cases, about 25-45 CNY at 720P
    python -m app.tools.probe_happywan --case 1   # one case only

What it checks, one call per case (720P, audio on):
  1. text-to-video, 10 s: does the model honour the "第N个镜头[a-b秒]" multi-shot syntax, speak the quoted dialogue
     and a voice-over narration line, and add the requested sound effects and music?
  2. reference mode, 10 s: two reference images (a character and a scene, drawn first with the image model) cited as
     图1 / 图2; does the character look like 图1 in every shot?
  3. reference mode, 15 s, two characters talking in shot-reverse-shot: is each line spoken by the right person,
     and does the cut count match the prompt?

Everything lands in data/probe_happywan/<stamp>/: the mp4 files, the exact prompts, the API usage and a summary.json.
Send summary.json (or just tell Claude the folder name) so the native pipeline can be tuned to what the model did.
API keys are never written to disk.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .. import settings
from ..providers.dashscope import DashScope

OUT_ROOT = settings.DATA_DIR / "probe_happywan"

CHAR_PROMPT = ("角色设定图，白色背景，全身正面站立：一位二十五岁的中国女生林夏，齐肩黑色短发，圆框眼镜，"
               "米白色针织开衫配浅蓝色衬衫，深灰色长裙，背一个棕色帆布包，神情温和。写实电影风格，柔和自然光。")
SCENE_PROMPT = ("场景设定图，无人物：雨天傍晚的老旧独立书店内部，木质书架摆满旧书，暖黄色吊灯，"
                "临街的大玻璃窗上挂着雨滴，窗外是模糊的霓虹街景，柜台上放着一台老式收银机。写实电影风格。")

CASE1 = (
    "写实电影风格，雨夜城市短片，16:9。\n"
    "第1个镜头[0-3秒] 大远景，缓慢推进：雨夜的老城街道，霓虹招牌倒映在积水里，一辆出租车驶过溅起水花。"
    "旁白（画外音，沉稳的中年男声）：“这座城市，每晚都有人在等一辆不会来的车。”\n"
    "第2个镜头[3-6秒] 中景，平视，固定：公交站台下，一个穿黑色风衣的年轻男人看了一眼手表，叹了口气。"
    "音效：雨打在站台顶棚上的密集声响。\n"
    "第3个镜头[6-8秒] 近景，手持：男人抬起头，对着镜头外的人说：“你也在等末班车？”\n"
    "第4个镜头[8-10秒] 特写，固定：一只撑着红伞的手伸进画面，伞面上的雨水滑落。\n"
    "全片背景音乐：低沉的钢琴与弦乐，节奏缓慢。不要出现字幕、水印或任何画面文字。"
)

CASE2 = (
    "写实电影风格。图1 是角色林夏的设定图（齐肩黑短发、圆框眼镜、米白开衫），图2 是旧书店场景。\n"
    "第1个镜头[0-3秒] 全景，缓慢推进：图2 的书店里，图1 推门进来，门上的铃铛叮当作响，她收起湿漉漉的雨伞。\n"
    "第2个镜头[3-6秒] 中景，跟拍：图1 沿着书架慢慢走，手指划过一排旧书的书脊。\n"
    "第3个镜头[6-8秒] 近景，平视：图1 抽出一本泛黄的诗集，轻声说：“原来你还在这里。”\n"
    "第4个镜头[8-10秒] 特写，固定：书页间夹着一张旧照片，滑落到地板上。\n"
    "环境声：窗外的雨声和书店里的老式挂钟滴答声。背景音乐：轻柔的吉他。人物外观在每个镜头里都与图1一致。"
    "不要出现字幕、水印或任何画面文字。"
)

CASE3 = (
    "写实电影风格。图1 是角色林夏（年轻女生，齐肩黑短发、圆框眼镜，声音清亮温柔），"
    "图2 是旧书店场景。另有一位书店老板老周：六十岁左右的男人，花白头发，深棕色毛衣，声音低沉沙哑。\n"
    "第1个镜头[0-3秒] 全景，固定：图2 的书店柜台前，图1 把一本诗集放在柜台上，老周从老花镜上方看她。\n"
    "第2个镜头[3-6秒] 近景，过肩（越过老周的肩膀）：图1 说：“老板，这本书里夹着一张照片。”\n"
    "第3个镜头[6-9秒] 近景，过肩（越过图1 的肩膀）：老周接过照片，愣了一下，说：“这是我二十年前拍的。”\n"
    "第4个镜头[9-12秒] 特写：照片上是年轻时的老周和一个女孩站在书店门口。\n"
    "第5个镜头[12-15秒] 中景，缓慢推进：老周抬起头看着图1，声音发颤：“你长得真像她。”图1 愣住。\n"
    "环境声：雨声。背景音乐：低回的大提琴，最后一个镜头渐强。每句台词只由指定的人物说出，口型与台词同步。"
    "不要出现字幕、水印或任何画面文字。"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", type=int, default=0, help="1, 2 or 3; 0 runs all three")
    ap.add_argument("--resolution", default="720P")
    ap.add_argument("--model", default="happywan-prime")
    args = ap.parse_args()

    s = settings.load()
    if not s.get("dashscope_api_key"):
        raise SystemExit("没有配置 DashScope API Key")
    ds = DashScope(s)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(OUT_ROOT) / stamp
    out.mkdir(parents=True, exist_ok=True)
    summary: dict = {"stamp": stamp, "model": args.model, "resolution": args.resolution, "cases": {}}
    cases = [args.case] if args.case else [1, 2, 3]

    refs: list[Path] = []
    if any(c in (2, 3) for c in cases):
        print("[refs] 生成两张参考图（角色、场景）…")
        refs = [ds.image(CHAR_PROMPT, out / "ref_1_character.png", size="1280*1280"),
                ds.image(SCENE_PROMPT, out / "ref_2_scene.png", size="1664*928")]

    plan = {1: (CASE1, [], 10), 2: (CASE2, refs, 10), 3: (CASE3, refs, 15)}
    for c in cases:
        prompt, rr, dur = plan[c]
        (out / f"case{c}_prompt.txt").write_text(prompt, encoding="utf-8")
        print(f"[case {c}] 提交 {dur}s，参考图 {len(rr)} 张 …")
        t0 = time.time()
        try:
            path, info = ds.video_native(prompt, out / f"case{c}.mp4", refs=rr, duration=dur, ratio="16:9",
                                         resolution=args.resolution, model=args.model)
            summary["cases"][c] = {"ok": True, "file": path.name, "seconds": round(time.time() - t0, 1), **info}
            print(f"[case {c}] 完成：{path}  用时 {time.time() - t0:.0f}s  usage={info.get('usage')}")
        except Exception as e:  # noqa: BLE001
            summary["cases"][c] = {"ok": False, "error": str(e)[:600], "seconds": round(time.time() - t0, 1)}
            print(f"[case {c}] 失败：{e}")
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n全部完成，结果在 {out}")


if __name__ == "__main__":
    main()
