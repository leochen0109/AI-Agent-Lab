<div align="center">

# AI Agent Lab · V6.3

**以视频 Agent 为运行环境，为模型后训练提供任务和评分标准**

![Release](https://img.shields.io/badge/release-v6.3.0-blueviolet)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Next.js](https://img.shields.io/badge/Next.js-16-black)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)

[万镜 Video Agent](Video%20agent/README.md) · [Agent Eval Studio](Agent%20Eval%20Studio/README.zh-CN.md) · [V6 规格](V6_Spec.md) · [项目进度](PROJECT_STATUS.md)

</div>

---

## 这是什么

一个由两个可独立运行的项目组成的 Monorepo：

| 子项目 | 作用 |
|---|---|
| **[万镜 Video Agent](Video%20agent/README.md)**（本地端口 `8765`） | 对标阿里云万镜一刻的 Agent 模式。输入一句话，制片人 Agent 自己调度编剧、主体设计、分镜、片段提示词、视频生成和剪辑，产出带完整轨迹的成片。它是数据的运行环境。 |
| **[Agent Eval Studio](Agent%20Eval%20Studio/README.zh-CN.md)**（本地端口 `8790`） | 后训练数据平台。决定做哪些任务、每个任务怎么判，把 Agent 跑出来的成片标注、复核后做成版本化的数据集，导出给模型团队。 |

两项核心贡献：

1. **Taxonomy 派生多样任务**：视频 Taxonomy `tax-video-v1`（结构取自 3DCodeFactory，10 个域、56 个叶子）给每条任务打主叶子、其他叶子和内容形式，算出覆盖率，再针对缺口派生新任务。
2. **任务专属 Rubric 自动生成**：按分类和需求原文组合检查项，每项写明查什么、怎么查（代码规则 / 读文本 / 看成片）、为什么查；成片分段送检时写明多段怎么合并（`rubric-video-v2`）。

## 界面

| 万镜 Video Agent 首页 | 我的项目 |
|---|---|
| ![首页](Shared/images/video_agent_home_v63.jpg) | ![我的项目](Shared/images/video_agent_projects_v63.jpg) |

## 数据流

```mermaid
flowchart LR
    REQ[(需求语料)] --> TAX["Taxonomy<br/>打标 · 覆盖统计 · 缺口派生"]
    TAX --> TASK[(任务)]
    TASK --> AGENT["视频 Agent 执行"]
    AGENT --> FILM[(成片 + 轨迹)]
    TASK --> RUB["Rubric 生成"]
    RUB --> R[(任务专属 Rubric)]
    R --> FUN["三层标注漏斗<br/>规则 → 分模态模型 → 复核"]
    FILM --> FUN
    FUN --> GATE["入集门禁"] --> DS[(版本化数据集)] --> HB["Harbor 导出"]
    DS -.发布后重新统计覆盖.-> TAX
```

- **Video Agent**：制片人 Agent（qwen4-max 函数调用）循环调用工具；两层分镜（片段一次调用，镜头写明动作和起止状态）加主体设定图（qwen-image-3.0-pro）锁定外观；happywan-prime 一次生成画面和声音。每个环节过质量闸门：规则校验，不过修一次，还不过就停下来问用户。
- **Studio**：三层标注漏斗。确定性规则零成本先查；文本项交给 qwen4-max，成片项交给 qwen3.8-omni-flash 分段看片；低置信、冲突或贴近及格线的进复核。每条标注都带结论、证据、出错环节和置信度，没复核的样本不能入集。

## V6.3 更新

- **Agent 质量闸门**：检查镜头里提到的主体有没有绑定参考图、原文硬约束有没有落实、时长是否贴近目标；视频逐段生成，每段自检，不过重生成一次；模型调用限速。
- **Rubric `rubric-video-v2`**：每项写明多段结果怎么合并（一致性每段都要过，卖点出现一次就算）。
- **归因**：按实际发送的参考图判断问题出在哪一环，比如提示词提到了主体却没附它的参考图，就归到片段提示词。
- **人工打标页**改用 `tax-video-v1`：可改主叶子、其他叶子和内容形式，模型原答案保留，统计人机一致率。
- **数据集 v5**：15 条真实样本按 v2 重新标注和复核。
- **派生到成片的完整实例**：从空叶子「食物·菜品」派生任务，人工校正分类后一键出片，标注通过。

已知待改：成本预估和 Agent 实际出片的分辨率要对齐；归因还要把主体设定图拿进来对照。

## 快速开始

需要阿里云百炼（DashScope）API Key 才能真实出片；不填 Key 也能离线浏览和跑测试。

- **Video Agent**：进入 `Video agent/`，Windows 双击 `start.bat`（macOS / Linux 运行 `./start.sh`），打开 http://127.0.0.1:8765 。离线演示用 `demo.bat` / `./demo.sh`。
- **Agent Eval Studio**：进入 `Agent Eval Studio/`，双击 `start.bat`（或 `./start.sh`），打开 http://127.0.0.1:8790 。

离线测试（不花钱）：

```bash
cd "Agent Eval Studio" && LDPS_OFFLINE=1 LDPS_FAST=1 python -m pytest --ignore=tests/e2e
cd "../Video agent" && python -m pytest && python -m app.tools.scan_secrets
```

## 目录

```text
AI Agent Lab/
├── Video agent/            # 万镜 Agent 本地版（FastAPI + 原生 JS 前端）
├── Agent Eval Studio/      # 后训练数据平台（FastAPI + Next.js 静态前端，web/ 已预构建）
├── Shared/                 # 跨项目契约、共享词表（slop.json）、截图
├── 答辩汇报_V6.2_20261212/  # 答辩 PPT 各版本与预览
├── V6_Spec.md              # V6 规格
├── V6.3_修复规格.md         # V6.3 修复清单
└── PROJECT_STATUS.md       # 进度与验证记录
```

V5 及更早的说明（通用 Agent 评测平台、8 阶段流水线、WF-LIVE 等）保留在各子项目 README 和 `docs/` 里备查。

> 非官方项目，与阿里云 / 万镜一刻无关联。需要使用你自己的阿里云百炼 API Key。
