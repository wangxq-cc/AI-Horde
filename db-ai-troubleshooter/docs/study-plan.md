# 学习计划 —— Month 1–2

> 12 个月计划的落地排期。只排到 Month 2，因为 Month 3 之后的内容取决于
> Month 2 的产出（见文末 Gate）。现在把 Month 6 排满是在猜。

## 起点判断：瓶颈不是代码

仓库现状（`1e9575a`）：

| 项 | 状态 |
| --- | --- |
| 设计文档 | architecture.md · security-design.md ✓ |
| 核心契约 | `src/core/types.py` ✓ |
| 模型客户端 + 脱敏 | `src/llm/` ✓，48 个测试通过 |
| `analyze.py` 解析器 | 空壳 —— **你的手写练习** |
| `data/sanitized/` | **0 个 case** |

代码骨架已经比案例多了。RAG 检索不出东西、评估没有基线、工具清单只能拍脑袋，
根因都是同一个：**`data/sanitized/` 是空的**。

所以 Month 1–2 的主线是采集，不是写代码。写代码是采集的副产品。

## 每周时间预算（8–10 小时）

| 时段 | 时长 | 内容 |
| --- | --- | --- |
| 工作日 18:00 ×5 | 1.25h | 当天工单 → `case_NNN.md`，一次一个 |
| 周三 14:00 | 3h | 深度块：当周主线任务 |
| 周五 17:00 | 1h | 复盘 + 更新 `CLAUDE.md` 的 Current phase |
| 机动 | 2–3h | 补当周欠的账 |

采集之所以放在每天而不是周末，是因为**工单的细节 48 小时内就衰减了**。
周末批量回忆写出来的 case，报错原文、时间线、你当时试过什么，全是模糊的 ——
而这三样恰恰是 case 的价值所在。

## 逐周任务

每周只有一个"完成判据"。判据没达到就顺延，不要开新的一周。

### W1 — 环境跑通 + 前 5 个 case
- `uv venv .venv && uv pip install -p .venv -e ".[dev]"`，`pytest -q` 48 passed
- `PYTHONPATH=src .venv/bin/python analyze.py <日志> --db yashandb --version 23.x` 能跑出 JSON
- 采集 5 个 case。**不要等新工单** —— 先从记忆里重建最近处理过的 5 个，
  按 `docs/case-template.md` 写，Labels 段必须填满
- **判据**：`data/sanitized/` 有 5 个文件，每个都有 Labels

### W2 — `analyze.py` 解析器（手写）
- 把 5 个 case 的日志摊开，找共同结构：时间戳格式、组件名位置、错误码形态
- 手写正则 + `LogRecord`，输出必须通过 `core.types.Diagnosis` 校验
- 这是**你自己写**的练习，不要让 AI 代写。写完可以让 AI review
- **判据**：对 3 个真实日志能输出正确的 component + severity

### W3 — 解析器补全 + 累计 10 case
- 解析器加测试，放 `tests/test_analyze.py`
- 再采 5 个 case
- **判据**：10 个 case，解析器有测试

### W4 — 反推工具规格
- 翻这 10 个 case，逐个回答："当时我缺什么信息才卡住的？"
- 统计频次，产出 `docs/tool-spec.md`：工具清单按**出现次数**排序
- **判据**：清单里每个工具后面有数字（出现在几个 case 里），不是凭感觉排的

### W5–W6 — 采到 20 case + 评估集
- 再采 10 个，覆盖不同 DB（YashanDB / Oracle / PG / MySQL 至少各 2 个）
- 从 Labels 生成 `evals/dataset/`
- **判据**：20 个 case，DB 分布不偏科

### W7 — `docs/rag-design.md`
- 有 20 个真实 case 垫着，chunk 大小、字段权重、混合检索的配比才有依据
- **判据**：文档里每个决策都能指向具体 case 说明为什么

### W8 — Phase 2 第一版 + 量 Recall@5
- BM25 先行，向量后加。先有数字，再谈优化
- **判据**：`evals/retrieval/` 跑出 Recall@5 的具体数值

## Gate（Month 2 末）

```
20 个 sanitized case  +  Recall@5 有实测数字
        ↓ 达到                    ↓ 未达到
    进 Phase 3（工具 + agent）   继续采集，不要开新层
```

Month 1–2 期间**不做**的事，写下来是为了抵抗诱惑：

- 不碰 vLLM / GPU / CUDA —— 按原计划这是 Month 7–10，而且要等 Phase 6 安全套件全绿
- 不写 agent loop —— 没有工具的 agent 是空转
- 不写 `docs/agent-design.md` —— Phase 3 的事，现在写全是猜的
- 不加新的模型 provider —— 一个够用

## 提醒

已配置的 Routine（UTC+8）：

| 名称 | 时间 | 作用 |
| --- | --- | --- |
| Case 采集 | 工作日 18:00 | 今天有没有值得沉淀的工单 |
| 深度块 | 周三 14:00 | 当周主线任务开工 |
| 周复盘 | 周五 17:00 | 对判据、更新 Current phase |
| 阶段 Gate | 每月 1 日 10:00 | 对 Gate 指标，决定进不进下一层 |
