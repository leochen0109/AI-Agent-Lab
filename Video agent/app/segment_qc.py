"""Check native segment takes independently. Infrastructure errors do not justify another paid take."""
import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from . import media, qa, settings


def inspect_clip(path):
    issues = []
    try:
        probe = media.probe(path)
        if not probe["width"] or not probe["duration"]:
            issues.append("视频无法解码")
        if not probe["has_audio"]:
            issues.append("缺少音轨")
        report = media.run(["-loglevel","info","-xerror","-i",path,"-vf",
                            "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=-50dB:d=2","-f","null","-"])
        for key, message in (("black_start:", "黑屏"), ("freeze_start:", "静帧")):
            if key in report:
                issues.append(message)
    except Exception:
        issues.append("解码失败")
    return issues


def thumbnail(path):
    with Image.open(path) as img:
        img.thumbnail((480,480))
        buf = BytesIO()
        img.convert("RGB").save(buf,"JPEG")
        return base64.b64encode(buf.getvalue()).decode()


def check(pid, path, refs, names, cfg, real):
    result = {"issues": inspect_clip(path), "model": None}
    if not real or not cfg.get("segment_review", True) or any("解码" in err for err in result["issues"]):
        return result
    try:
        with TemporaryDirectory() as tmp:
            clip = Path(tmp)/"segment.mp4"
            media.run(["-i",path,"-vf","scale=-2:360","-preset","veryfast","-c:v","libx264","-c:a","aac",clip])
            video = base64.b64encode(clip.read_bytes()).decode()
        images = [thumbnail(ref) for ref in refs]
        prompt = ("参考图依次为：" + "、".join(names) +
                  "。只检查本段出镜主体是否与对应设定图一致、画面是否明显崩坏。只输出 JSON，ok 为布尔值，reason 为简短理由。")
        model = cfg["omni_model"]
        amount = qa.UNIT_COST_CNY["omni_qa"]
        with qa.reserve(pid,amount,cfg):
            response = qa._omni_video_json(settings.llm_key(cfg), settings.llm_base(cfg),model,video,prompt,images)
            qa.record_cost_and_call(pid,amount,{"model":model,"request_type":"segment_review"})
        if not isinstance(response,dict) or type(response.get("ok")) is not bool:
            raise ValueError("质检未返回布尔值 ok")
        result["model"] = model
        result["reason"] = str(response.get("reason",""))[:300]
        if not response["ok"]:
            result["issues"].append(result["reason"] or "主体或画面异常")
    except Exception as exc:
        result["warning"] = qa.redact_secrets(str(exc))[:200]
    return result


def generate_checked(generate, inspect):
    attempts = []
    for index in range(2):
        try:
            take = generate(index)
        except Exception as exc:
            if not attempts:
                raise
            attempts[-1]["retry_error"] = qa.redact_secrets(str(exc))[:200]
            break
        attempts.append(inspect(take[0]))
        if not attempts[-1]["issues"]:
            break
    return take, attempts
