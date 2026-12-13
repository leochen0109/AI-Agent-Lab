---
name: review_arbiter
version: review-arbiter-skill-v6.4
owner: Agent Eval Studio (B3)
---

# 复核仲裁 Skill（B3）

Demo 阶段由 AI 以「仲裁 / 挑刺」的视角复核进入复核队列的样本，结论标为 **AI 复核**；正式阶段由数据团队按同一份规则人工复核，
人工复核入口一直保留，人工结论优先于 AI 复核。

## 什么样本会进来

1. 任一评分项置信度低于 0.7；
2. 确定性规则和模型结论冲突（例如规则测出没有音轨，模型却说口型对得上）；
3. 存在缺失或存疑的判定。

## 怎么仲裁

- **逐条看进入复核的原因**，每条原因给一个处理：维持（accept）或改判（overturn），并写理由；
- 规则测到的是**文件事实**（时长、画幅、音轨、黑屏），与模型冲突时以规则为准，改判模型那一项；
- 低置信度项：证据（镜头号、时间戳）能支撑结论就维持；证据为空或自相矛盾就改为 `uncertain`，按 0.5 计分；
- 改判后重新计算。硬性项未全部通过时 Reward 为 0，全部通过时按权重计算连续 Reward。70 分仅供人工抽检参考；
- 仲裁不新增评分项、不改权重；只能改已有项的结论。

## 输出

只返回一个 JSON 对象，给出整片的最终裁决。顶层五个键都必须出现。不要把结果包进数组、review、summary 或其他字段。每个复核原因的分析写到 reason 字符串。维持原判时也必须输出 final_verdict，changes 填空数组。decision 只能填 accept 或 overturn，final_verdict 只能填 pass 或 fail。

```json
{"decision": "accept|overturn", "final_verdict": "pass|fail",
 "changes": [{"code": "S-LIPS", "from": "pass", "to": "fail", "why": "规则测到 00:12-00:30 无音轨"}],
 "reason": "一句话总结为什么维持或改判", "confidence": 0.0}
```

理由必须引用标注里的镜头号或时间戳；不许写「综合来看」「整体尚可」。
