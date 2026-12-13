# PDSA 首批规划数据与交付

## 数据边界

种子为 v5 开发集《第七晚》，来源执行 exe_261212b98811f0，原成片在 rubric-video-v2 下为 100 分。该分数只用于挑选候选，没有人工签审。保留原始需求，另写五个同类需求。六个任务各含三条离线合成的脚本规划轨迹，每条四步。三种模板分别演示完整揭晓、提前泄底、缺少关键动作。候选顺序轮换，规则固定，因此分数重复。适合做数据管线、奖励门禁、排序和训练读取演示，不能据此估算真实策略胜率或模型提升。

## 文件与读取

推荐按 UTF-8 JSONL 交接。主文件 rl-rollouts-v1-demo.jsonl 每行是一组可比较的轨迹，使用 task_id 和 rollout_group_id 定位。Demo 中两者一一对应。重复执行真实任务时每个运行组独占一行，不跨环境、评分版本或批次排名。历史单条执行不拼成组。

- kind 区分 synthetic_plan 和 real。environment 标明执行来源与版本。source 记录种子及派生关系。
- prompt 和 category 是任务条件。rubric_version 和 rubric 是组内规则。Demo 采用 plan-v1，只检查规划文本。原成片的评分标准编号保留在 source.reference_rubric。
- steps 按时间顺序列出动作与对白。results 提供判定及证据，按 code 对齐评分项。
- raw_score 范围 0–100。任一硬性项未通过则 reward 为 0，否则为原始分除以 100。奖励作用于整条轨迹。没有逐步奖励。
- rank 从 1 开始。轨迹不足、存在待复核项、没有合格轨迹、前两条并列或奖励差低于 0.05 时，不自动选优。best 是当前选优结果，reviewed 和 human_review 单独记录复核状态。人工确认只允许硬性通过、结果齐备的候选。
- preference-demo.jsonl 是便于算法侧试读的派生文件。每题将规则第一名分别与另外两条配对，chosen 和 rejected 均为有序规划步骤。规则偏好不等同于人类偏好。划分数据集时按种子家族分组，避免相似变体泄漏到验证集。

## Studio 操作

在“数据集与交付 → 轨迹排名与奖励”选择来源、任务，逐项查看依据。导出全部保留失败项。填写复核人和理由，确认最佳，再点击建版。新版本只收人工选中且硬性通过的轨迹，下载时重新过滤隐藏任务。演示签审不会改变正式 v5。没有执行真实训练。

在“环境与任务执行”可查看真实环境和离线规划的任务、轨迹及费用。Studio 提交真实任务前会核对 Agent 的全局分辨率，档位不符或发生切换时停止提交，不修改 Agent 全局设置。费用确认线覆盖整组。暂停及取消只阻止后续轨迹，已提交的生成仍会计费。失败即停，默认不发起付费重试。真实标注和出片须另行授权。

评分标准和标注结果各有人工抽检入口。PDSA_SAMPLE_PERCENT 默认 20，按记录 ID 稳定抽样。评分标准修改会新建版本。标注校准保留原始模型结论。PDSA_MAX_ROLLOUTS 默认 8，PDSA_CONCURRENCY 默认 1。PDSA_COMPARE_REFS 默认关闭，明确批准额外费用后再开启；只在一致性失败且有实际发送参考图时追加模型核对。历史拉面案例使用本地人工可见证据复核，未重新调用模型。

## 迁移与恢复

启动时仅新增 environments 表，已有执行保留原字段。缺失版本的旧记录按 legacy-unrecorded 显示，避免猜测。运行组信息保存在 Execution.output.v6。复核、抽检与训练版按独立类型保存于 posttrain_records。旧版本可忽略这些记录。回退时停止服务并切回原代码，保留新增表和记录可避免丢失新数据。若需精确恢复到改造前，先备份当前数据库，再在停服状态恢复 data/pre_pdsa_environment.db，之后新增记录不会包含在原备份中。

scripts/pdsa_snapshot.py 从本机数据库只读备份，处理用户路径、检查密钥和完整性。snapshots/ldps_v64_realdata.db.gz 是内部恢复快照，包含隐藏测试的内部记录，不可作为算法交付文件。

## 答辩演示入口

Studio 总览使用万镜 Agent 本地复刻环境的历史记录。点击「从种子开始」展开《第七晚》的真实执行步骤，演示中无需启动视频 Agent。右侧下拉框切换合成任务。五步演示中的验收和评分在浏览器内进行，刷新即可重置。文本检查仅适用于这批固定句式，不能代表通用语义模型。演示页导出始终使用未注入缺陷的原始批次。

在 Studio 根目录执行 `.venv\Scripts\python.exe scripts/pdsa_workshop.py PDSA-Studio.html` 可导出自包含演示页。该文件复用在线组件和当前可见任务，包含必要的统计和步骤名，不包含成片、原始调用日志、隐藏测试内容或服务密钥。断网文件不提供正式库编辑或签审操作。若样本可见范围改变，请重新生成并替换先前的导出。

## Harbor 连续奖励与标注交付

`GET /api/line/harbor/export.zip` 默认导出最新正式版本。传入 `version_id` 可选择已有版本。隐藏样本及其同族任务不导出。导出从原始标注与已有复核记录重算，不重新调用模型，不回写旧版分数。

`studio-harbor-delivery/2` 使用 `v6-continuous-reward-v1`。每个硬性项都必须有明确的 pass，否则奖励为 0。硬性项通过时使用 `sum(weight * score) / sum(weight)`，分母包含全部标准项。pass、fail、uncertain 的默认分分别为 1、0、0.5。软性项存疑时保留部分分并提示复核。70 分只供人工抽检参考。界面显示奖励乘以 100 后的一位小数，训练读取未按界面精度舍入的 reward。

- `manifest.json` 中的 tasks 列出 task_id、execution_id、folder、rubric_id、annotation_id 和 reward。同一任务的多次执行按 folder 区分。
- `trajectories/<execution_id>.jsonl` 末行的 type 为 result。reward 从旧版对象改为数值，score、hard_pass、verdict 和 annotation 为同级字段。
- `<folder>/tests/annotation.json` 与轨迹末行的 annotation 一致。results 按 code 与 rubric.json 的 criteria 对齐，包含判定、分值、权重、reason、evidence、置信度和失败归因。original_results 保留初判，review.changes 记录改判。没有复核时 review 为 null。
- `tests/test.sh` 运行 Python 3.11 验证器。验证器探测成片并核对 SHA-256，按可信标注和 Rubric 重算，写入 `/logs/verifier/reward.txt`。新输出需由评测方在 Studio 中标注并重新导出。缺少成片、文件不匹配或硬性检查失败时记 0，不能复用参考片得分。离线 Mock 校验只检查格式、已记录的文件事实和逐项分值，不能代替对新片的标注。
