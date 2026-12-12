<div align="center">

# 万镜 Agent · 本地版

**对话式多 Agent AI 视频创作：一句话 → 剧本 → 主体锚点 → 片段分镜 → 原生音视频片段 → 成片**

本地复刻阿里云「万镜一刻（WonderClip）」的 Agent 模式，基于阿里云百炼四个核心模型：qwen4-max、qwen-image-3.0-pro、happywan-prime、qwen3.8-omni-flash

[![Repo](https://img.shields.io/badge/GitHub-AI--Agent--Lab-181717?logo=github)](https://github.com/leochen0109/AI-Agent-Lab)
![Version](https://img.shields.io/badge/version-6.3.0-7c5cff)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)

[中文](README.md) · [English](README_EN.md) · [架构](docs/ARCHITECTURE.md) · [API](docs/API.md) · [扩展](docs/CUSTOMIZATION.md)

</div>

> 非官方开源项目，与阿里云 / 万镜一刻无关联。需要使用你自己的阿里云百炼 API Key。

![首页](docs/images/home.png)

## ✨ 特性

- **对话即创作**：在左侧和「制片人 Agent」聊天，它调度编剧、主体设计师、导演、提示词工程师、摄影、剪辑师、质检一起干活，右侧实时出现剧本 / 主体 / 故事板 / 成片。
- **主体锚点，全片不崩脸**：自动提取角色、场景、道具，生成角色三视图、场景空镜、道具特写；之后每个镜头都带着这些设定图作为参考图生成。可上传真人照、商品图并锁定。
- **专业故事板**：景别、角度、运镜、时长、台词、旁白、出镜主体、转场、提示词全部可编辑，单镜重绘，历史版本一键切换。
- **声音直出（V6）**：台词、旁白、音效和配乐都写进片段提示词，由 happywan-prime 一次生成并对上口型；流程里没有配音、口型、配乐、语音识别环节。
- **一次多镜头（V6）**：导演把剧本拆成片段（每次调用 5-45 秒，默认 10 秒）和镜头（1-4 秒，每个镜头一个事件、写明起止状态），同一片段里的相邻镜头一次生成。
- **质量闸门（V6.3）**：检查镜头里提到的主体是否绑定参考图、原文硬约束是否落实、时长是否贴近目标；视频逐段生成，每段由 qwen3.8-omni-flash 自检，不过重生成一次；图片和视频提交按分钟限速；经典流水线移到 `app/classic/`。
- **接入开源 / 官方 Skill（V6.1）**：剧本按 screenwriting-skills，分镜按 clipshot 的镜头表规则，片段提示词按 HappyWan 官方提示词指南（happywan-pe）的结构；规则集中在 `app/agents/craft.py`，带反 slop 检查。
- **自动剪辑**：拼接、混音、定时字幕（另导出 SRT）、背景音乐、淡入淡出，导出 MP4。
- **改哪里只重做哪里**：「把第 3 镜改成特写」「白璃换成红衣服」「台词更有张力」，Agent 只返工受影响的部分。
- **9 个技能**：`/短剧创作` `/电影创作` `/资讯播报` `/商品种草` `/APP推广` `/暖心故事` `/创意美学` `/商品展示` `/音乐MV`，以及 20+ 画风预设。
- **省钱模式**：「动态分镜」用首帧做推拉摇移，免费预览节奏；满意的镜头再单独生成 AI 视频。没有 Key 时自动进入模拟模式。
- **资产库**：好用的角色 / 场景存起来，跨项目复用同一形象。
- **轻量**：纯 Python + 原生 JS，无需 Node / 数据库，ffmpeg 自带，Windows 双击启动。

## 📸 截图

| 故事板 | 主体锚点 |
|---|---|
| ![故事板](docs/images/storyboard.png) | ![主体](docs/images/anchors.png) |
| **剧本** | **成片** |
| ![剧本](docs/images/script.png) | ![成片](docs/images/film.png) |

> 截图为 `--demo` 演示模式（占位画面）。配置 DashScope Key 后由 qwen-image-3.0-pro 和 happywan-prime 生成真实画面与带声音的视频。

## 🚀 快速开始

### Windows

1. 安装 [Python 3.10+](https://www.python.org/downloads/)（或 Anaconda）。
2. 下载本仓库（`Code → Download ZIP` 或 `git clone`），双击 **`start.bat`**。
   首次运行会自动创建虚拟环境、安装依赖，并打开 http://127.0.0.1:8765
3. 左侧 **设置** → 填写 **DashScope API Key**（[百炼控制台](https://bailian.console.aliyun.com/) → API-KEY）→ **测试连接**。
4. 回到首页输入创意，例如：`/短剧创作 霸总误把女主当成小偷，结果发现她是失散多年的妹妹`，发送。

> 不想花钱先体验？双击 **`demo.bat`**：固定剧本 + 模拟画面，不需要任何 Key。

### macOS / Linux

```bash
git clone https://github.com/leochen0109/AI-Agent-Lab.git
cd "AI-Agent-Lab/Video agent"
./start.sh          # 正式模式
./demo.sh           # 演示模式
```

### 手动安装

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run.py [--port 8765] [--demo] [--no-browser]
```

也可以把 Key 写进 `.env`（参考 `.env.example`）。

## 🎬 工作流程（V6 原生音视频）

```
你：雨夜狐仙借伞，60 秒，国风
 └─ 制片人 Agent：说明计划，开始调度
     ├─ 编剧         → 分场剧本（screenwriting-skills：七步结构、起承转合、动作优于对白、潜台词）
     ├─ 主体设计师   → 角色·场景·道具锚点 + 角色音色描述
     ├─ 美术         → 设定图（qwen-image-3.0-pro，多参考图）
     ├─ 导演         → 片段分镜（clipshot：每镜一个事件、起止状态、景别调度、连续性）
     ├─ 提示词工程师 → 每个片段一条 HappyWan 提示词（概述 → @图N 参考绑定 → 全局设定 → 镜头 → 声音 → 不要）
     ├─ 摄影         → happywan-prime 一次生成整个片段（多镜头 + 对白 + 音效 + 配乐）
     ├─ 质检(可选)   → qwen3.8-omni-flash 看画面听声音
     └─ 剪辑师       → 拼接片段 + 字幕 → MP4 / SRT
```

文本阶段评测（不出图不出片，只花文本 token）：`python -m app.tools.eval_text_stage`，报告在 `reports/V6/`；没有 Key 时加 `--offline`。

## 🔍 工作流质量（V4 → V5.2.2）

本项目只对「从需求到工具调用」的工作流质量负责，视频模型随机生成的好坏不计入评分。当前版本的工作流保障：

- **阶段追踪（W1）**：剧本、主体、分镜、复核、提示词每一阶段的模型、提示词版本、输入、原始输出、校验结果和修复都记录在 `data/projects/<id>/traces/`（已脱敏），也可通过 `GET /api/projects/{pid}/traces` 读取。
- **确定性校验 + 一次修复（W2、W3、W9）**：`app/validate.py` 检查剧本、主体、分镜和提示词（未知引用、镜头过挤、台词超时、首帧与起止状态矛盾、无脸特写写口型等）。不合格先退回同一个 Agent 修一次，仍有硬性问题就在付费步骤前停下请用户确认。
- **自动修复**：时长、枚举值、总时长（只压缩画面余量，不动台词所需时长；仍超标时删去无台词空镜）、说话人与出镜角色、主体名称与剧本说话人对齐，都由确定性规则先修，记录在 `auto_fixes`。
- **起止状态与状态变体（W4、W5、V5-1）**：每个镜头有 `start_state` / `end_state`，有状态变化的镜头规划尾帧；角色换装、淋湿、昼夜、风暴与平静等前后不同的状态会做成 `基础名(状态)` 变体锚点，镜头按首帧状态选用。
- **修改一致性（W6、V5-3）**：改台词、外观、音色、画幅、画风时，只把受影响的提示词、首帧、尾帧、配音、视频和成片标记为过期；只改音色不会重画画面。
- **工具调用校验（W7、W8、V5-4）**：工具参数按 schema 校验，付费视频请求前核对模型能力与输入；每镜默认只生成一次视频；手部或物件特写的台词按画外音处理，不做口型驱动。
- **边界请求（V5.2）**：缺少主题的请求先问 2-3 个问题再开工；6 秒以内的短片 1-2 个镜头，长片按目标规划；画幅矛盾时说明选择或询问；英文需求正常处理。
- **与 Agent Eval Studio 对接（契约 I1-I5）**：阶段追踪接口（I1）、项目级模拟媒体（I2）、每个项目的大模型调用量 `llm_usage`（I3）、修改前后快照（I4）、仅模拟模式下的预置项目（I5，`seed_project`）。详见 [`../Shared/INTEGRATION_CONTRACT.md`](../Shared/INTEGRATION_CONTRACT.md)。

## 🧩 对照万镜一刻 Agent 模式

| 万镜一刻 | 本项目 |
|---|---|
| 首页「你想创作什么，告诉 Agent」，创作 / 视频 / 图片 / 音乐 | ✅ 同样的入口；视频、图片模式直接出单条素材；音乐模式上传配乐 |
| `/` 技能与模板卡片 | ✅ 9 个技能，可在 `skills.py` 自定义 |
| 编剧、导演、提示词工程师等多 Agent 协同 | ✅ 制片人 + 8 个专家 Agent，function calling 调度 |
| 剧本解析：对白解说 / 第一人称解说 | ✅ 对白演绎 / 旁白解说 / 第一人称解说 |
| 主体创作（角色 / 场景 / 道具）一致性 | ✅ 设定图作为多参考图；上传锁定；资产库复用 |
| 故事板、运镜指令 | ✅ 可视化逐镜编辑与重生成 |
| 生视频、声画同步 | ✅ Wan 2.7 I2V + TTS 驱动口型；也支持 R2V / HappyHorse |
| 在线剪辑、字幕、配乐 | ✅ 自动剪辑（暂无时间线手动剪辑） |
| 无限画布、3D 影棚、团队协同 | ❌ 不在本项目范围 |

## ⚙️ 配置

所有设置都能在 Web「设置」页修改，保存在本地 `data/settings.json`。

| 项 | 默认 | 说明 |
|---|---|---|
| DashScope API Key | 空 | 不填 = 模拟模式 |
| 地域 | 中国内地（北京） | 国际站 Key 选新加坡 |
| LLM / 视觉 | `qwen4-max` | 可换任何支持 function calling 的 OpenAI 兼容接口（DeepSeek、OpenAI、LM Studio…）。默认只用你选的模型，失败直接报错 |
| 图像模型 | `qwen-image-3.0-pro` | 同步接口，最多 3 张参考图（多参考图 i2i 已实测） |
| 视频模型 | `happywan-prime` | 原生音视频，单次 2-45 秒，多镜头提示词，最多 50 张参考图 |
| 质检 | `qwen3.8-omni-flash` | 同时看画面、听声音 |
| 每段一次生成 | 10 秒 | 5-45 秒，约每 3 秒一个镜头 |
| 镜头视频方式 | 首帧图生视频 | 参考图生视频 / 动态分镜（免费） |
| 台词音频 | 原生对白 | 视频模型直接说出（V6 起不再有配音和口型模型） |
| 质检 Agent | 关 | 开启后更稳但更贵更慢 |

> 已经保存过旧模型名？在「设置」顶部点「一键应用 SOTA 预设」，只改模型名，不动 API Key 和其他设置。设置页只列四个核心模型，清单于 2026-12-12 核验。

> 💰 视频生成是主要成本。推荐先用「动态分镜」确认分镜与节奏，再对满意的镜头点「生成视频」。默认 720P。

## 📁 项目结构

```
run.py                       启动入口
start.bat / demo.bat         Windows 一键启动 / 演示
start.sh / demo.sh           macOS / Linux
app/
  main.py                    FastAPI 接口
  settings.py  store.py      设置与项目存储（纯 JSON）
  validate.py                确定性校验与自动修复（剧本 / 主体 / 分镜 / 提示词）
  consistency.py             修改后的过期标记
  trace.py                   阶段追踪（W1）
  version.py                 /api/meta 版本指纹
  llm.py                     OpenAI 兼容 LLM 客户端（模型回退、JSON 修复、视觉）
  pipeline.py                生产流水线：设定图 / 首帧 / 配音 / 视频 / 合成
  media.py                   ffmpeg：动态分镜、字幕、混音、拼接
  demo_llm.py                离线演示大脑
  agents/orchestrator.py     制片人 Agent + 19 个工具
  agents/crew.py             专家 Agent 提示词
  agents/skills.py           技能与画风
  providers/dashscope.py     百炼：Wan 图像/视频、HappyHorse、Qwen3-TTS、临时上传
  tools/eval_workflow.py     工作流评测（真实大模型 + 模拟画面，输出 reports/V4/eval_<label>.json）
  tools/scan_secrets.py      密钥扫描
web/                         前端（原生 JS，无构建）
eval/                        固定评测用例：10 个需求 + 8 段修改对话
tests/                       离线测试（pytest）
reports/                     各版本执行报告与评测结果
docs/                        架构、API、扩展文档，各版本规格
data/                        运行后生成：设置、项目、资产库（已 gitignore）
```

## 🧰 运维与评审工具

| 命令 / 位置 | 用途 |
| :--- | :--- |
| 设置页「首页封面」或 `python -m app.tools.covers generate` / `select` | 为九个技能生成封面候选、人工挑选，选定后写入 `web/assets/covers/`（WebP + `manifest.json`） |
| 项目页「QA 审核」 | 处理 `Needs Review` 镜头：人工通过（可选候选）、人工判失败（可附修复要求并重新生成）、标记剧本问题 |
| 项目页「V1/V2 对比」 | 对有来源项目的 V2 项目逐镜盲选，结果写入 `reports/V2/ab_review.json` |
| `python -m app.tools.calibrate [--apply]` | 用人工结论统计各类模型检查的精确率与召回率；达到门槛的检查才可单独判失败 |
| 设置页「模型对比」或 `python -m app.tools.model_compare run --project <id>` | Wan 3.0 与 Wan 2.7 盲选对比，按选择设置镜头类型路由 |
| `python -m app.tools.scan_secrets` | 扫描日志、报告、项目数据中是否出现 API Key |
| 设置页「服务状态」 | 查看运行时长、正在进行的运行、今日花费；有运行时拒绝直接停止 |

后台运行（制作、质检、修复）会写入 `data/projects/<id>/runs/`，服务重启后显示为“已中断”，可在故事板顶部点「继续」，只处理未完成的部分；已提交给模型的任务会在重启后继续取回结果，不会重复付费。

## 🧪 开发与测试

```bash
pip install -r requirements-dev.txt
pytest -q                          # 197 个离线测试：演示大脑 + 模拟画面 + 伪造的 DashScope 请求
python -m app.tools.scan_secrets   # 推送前必须是 0 finding(s)
```

本目录的 `.github/workflows/ci.yml`（Windows 与 Ubuntu、Python 3.10 / 3.12）来自独立仓库时期；在 AI-Agent-Lab 单仓里 GitHub 只读取仓库根目录的工作流，所以它目前不会自动运行，请在本地跑上面两条命令。详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## ❓ 常见问题

- **双击 start.bat 闪退 / 找不到 Python**：从「Anaconda Prompt」或命令行进入本目录运行 `start.bat`，或安装 Python 时勾选 *Add to PATH*。
- **报「模型不可用」**：不同地域开放的模型不同，到设置里换成你账号可用的模型名。
- **某个镜头显示「动态分镜」**：视频模型失败时会自动用首帧代替，保证成片可合成；把鼠标移到标签上能看到原因，点「重新生成视频」重试。
- **数据在哪**：`data/projects/<项目id>/`，`project.json` 可直接查看和备份。

## 🧪 配套：Agent 评测与持续改进平台

[`../Agent Eval Studio/`](../Agent%20Eval%20Studio/) 是与本 Agent 并列的通用评测平台：把需求变成带版本的评测任务和评分标准，通过 HTTP（契约 I1-I5）实时驱动本 Agent 跑模拟媒体的工作流评测，或导入 `reports/V4/eval_*.json`，用独立的确定性规则和文本裁判打分，并支持人工抽检、版本对比、失败分析和回归检测。本 Agent 的自评结果只作参考，不作为评分依据。启动：进入该目录双击 `start.bat`，打开 http://127.0.0.1:8790。规格见其 `docs/`。

本项目规格：[`docs/V5.2_Spec.md`](docs/V5.2_Spec.md)（当前），依次建立在 [`V5.1`](docs/V5.1_Spec.md)、[`V5.0`](docs/V5.0_Spec.md)、[`V4`](docs/V4_Spec.md) 之上；更早的 V2、V3 规格保留在 `docs/` 中备查。

## 🙏 致谢

- [alibaba/lumenx](https://github.com/alibaba/lumenx)（MIT）：百炼 API 调用格式、画风预设。
- [HKUDS/ViMax](https://github.com/HKUDS/ViMax)（MIT）：多 Agent 分工与参考图一致性思路。
- 阿里云百炼：Qwen、Wan、Qwen3-TTS 模型。

详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 📄 License

[MIT](LICENSE) © 2026 Leo Chen
