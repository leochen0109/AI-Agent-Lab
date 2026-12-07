<div align="center">

# AI Agent Lab · V5.2

**通用 LLM 数据处理与 Agent 工作流评测平台 × 多 Agent 视频创作实战系统**

围绕「**评工作流质量，而非底层模型抽卡运气**」核心理念打造的端到端 Agent 工程实验室

![Release](https://img.shields.io/badge/release-v5.3.0-blueviolet)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Next.js](https://img.shields.io/badge/Next.js-16-black)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688)
![Tests](https://img.shields.io/badge/offline%20tests-398%20passing-brightgreen)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)

[Agent Eval Studio](Agent%20Eval%20Studio/README.zh-CN.md) · [万镜 Video Agent](Video%20agent/README.md) · [集成契约](Shared/INTEGRATION_CONTRACT.md) · [项目进度](PROJECT_STATUS.md) · [AI 共享上下文](AI_WORKSPACE_CONTEXT.md)

</div>

---

## 🎯 仓库定位

`AI Agent Lab` 是一个由两个**松耦合、可独立运行**的项目组成的 Monorepo，展示如何为真实世界的多 Agent 应用建立**可追溯、可复现、可持续改进**的数据处理与评测闭环：

| 子项目 | 角色定位 | 核心能力 | 规格文档 |
|---|---|---|---|
| **[Agent Eval Studio](Agent%20Eval%20Studio/README.zh-CN.md)** | **通用 LLM 数据处理与 Agent 评测平台（V5.3）** | 保留完整 **8 阶段业务流水线**，通过 `DomainPack` 插件支持 Video / Coding / Customer Service / Data Analysis 等多类 Agent；内置 5 步离线 **Guided Demo**、阶段热力图对比、**AI/人工评审校准看板**、**单题容错与断点续跑基准**、**Markdown/HTML 报告一键导出**，V5.3 新增**第 8 阶段闭环自动改进**（只读开发集失败、晋升门槛防回归）与**显式模型选择**。 | [V5.3_Spec.md](Agent%20Eval%20Studio/docs/V5.3_Spec.md) · [V5.2_Spec.md](Agent%20Eval%20Studio/docs/V5.2_Spec.md) |
| **[Video Agent（万镜 Agent 本地版）](Video%20agent/README.md)** | **首个示范被测系统（SUT · V5.2）** | 对话式多 Agent AI 视频创作系统（制片人 + 编剧 / 主体设计师 / 导演 / 提示词工程师 / 摄影 / 配音 / 剪辑 / 质检），V5.2 新增总时长与说话人确定性自修复，并强化信息不足追问、极端时长（5s/120s）与英文需求抗压能力。 | [V5.2_Spec.md](Video%20agent/docs/V5.2_Spec.md) · [V5.1_Spec.md](Video%20agent/docs/V5.1_Spec.md) |
| **[Shared](Shared/INTEGRATION_CONTRACT.md)** | **跨项目集成契约** | 定义 HTTP 实时评测控制面（`/api/meta`、`WF-LIVE`、`I1–I4` 阶段追踪 / 项目级模拟媒体 / Token 统计 / 编辑快照）与只读文件导入规范。 | [INTEGRATION_CONTRACT.md](Shared/INTEGRATION_CONTRACT.md) |

---

## 📸 界面预览

| Agent Eval Studio（总览与趋势看板） | Agent Eval Studio（逐阶段热力图对比） |
|---|---|
| ![Agent Eval Studio 总览](Shared/images/eval_studio_overview.png) | ![Agent Eval Studio 基准热力图](Shared/images/eval_studio_benchmarks.png) |

<details>
<summary>点击展开：万镜 Video Agent 创作首页截图</summary>

![万镜 Agent 首页](Shared/images/video_agent_home.png)

</details>

---

## 🧭 核心评测理念

> **评测 Agent 的工作流质量（Workflow Quality），而不是底层视频模型的随机抽卡质量。**

- **属于 Agent 核心评测范围**：需求理解（Intake）、任务分类与拆解、剧本生成、主体锚点与状态变体、分镜设计、首帧/视频提示词编写、工具选择与参数校验、多轮编辑与下游过期传播、最终交付装配。
- **不属于 Agent 核心评测范围**：底层视频/图像模型的随机画质、审美、物理逼真度与口型自然度（视为外部服务）。生成的成片仅作为**非评分的演示产物与执行证据**保留。
- **被测系统不给自己打分**：Agent Eval Studio 独立实现确定性规则引擎与可选文本语义评审器，不采信被测 Agent 的自评结论。

---

## 🏗️ 系统架构与目录结构

```mermaid
flowchart LR
    subgraph Studio["Agent Eval Studio (:8790) · 通用 Agent 评测平台"]
        direction TB
        UI["<b>Web UI & Guided Demo</b><br/>Next.js 16 · ECharts · 热力图 · 报告导出"]
        PIPE["<b>8-Stage Evaluation Pipeline</b><br/>需求 → 分类 → 标准 → 执行 → 质检 → 数据集 → 基准 → 改进"]
        JUDGE["<b>Independent Judges & Calibration</b><br/>wf-rules-v1 · 分批 Text Judge · 人工校准 · 隐藏集冻结"]
        DP["<b>Domain Pack 插件层</b><br/>video_agent · coding_agent · cs_agent · data_agent"]
        UI --> PIPE --> JUDGE --> DP
    end

    subgraph Contract["Shared/INTEGRATION_CONTRACT.md · 集成契约"]
        direction TB
        C1["<b>HTTP Control Plane (I1–I3)</b><br/>/api/meta · project media_mode=mock<br/>/traces · llm_usage Token 统计"]
        C2["<b>Read-Only Artifacts (I4)</b><br/>eval/ 固定用例 · eval_*.json<br/>before/after 编辑快照"]
    end

    subgraph Agents["被测系统（Systems Under Test）"]
        direction TB
        VA["<b>Video Agent · 万镜 V5.2 (:8765)</b><br/>首个旗舰示范 · 制片人 + 8 专家 Agent<br/>状态变体 · 分镜密度 · 确定性自修复"]
        OA["<b>Multi-Domain Agents</b><br/>Coding · Customer Service · Data<br/>松耦合扩展接入"]
    end

    DP <-->|"WF-LIVE 实时评测"| C1
    C1 <-->|"模拟媒体 ¥0"| VA
    VA -->|"只读导出"| C2
    C2 -->|"独立重评"| JUDGE
    DP <-->|"Domain Adapter"| OA

    classDef studioBox fill:#eff6ff,stroke:#3b82f6,stroke-width:1.5px,color:#1e3a8a
    classDef judgeBox fill:#ecfdf5,stroke:#10b981,stroke-width:1.5px,color:#065f46
    classDef contractBox fill:#fffbeb,stroke:#f59e0b,stroke-width:1.5px,color:#78350f
    classDef sutBox fill:#f5f3ff,stroke:#8b5cf6,stroke-width:1.5px,color:#4c1d95
    classDef extBox fill:#f8fafc,stroke:#94a3b8,stroke-width:1.5px,stroke-dasharray: 4 3,color:#334155

    class UI,PIPE,DP studioBox
    class JUDGE judgeBox
    class C1,C2 contractBox
    class VA sutBox
    class OA extBox

    style Studio fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.5px,color:#0f172a
    style Contract fill:#fffdf5,stroke:#fcd34d,stroke-width:1.5px,stroke-dasharray: 5 4,color:#78350f
    style Agents fill:#faf5ff,stroke:#d8b4fe,stroke-width:1.5px,color:#3b0764
```

```text
AI Agent Lab/
├── README.md                        # 本仓库总览（中文）
├── AI_WORKSPACE_CONTEXT.md          # 多 AI 协作上下文（分工、评测边界、语言规范）
├── PROJECT_STATUS.md                # 双项目实时进度与实测证据看板
├── Shared/
│   ├── INTEGRATION_CONTRACT.md      # Video Agent ↔ Agent Eval Studio 集成契约（含 I1–I4）
│   └── images/                      # 总览 README 界面截图
├── Agent Eval Studio/               # 通用 Agent 评测与持续改进平台（:8790）
│   ├── AI_CONTEXT.md                # 平台 AI 开发上下文
│   ├── README.zh-CN.md / README.md  # 平台详细说明
│   ├── docs/                        # V4_Spec.md、V3_Spec.md、历史规格、v3_evidence.md、实施记录
│   ├── backend/                     # FastAPI + SQLAlchemy 2 + Domain Packs + Rules + Text Judge
│   ├── frontend/                    # Next.js 16 + React 19 + Tailwind 4 + Apache ECharts
│   ├── web/                         # 预构建静态前端（FastAPI 直接托管，运行时无需 Node）
│   └── tests/                       # 单元 / 集成 / Playwright E2E（全离线运行）
└── Video agent/                     # 万镜 Agent 本地版（:8765）
    ├── AI_CONTEXT.md                # Video Agent AI 开发上下文
    ├── README.md / README_EN.md     # 视频 Agent 详细说明
    ├── docs/                        # V4_Spec.md、ARCHITECTURE.md、API.md
    ├── app/                         # FastAPI + 制片人/专家 Agent + 校验/追踪/一致性引擎
    ├── eval/                        # 10 条需求 + 8 组多轮编辑固定用例
    ├── reports/V4/                  # V4 基线、迭代评测报告、M4 实测与 30 镜头抽查表
    └── tests/                       # 离线单测、集成测试与密钥扫描
```

---

## 📊 已验证的工程与实测指标

| 验证维度 | 实测结果 | 证据来源 |
|---|---|---|
| **离线自动化测试** | Agent Eval Studio **201 通过**（+22 Playwright E2E） · Video Agent **197 通过** · 密钥扫描 **0 泄露** | 本地 Windows 离线 `pytest` + Playwright E2E + `scan_secrets` |
| **发布级评测集（Release Tier）** | **54 条去重需求**（9 技能×4 + 8 边界 + 10 多轮编辑），固定 ID 确定性划分 **12/54 (22%) 隐藏集**，0 泄漏 | [V4_Spec.md](Agent%20Eval%20Studio/docs/V4_Spec.md) · [V4_Implementation_Notes.md](Agent%20Eval%20Studio/docs/V4_Implementation_Notes.md) |
| **54 题 Release v1 实测（`WF-LIVE`，v5.2.2 离线重评）** | 成功率 **`66.7% (36/54)`** · 平均质量 **`91.6%`** · dev `61.3%` / val `81.8%` / **hidden `66.7%`** · 多轮编辑（I5 实时预置）`9/10` · 干净镜头 `391/400` · 未知引用 `0` · 锚点误报 `10 → 1` | [v52_release_54_report.md](Agent%20Eval%20Studio/docs/v52_release_54_report.md) |
| **V5.0 工作流硬规则通过率** | V3 基线 `45/73 (62%)` → V4 `121/123 (98.4%)` → **V5.0 `111/112 (99.1%)`**（任务级硬规则 **`88.9% (16/18)`**） | [eval_v5_0.md](Video%20agent/reports/V4/eval_v5_0.md) |
| **未知锚点引用** | V3 基线 `26` → V5.0 **`0`** | [eval_v5_0.md](Video%20agent/reports/V4/eval_v5_0.md) |
| **多轮编辑一致性（I4 独立校验）** | V3 基线 `2/8` → V5.0 **`8/8 (100%)`**（经 I4 前后快照独立验证） | [eval_v5_0.md](Video%20agent/reports/V4/eval_v5_0.md) |
| **真实 `WF-LIVE` 联调（I1–I3）** | 全局 `real` 下自动项目级 `mock`（**¥0 媒体费**），捕获 `storyboard` 1 次自修复与 12 次 LLM Token 统计 | [v3_evidence.md](Agent%20Eval%20Studio/docs/v3_evidence.md) |
| **Text Judge 实测（`WF·v5_0`）** | 里程碑全线单调上升：`WF·baseline 11.1%` → `WF·v4 72.2%` → **`WF·v5_0 77.8% (14/18)`** · 平均质量 **`96.5%`** | [v3_evidence.md](Agent%20Eval%20Studio/docs/v3_evidence.md) |
| **多领域 8 阶段离线闭环** | `coding_agent`（`CODE-V1` vs `CODE-V2`）全 8 阶段离线跑通，与 `video_agent` 严格隔离 | [V3_Implementation_Notes.md](Agent%20Eval%20Studio/docs/V3_Implementation_Notes.md) |

---

## ✨ 亮点特性

### 1. Agent Eval Studio（通用评测平台）
- **通用多领域架构（Domain Pack）**：除旗舰 `video_agent` 领域外，已内置 `coding_agent` 完整离线示范（`CODE-V1` vs `CODE-V2` 跑通全部 8 阶段），以及 `cs_agent`、`data_agent` 扩展骨架。
- **严格来源标注**：所有数据与执行清晰区分 `WORKFLOW`（真实大模型 + 模拟媒体）、`REAL`、`IMPORTED`、`MOCK`、`VERIFIED`，模拟结果永不伪装为真实数据。
- **阶段级评测与首错归因**：按工作流顺序逐阶段判定通过/失败，自动定位**第一个出错的环节**，并支持按 `(首错环节 × 规则码)` 根因聚类。
- **隐藏测试集与不可变审计**：基于 `split-v2` 防泄漏分组，隐藏集在全站 API 层脱敏，仅经审计入口（`AccessLog`）可见；支持 `regression` 与 `release` 两级数据集治理。
- **零付费离线演示**：支持 `LDPS_OFFLINE=1` 全链路离线体验；所有付费模型调用均需显式确认，`WF-LIVE` 强制校验模拟媒体模式防误扣费。
- **第 8 阶段闭环自动改进（V5.3）**：改进器只读基线运行的开发集失败聚类，生成结构化补丁；模拟 Agent 自动生成候选版本 `AUTO-IMP-n` 并在开发集 + 验证集上重跑，**开发集成功率上升且验证集零回归**才晋升，否则回滚；真实 Agent 输出待人工应用的补丁，下次 `WF-LIVE` 一键验证。离线演示：`CODE-V1` 三轮迭代 dev `0% → 20% → 40% → 60%`。
- **显式模型选择（V5.3）**：解析、文本评审、视觉评审与改进模型均在界面上明确选择（`GET/POST /api/models`，只存模型名、不存密钥），绝不静默切换模型。
- **路线图**：**V6.0 有界递归自我改进（Bounded RSI）**：在人工批准的固定边界内（冻结评审与晋升门槛、独立元基准、预算与迭代上限、上线前人工签字），允许改进器提出对自身规划规则的修改。

### 2. Video Agent（万镜 Agent V4）
- **对话式多 Agent 视频创作**：一句话生成分场剧本、主体锚点三视图、专业分镜、首帧/视频提示词、配音对口型与自动成片（支持 9 个内置技能与 20+ 画风预设）。
- **V4 工作流质量工程（W1–W9）**：全环节 Trace 落盘（自动密钥脱敏）、确定性校验 + 单次修复、分镜动作/状态变化密度控制、起止状态与尾帧规划、锚点状态变体、多轮编辑全链路过期传播。
- **开放集成契约（I1–I4）**：支持 `GET /api/projects/{pid}/traces` 读取首次通过/修复后通过记录、项目级 `media_mode: "mock"`、项目级 `llm_usage` Token 统计与编辑前后快照导出。

---

## 🚀 快速开始（支持 100% 离线体验）

> **无需任何 API Key 即可离线体验两个项目的核心流程与演示模式。**

### 启动 Agent Eval Studio（默认端口 `8790`）

- **Windows**：进入 `Agent Eval Studio/`，双击 **`start.bat`**
- **macOS / Linux**：
  ```bash
  cd "Agent Eval Studio"
  ./start.sh
  ```
- 浏览器访问：http://127.0.0.1:8790（内置 Mock V1/V2/V3 基准、Coding Agent 多领域示范、Live Playground 8 阶段演示与 Workflow 评测视图）。

### 启动 Video Agent（默认端口 `8765`）

- **离线演示模式（免费，无需 Key）**：进入 `Video agent/`，Windows 双击 **`demo.bat`**（macOS/Linux 运行 `./demo.sh`）。
- **正式模式（需阿里云百炼 DashScope API Key）**：双击 **`start.bat`**（或 `./start.sh`），在设置页填写 Key 后使用。
- 浏览器访问：http://127.0.0.1:8765。

---

## 🧪 运行离线测试（0 费用）

**Windows (PowerShell)：**
```powershell
# 1. Agent Eval Studio 离线测试
cd "Agent Eval Studio"
$env:LDPS_OFFLINE="1"; $env:LDPS_FAST="1"; .\.venv\Scripts\python.exe -m pytest --ignore=tests/e2e

# 2. Video Agent 离线测试与密钥扫描
cd "..\Video agent"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m app.tools.scan_secrets
```

**macOS / Linux (Bash)：**
```bash
# 1. Agent Eval Studio 离线测试
cd "Agent Eval Studio"
LDPS_OFFLINE=1 LDPS_FAST=1 python -m pytest --ignore=tests/e2e

# 2. Video Agent 离线测试与密钥扫描
cd "../Video agent"
python -m pytest
python -m app.tools.scan_secrets
```

---

## 🤝 协作规范与文档索引

- 角色分工与研发红线：[AI_WORKSPACE_CONTEXT.md](AI_WORKSPACE_CONTEXT.md)
- 跨项目接口与报告契约：[Shared/INTEGRATION_CONTRACT.md](Shared/INTEGRATION_CONTRACT.md)
- 实时进度与实测证据：[PROJECT_STATUS.md](PROJECT_STATUS.md)
- Agent Eval Studio 详细文档：[README.zh-CN.md](Agent%20Eval%20Studio/README.zh-CN.md) · [V5.3_Spec.md](Agent%20Eval%20Studio/docs/V5.3_Spec.md) · [V5.2_Spec.md](Agent%20Eval%20Studio/docs/V5.2_Spec.md) · [V5.1_Spec.md](Agent%20Eval%20Studio/docs/V5.1_Spec.md) · [V5.0_Spec.md](Agent%20Eval%20Studio/docs/V5.0_Spec.md) · [v3_evidence.md](Agent%20Eval%20Studio/docs/v3_evidence.md)
- Video Agent 详细文档：[README.md](Video%20agent/README.md) · [V5.2_Spec.md](Video%20agent/docs/V5.2_Spec.md) · [V5.1_Spec.md](Video%20agent/docs/V5.1_Spec.md) · [V5.0_Spec.md](Video%20agent/docs/V5.0_Spec.md) · [V4_Execution_Report.md](Video%20agent/reports/V4/V4_Execution_Report.md)
