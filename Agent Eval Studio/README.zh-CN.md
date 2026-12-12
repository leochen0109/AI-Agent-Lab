# Agent Eval Studio · LLM 数据处理解决方案

[English](README.md) | 简体中文

一个面向 Agent 的评测与持续改进平台，第一个场景是视频 Agent：把真实需求变成结构化、带版本的评测任务，
让不同版本的 Agent 去执行，按加权评分标准（Rubric）给每个结果打分，把不确定的结果交给人工审核，
并在冻结的基准数据集上对比版本，从而回答三个问题：改动是否真的有效、哪里变差了、下一步该修什么。

## 当前版本 6.3.0（2026-12-13）

V6.3 在 6.1 的数据线上做了这些修改：
- 评分标准升到 `rubric-video-v2`：成片分段送检，每项写明多段结果怎么合并（`aggregate`: all / any）。
- 标注漏斗 `funnel-v6.3`、`annotation-skill-v6.3`：按实际发送的参考图归因；复核记录写明来源（模型或规则兜底）；复核 Skill 为 `review-arbiter-skill-v6.3`。
- 人工标注入口改用 `tax-video-v1`：主叶子（按 10 个域分组）、其他叶子、内容形式；保存后写回任务分类并记标注人，模型原答案保留（`PUT /api/line/tasks/{id}/category`、`GET /api/line/category/agreement`）。
- 真实成片候选与可运行任务（`/api/line/runs/candidates`、`/api/line/tasks/runnable`），一键发起真实运行并自动导入。
- 正式数据集 v5：15 条真实样本按 v2 重新标注和复核。

以下是 6.1 的说明。

### 6.1.0（V6 Rev 4，2026-12-12）

规格：仓库根目录 [`../V6_Spec.md`](../V6_Spec.md)（目标文档 `../产品优化方案.txt`）。平台定位已升级为**服务下游模型团队的后训练数据供给**，
评测边界放开为包含真实成片（画面 + 原生声音）的端到端评测。界面只保留中文，左侧 6 个主页面，从上到下就是演示顺序：

| 页面 | 内容 | 接口 |
|---|---|---|
| 总览 | 后训练闭环看板：任务、真实成片、已标注、最新数据集 | `GET /api/line/overview` |
| 任务与分类（B1） | 五步演示流：真实需求 → 维度和子类（tax-v6）→ 主/辅类别 → 数量和缺口 → 按缺口派生草稿任务 | `/api/line/b1/*` |
| 评分标准（B2） | `rubric-cat-v6`：主/辅类别决定检查重点，硬性/软性项、权重（合计 100）和理由 | `/api/line/b2/*` |
| 任务执行（B3） | 明确开启的真实成片模式（先估算、单条超过 ¥100 需确认）、导入已完成成片、执行记录 | `/api/line/runs*` |
| 数据标注（B3） | 三层漏斗 + AI 复核 + 失败归因；人工标注入口保留 | `/api/line/runs/{id}/label`、`/api/line/attribution` |
| 数据集与交付（B3+B4） | 入集门禁与正式版本；Harbor 任务包导出、格式与 Mock 运行校验、四步演示 | `/api/line/datasets*`、`/api/line/harbor/*` |

Skill 体系在 `backend/skills/`：taxonomy、rubric、annotation（通用底座 + 按主类别子 Skill）、review_arbiter，版本号写进每条产出记录。

常用脚本：
- `python scripts/v6_reset.py --archive-only | --clear | --restore <文件>`：归档（完整副本 + 压缩快照 + 恢复校验）、清空运行数据、恢复。
- `python scripts/v6_line.py [--models] [--relabel] [--import <视频 Agent 项目 id>]`：打标 → 导入真实成片 → 演示样本 → 标注与复核 → 新的正式版本 → Harbor 校验。
  加 `--models` 才会调用 qwen4-max 和 qwen3.8-omni-flash（需要 Key），否则全部离线、零费用，页面上标为「离线标注」。

以下是 6.0 之前的说明，保留备查。

版本 5.3.0。规格说明：[`docs/V5.3_Spec.md`](docs/V5.3_Spec.md)（V5.3：第 8 阶段闭环自动改进，只读开发集失败、候选版本在开发集 + 验证集上重跑、开发集提升且验证集无回归才晋升；显式模型选择 `GET/POST /api/models`；文本评审截断 JSON 时对半拆批重评。有界递归自我改进留到 V6.0）、[`docs/V5.2_Spec.md`](docs/V5.2_Spec.md)（V5.2 发布运营：评审校准的混淆计数与隐藏集冻结就绪度、
单任务故障隔离与 `POST /api/benchmarks/{id}/resume` 继续运行、`GET /api/benchmarks/report?ids=…&format=md|html&lang=en|zh` 导出报告）、[`docs/V5.1_Spec.md`](docs/V5.1_Spec.md)（V5.1 前端打磨：按发布顺序排列并带热力色的阶段对比、
连贯的演练场流水线、总览重点栏、工作流页面重排、演示聚焦；不改评分、规则、评审或数据表）、[`docs/V5.0_Spec.md`](docs/V5.0_Spec.md)（V5.0 高管演示打磨：演示引导、里程碑趋势与工作流提升栏、
人工复核同步刷新已完成的基准），基于 [`docs/V4_Spec.md`](docs/V4_Spec.md)（V4 集成发布：WF-LIVE 实时互通、发布级基准数据集、部署可移植性）和
[`docs/V3_Spec.md`](docs/V3_Spec.md)（完整架构：八阶段流水线、Domain Pack、只评工作流的评测边界）为基础。
历史增量规格（[`V2.1`](docs/V2.1_Spec.md)、[`V2.0`](docs/V2.0_Spec.md)、[`V1.1`](docs/V1.1_Spec.md)）保留备查。
实现说明见 [`docs/V3_Implementation_Notes.md`](docs/V3_Implementation_Notes.md)。

V5.0 新增内容（全部离线，$0）：
- 演示引导（侧边栏和总览页顶部）：5 步、约 3 分钟的引导演示，每步一键跳转并附讲解要点
  （总览、实时演练场、阶段轨迹、真实工作流对比、编码 Agent CODE-V1 对比 CODE-V2），中英文均可。它只做页面跳转，不调用任何接口。
- 里程碑：`POST /api/benchmarks/{id}/pin` 切换（或用 `{"pinned": true|false}` 直接设定）`config.pinned`；
  `GET /api/overview?milestones_only=true` 只画已标记的运行。这只是视图筛选：不会在其他页面隐藏或删除任何运行，KPI 仍统计全部运行。
  种子数据会把预置运行（V1 至 V3、CODE-V1、CODE-V2）标为里程碑。
- 工作流提升栏：`GET /api/overview` 返回 `workflow_impact`，按发布顺序对比最早和最新一次真实工作流运行
  （镜头干净率、未知引用、修改一致性及差值），并跟随“仅看里程碑 / 全部运行”视图。
- `POST /api/reviews/{eid}` 现在会刷新所有评过这次执行的已完成基准的 `EvaluationResult` 和 `BenchmarkRun.metrics`
  （与文本评审用的是同一个函数），并返回 `refreshed_runs` / `skipped_runs`。AI 标注从不被修改。
- `GET /api/meta` 返回 `platform_version: 5.3.0`、`spec: docs/V5.3_Spec.md`；规则、评分标准、计分和划分的版本标识都不变。

V4 新增内容（全部离线，$0）：
- 只要媒体是模拟的，就可以选择 WF-LIVE：可以是全局模拟，也可以在视频 Agent 支持时按项目模拟（契约 I2）。
  适配器仍会拒绝任何没有模拟媒体的运行，并在发送第一轮对话前检查新建的项目。
- `Video Agent Workflow Release v1`：54 条互不重复的工作流需求（9 个 skill 各 4 条、8 条边界用例、10 组多轮编辑），
  发布级（release），split-v2 划分，隐藏测试集 12 条。种子数据会自动导入；`POST /api/domains/video_agent/release-dataset/import`
  可幂等地重新导入。冻结前，每条隐藏样本仍需有经人工审核的参考执行。
- `GET /api/meta` 返回 `platform_version: 4.0.0`；所有规则、评分标准、计分和划分的版本标识都不变，旧数据库、标注和缓存仍可对比。
  迁移语句在 SQLite 与 PostgreSQL 间可移植。
v2 的代码（缺陷 F1 至 F7、功能项 U1 至 U11、§4 设计决定）已实现并有自动化测试覆盖。
§6.2 要求的真实使用证据（V1 至 V6）另算：已检查和尚未完成的内容见 [`docs/v2_evidence.md`](docs/v2_evidence.md)。

```
需求 → 任务 → 能力分类 → 子任务 → 评分标准 → Agent 执行 → 轨迹 + 产物
     → AI 标注 → 人工审核 → 数据集版本 → 基准测试 → 失败分析 → 改进 → 回归测试
```

## 功能一览

| 页面 | 作用 |
|---|---|
| 总览 | 关键指标（任务数、执行数、成功率、质量分、待审数量、数据集版本、最新基准、真实执行数）、版本趋势、失败与类别分布、最近执行。每个指标和图表都可以点击下钻。 |
| 工作流 | 规格 v2.1。导入视频 Agent 的固定用例和它自己的评测报告，用本平台的规则逐环节重新检查（需求理解、剧本、锚点、分镜、提示词、工具调用、成片装配、修改一致性），按环节对比版本，按需运行文本评审器，并以文字方式抽查镜头。 |
| 实时评测台 | 输入一条需求，实时观看 8 个真实阶段：解析、分类、拆解、评分标准、执行（模拟 V1/V2/V3 与真实万镜 Agent）、产物、AI 评估、最终报告；一键把任务加入数据集。 |
| 需求 | 录入真实或专家需求并预览解析结果。可以直接发布，也可以先存草稿、修改解析结果、确认后再发布。生成时提示近似任务。可生成模板变体（SYNTHETIC）、边界样例（EDGE），或由模型起草、人逐条采纳的候选任务。 |
| 任务浏览 | 搜索与筛选任务；任务详情含来源、解析槽位、子任务、评分标准、全部执行记录，并可按版本直接运行。 |
| 能力分类 | V6.1 视频 Taxonomy `tax-video-v1`：结构采用 3DCodeFactory（10 个一级域、56 个叶子，保留叶子编号），名称和说明为中文；旭日图（内圈域、外圈叶子）加论文 Table S1 口径的统计，以及真实成片和正式样本数。tax-v1/v2 的旧分类页移到 legacy（`/tasks/?tab=legacy-tree`）。 |
| 评分标准 | 编辑评分项、权重、硬性 / 软性类型与验证方式。保存即生成新版本，旧结果仍指向打分时使用的版本。 |
| 执行记录 | 全部运行与筛选；三栏轨迹查看器（时间线、步骤 / 工具调用详情、视频与产物），以及每位评委对每个评分项的依据。可以取消运行中的任务、重新评审、重复评分以测量稳定性、导入已完成的万镜项目。 |
| 视频审核 | 按 review-policy-v2 分流的待审队列；播放视频、重新打分、确认 / 修改 / 拒绝。人工结论成为最终结果，标记为 VERIFIED。隐藏样本需填写复核人姓名才能打开，每次打开都有记录。按评审器版本显示 AI 与人工的一致率。 |
| 数据集 | 带版本的数据集，开发 / 验证 / 隐藏划分防泄漏，质量检查，发布（不可修改）与冻结。冻结需要审批人、足够数量的隐藏样本，且每个隐藏样本都有经人工复核的参考执行。可基于旧版本建新版本，并发起基准测试。 |
| 基准对比 | V1 / V2 / V3（以及 REAL）对比：分组指标、版本趋势、类别 × 版本热力图、质量与成本、逐任务差异（高亮回归，可按类别、难度、来源筛选）。真实运行先显示费用预估并要求确认；运行可取消；失败任务可作为 regression 样本加回数据集。两次运行的评审器、计分规则或数据不同时给出警告。 |
| 失败分析 | 失败分类分布、按任务类型与难度的失败率、类别 × 版本热力图、失败在版本间的变化、最差案例并可跳转轨迹。 |
| 改进追踪 | 由基准失败自动生成的改进提议（模板或 Qwen），采纳 / 实现 / 在下一版本上验证，并列出改进与回归的类别。 |

界面支持英文和简体中文：点击侧边栏底部的 `EN / 中文` 按钮切换（会记住选择；首次访问跟随浏览器语言）。
用户写的或模型生成的文字（需求原文、视觉评委的依据、LLM 生成的提议）按原文显示；后端固定模板产生的文字
（如评分项描述、规则评委的依据）会按所选语言显示。

所有数据都带来源标记：REAL（真实用户需求或真实 Agent 执行）、EXPERT（团队编写）、SYNTHETIC（合成变体）、
EDGE（边界样例）、MOCK（确定性模拟器生成，视频画面本身带有“MOCK · Vx”水印）、VERIFIED（经人工审核）。
模拟结果永远不会被当作真实结果展示。

## 快速开始

Windows：双击 `start.bat`。macOS / Linux：运行 `./start.sh`。然后打开 http://127.0.0.1:8790 。

首次启动会创建 `.venv`、安装 Python 依赖、在缺少 `web/` 且装有 npm 时构建界面，并导入示例数据和三组预置基准
（约 3 分钟，全程离线）。之后启动只需几秒。

从 v1.1 升级：直接启动即可。已有的 `data/ldps.db` 会在首次启动时原地升级（也可运行 `python -m backend.migrate`），
旧文件保留为 `data/ldps.db.pre-v2.bak`。不删除任何记录；旧分数保留原评审器版本（`judges-v1`），原来存为 "confirmed" 的需求改记为 "published"。

环境要求：Python 3.11+。只有需要重新构建界面时才需要 Node.js 20+（`web/` 是由 FastAPI 直接提供的静态导出，运行时不需要
Node）。ffmpeg 通过 `imageio-ffmpeg` 自带。

手动运行：

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt     # Windows 用 .venv\Scripts\pip
cd frontend && npm install && npm run build && cd ..                  # 输出到 ../web
LDPS_FAST=1 .venv/bin/python -m backend.seed                          # 加 --reset 可从头重建
.venv/bin/python -m uvicorn backend.main:app --port 8790
```

前端热更新开发：后端跑在 8790，然后执行
`cd frontend && NEXT_PUBLIC_API=http://127.0.0.1:8790 npm run dev`，打开 http://localhost:3000 。

## 3 分钟演示

详见 [`docs/demo_script.zh-CN.md`](docs/demo_script.zh-CN.md)。简要流程：实时评测台 → “海滩示例” → 开始评测。

输入：“Generate a 10-second cinematic video of a person running on a beach at sunset, with a 16:9 aspect ratio.”

| 步骤 | 结果（由 `tests/integration/test_playground_flow.py` 复现） |
|---|---|
| 解析 | 主体 person，场景 beach · sunset，动作 running，风格 cinematic，10 秒，16:9 |
| 分类 | 视频生成 / 文生视频，难度中等 |
| 评分标准 | 7 项：3 个硬性项（时长、画幅、可播放）、4 个软性项（主体、场景、动作、风格），权重合计 100 |
| V1 | 生成 6 秒片段 → 硬性项“时长”不通过 → 任务失败，类别为约束违反 |
| V2 | 硬性项全部通过，质量 ≥ 0.70 → 成功 |
| 基准 | 在已发布的“视频 Agent 核心集”v1 上：V1 成功率 12%，V2 73%，V3 85%（离线导入、未含真实执行）；V3 修好了字幕类任务，但部分 9:16 任务出现回归（回归率 > 0），可在基准对比与改进追踪中看到 |

## 真实 Agent 与模型评委

- 真实视频 Agent：启动同级目录的 [万镜 Agent](https://github.com/leochen0109/wanjing-agent-local)（`../start.bat`，端口 8765）。
  侧边栏会显示其状态；在实时评测台勾选“REAL”，或在任务详情页点击运行。真实运行会调用付费的百炼 API，耗时以分钟计，
  因此界面会先要求确认。结果标记为 REAL，并保存对话、工具调用、分镜首帧、字幕、成片、Agent 设置与重试次数。
- Agent 版本：Agent 通过 `/api/meta` 报告版本，每个构建单独登记（`REAL·xxxxxx`），不同构建的结果不会混用或复用。
  读不到版本的 Agent 可以单次执行，但不能跑基准测试。
- 取消与费用上限：单次执行和基准测试都可以取消（已完成的结果保留）。估算费用超过 `LDPS_REAL_COST_CAP_USD`（15 美元）
  的执行会被停止。Agent 只在步骤之间检查取消信号，所以正在进行的步骤仍会跑完并计费；平台会等待并记录 Agent 是否已停下。
  所有金额都是估算，以实际账单为准。
- 导入已有万镜项目：执行记录页的按钮，或 `POST /api/executions/import-wanjing`（不带参数时导入同级目录下最新完成的项目）。
  `backend.seed` 会自动导入已完成的项目。
- Qwen 解析、任务起草与 Qwen3-VL 评委：设置 `DASHSCOPE_API_KEY`（或复用万镜 Agent 已保存的密钥）。没有密钥或设置
  `LDPS_OFFLINE=1` 时，使用规则解析器、固定模板、规则评委，以及针对模拟输出的启发式评委。没有视觉评委时，
  真实执行的视觉类评分项记为 N/A，并因证据不足进入人工审核。

## 工作流评测（规格 v2.1）

视频 Agent 现在负责的是工作流质量，不是视频质量，所以主要评测它在生成视频之前写出和调用的内容。Agent 自带运行器
（`python -m app.tools.eval_workflow`）、固定用例（`eval/`）和报告（`reports/V4/eval_<label>.json`，真实大模型、模拟媒体）。
本平台在此基础上：

- 固定用例：`工作流 → 导入 / 更新固定用例`，10 条需求和 8 组编辑对话成为数据集"V4 workflow fixtures"里的任务：已发布、不冻结、全部可见（回归集）。
- 报告：每份报告成为一个 Agent 版本（`WF·<标签>`）和一次已完成的基准运行。导入不调用任何模型。
- 规则（`backend/evaluation/workflow_rules.py`，`wf-rules-v1`）按 Agent 的 V4 §2 约定在本平台独立实现，不使用 Agent 自己的校验器。流程上第一个不通过的环节即失败分类。
- 文本评审器（`text:<模型>:p<哈希>`）会产生费用，只在你要求时运行：环节视图的"运行文本评审器"按钮，或带 `text_judge: true` 的基准运行。在此之前，规则全部通过的运行记为 `needs_review`（等待文本评审），不进入复核队列。
- 实时运行（Agent 选 `WF-LIVE`）原样发送任务文本，只有任务写明时才传 skill 和设置；Agent 报告的媒体模式不是 `mock` 时拒绝执行，因此不会产生图像或视频费用，大模型仍会收费。从 Agent 预置项目开始的编辑对话，在 Agent 支持契约 I5（`supports_project_seed`，仅限模拟媒体）时可以实时运行：WF-LIVE 先通过 HTTP 预置基础项目，再发送编辑轮次（54 题 Release v1 的 10 组编辑就是这样跑的，通过 9 组）；不支持 I5 的 Agent 仍需导入其自带运行器的报告。
- 抽查：逐镜头给出可接受或不可接受及原因。对 `v4_release` 使用与 Agent 的 `reports/V4/spot_review.md` 相同的 30 个镜头，"导出结论"可贴回该文件。
- 模拟 V1 / V2 / V3 会产出带指定错误的工作流内容，离线也能演示和测试。

## 评分规则（scoring-v1）

- 每个评分项得分为 0–1 或 N/A。硬性项由规则直接检查实际文件：时长误差在 max(0.5 秒, 5%) 以内（需求写“约”时为 15%）、
  画幅误差 2% 以内、首帧可解码、短边不低于要求的分辨率、存在字幕轨或 SRT、存在音轨。软性项由视觉评委（真实执行）
  或启发式评委（模拟执行，读取模拟清单，已标注）打分。视觉评委同时检查画面是否完好，与文件检查不一致时转人工。
- 加权得分 = Σ 权重 × 得分（不计 N/A 项）。成功 = 执行成功 ∧ 全部硬性项通过 ∧ 加权得分 ≥ 0.70。若超过 30% 的权重为 N/A，
  结论为“待审”。
- 打分只使用已批准的 Rubric 版本；保存的草稿在批准前不起作用。
- 评审器版本由模型名、Prompt 内容哈希和抽帧设置自动生成。只有评分标准、评审器版本、计分版本全部一致才复用已有分数；
  历史分数保留，不改写。
- 重复评分：同一成片用同一套评委打分 N 次（默认 5），报告判定一致率与分数标准差；判定不一致时进入复核队列（`unstable_verdict`）。
- 人工审核分流（review-policy-v2）：置信度低（< 0.7）、评委冲突（差值 ≥ 0.5）、即将进入隐藏测试集、无法归类的失败、
  证据不足、重复评分结论不一致，以及确定性的 10% 抽检。
- AI 与人工一致性按评审器版本分别统计，以人工复核为参考结论。AI 未能给出结论的执行单独计数。真实样本少于 30 条时只展示、
  不作结论；目标 80%。
- 数据划分（split-v2）：同一需求族与近似重复（字符 3-gram Jaccard ≥ 0.6）归为一组，按哈希分到开发 60% / 验证 20% / 隐藏 20%。
  已分配的划分不移动。冻结要求隐藏样本至少 10 个且占比至少 15%，不达标时阻止冻结并给出还差的数量。
- 隐藏样本在所有页面（含基准对比）显示占位文字，分数仍可见。唯一的查看途径是复核入口，需要填写姓名并写入访问记录。
  这是防止无意中针对测试集调优的措施，不是权限控制：平台没有用户账号。

每条标注都记录评分标准版本、评委组合与计分版本；每次基准运行都记录数据集版本、评分标准、评委与计分版本，并复用缓存的执行。

## 目录结构

```
README.md / README.zh-CN.md
start.bat / start.sh     一键启动
backend/
  main.py                FastAPI 应用，提供 web/ 与 /api
  api/routes.py          REST API（spec §5.10），OpenAPI 文档在 /docs
  core/                  配置、数据库（SQLAlchemy 2）、ID、版本号、媒体（ffmpeg）
  models.py              全部实体（spec §5.3–5.4）
  migrate.py             原地升级旧数据库
  services/              需求、分类、拆解、评分标准、执行、标注、数据集、基准、分析、评测台、LLM、visibility（隐藏样本）、recovery（重启后清理）
  adapters/              mock_agent（V1/V2/V3）、wanjing（通过 HTTP 调用真实 Agent）
  evaluation/            评委（规则 / 启发式 / 视觉）、计分（纯函数）
  seed.py                示例数据与预置基准
frontend/                Next.js 16 + React 19 + TypeScript + Tailwind 4 + ECharts（静态导出到 web/）
  src/lib/i18n.tsx       中英文切换；src/lib/zh.ts 为中文词条
web/                     预构建的界面
tests/                   单元 / 集成 / 端到端（Playwright）
docs/                    V5.0_Spec.md、V4_Spec.md、V3_Spec.md、历史规格（v1.1/v2.0/v2.1）、实现说明、架构、数据模型、流程、演示脚本、验收证据
data/                    SQLite 数据库与产物（运行时生成，不入库）
```

## 测试

```bash
pip install -r requirements-dev.txt && python -m playwright install chromium
LDPS_OFFLINE=1 LDPS_FAST=1 python -m pytest --ignore=tests/e2e   # 201 个离线测试：单元与 API 集成
python -m pytest tests/e2e   # 22 个 Playwright 浏览器测试：页面与主要流程（需先构建 web/）
```

测试使用临时数据目录，全程离线。未构建 `web/` 或未安装浏览器时会跳过端到端测试。

## 配置

见 [`.env.example`](.env.example)（重复次数、费用上限、隐藏集下限、一致率目标等）。使用 PostgreSQL：设置 `DATABASE_URL=postgresql+psycopg://…` 并 `pip install "psycopg[binary]"`，
或在构建界面后运行 `docker compose up --build`。

## 已知限制

- 模拟输出的启发式评委读取的是模拟器自己的清单，用于演示流程，并不是真正的视觉评委。真实视频的视觉类评分需要
  Qwen3-VL 评委（百炼密钥）或人工审核。
- 剪辑 / 导出 / 理解类任务在模拟器中都以渲染片段代替，只有真实 Agent 才会产生真实的剪辑结果。
- PostgreSQL 路径已接通（SQLAlchemy + docker-compose）。自动化测试在 SQLite 上运行；迁移语句和完整数据库结构也会离线编译为
  PostgreSQL 语句做检查（`tests/unit/test_v4_migration_portability.py`），但测试套件里还没有真实 PostgreSQL 的运行。
- 费用数字是估算（`LDPS_REAL_COST_PER_S_USD`，取自唯一一部导入的成片）。
- 基准对比的类别、难度、来源筛选只作用于逐任务对比表，不改变顶部汇总卡片。
- 界面翻译覆盖固定文字与后端模板；任务标题等由解析器生成的英文描述按原文显示。
