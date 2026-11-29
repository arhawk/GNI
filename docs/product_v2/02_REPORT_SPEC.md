# GNI Report Product Specification
## Daily Intelligence Brief / Weekly Research / Monthly Strategic Review

版本：1.0  
日期：2026-11-29  
适用仓库：`arhawk/GNI`

---

## 1. 报告产品目标

报告是 GNI 的核心交付物，不是把数据库指标按页面顺序排列。

报告必须回答研究人员的问题：
1. Observation：发生了什么变化？
2. Context：与历史基准相比如何？是否异常？
3. Interpretation：变化可能由什么推动？国家/媒体 framing 有何差异？
4. Research Relevance：与宏观、行业、地缘政治等研究的潜在关联是什么？
5. Watchlist：未来哪些证据能支持或证伪当前判断？

报告必须把事实、统计观察、解释、假设和预测区分开。

## 2. 重要发现统一结构

重要发现采用：

- Observation
- Context
- Interpretation
- Research Relevance
- Evidence
- Counter-evidence
- Watchlist

要求：
- Observation 描述可由数据或原文支持的观察。
- Context 提供历史基准、对比窗口和样本范围。
- Interpretation 是对观察的解释，不应冒充事实。
- Research Relevance 说明潜在研究关联，不等于已发生的经济后果。
- Evidence 提供支持该判断的文章、事件或统计。
- Counter-evidence 呈现反向或限制性证据。
- Watchlist 说明后续应观察什么，以及什么情况会改变判断。

不要求每条发现都机械填满七个字段，但关键性质必须明确。

## 3. Daily Intelligence Brief

### 3.1 用户目标

3–5 分钟阅读，发现信号。

日报聚焦：
- 3–5 个有意义的变化。
- 重点事件。
- 异常变化。
- 潜在研究关联。
- 下一步观察项。

### 3.2 建议章节

1. Executive Judgment
2. Key Findings
3. Reporting Overview
4. Major Developments
5. Emerging Signals & Research Relevance
6. Watchlist
7. Methodology & Limitations（可折叠附录）

### 3.3 内容要求

Executive Judgment：
- 一句话总体判断。
- 明确判断属于 Observation、Interpretation 或 Hypothesis。
- 简要说明主要证据范围。

Key Findings（硬规则，以 2026-11-29 简报风格为基准）：
- 3–5 条彼此独立的实质事件或政策/行业信号，严格执行“一件事一条发现”，禁止多条发现重复同一事件。
- 面向金融与政策研究人员，用自然、克制的中文研报语言讲清“具体发生了什么 + 涉华/市场关注点是什么”。
- 严禁在正文中出现 `metric:...`、`event <uuid>`、`article_count=`、`stance_coverage=` 等系统内部字段或 UUID；数据依据只放 `evidence_refs`。
- 严禁把“无显著变化”“样本不足不宜判定”“负面占比微升但不构成立场转向”等纯阴性/免责声明写入 Key Findings（统一归入 `uncertainties` / `limitations`）。
- 结论前置，每条可以下钻原文证据。

Reporting Overview：
- Article Count。
- 与前一日和/或 7 日基准比较。
- 报道来源数量。
- Stance Coverage。
- 必要的国家或主题概览。

Major Developments：
- 最多展示少量重要事件。
- 事件时间与发布时间分开。
- 展示关联文章、国家和来源。
- 事件时间不明确时，不得用发布时间冒充实际事件时间。

Emerging Signals：
- Observed Facts 与 Analytical Inferences 分开。
- 不得把模型推断写成已证实的传播机制。

Research Relevance：
- 说明潜在研究关联和可能的 Transmission Channel。
- 不得直接推断实际损失、企业利润或股价方向。

Watchlist：
- 列出后续观察事项。
- 尽可能说明支持或证伪当前判断的证据条件。

## 4. Weekly Research

### 4.1 用户目标

8–15 分钟阅读，解释变化。

### 4.2 研究重点

- 本周与前周比较。
- 重要事件演进。
- 国家媒体 framing 差异。
- 主题和叙事持续性。
- 议题增强、减弱或迁移。
- 研究判断的增强、削弱和修正。

### 4.3 建议章节

1. Executive Summary
2. Weekly Changes
3. Major Event Evolution
4. Country & Media Framing
5. Topic and Narrative Dynamics
6. Sentiment & Stance
7. Research Implications
8. Next Week Watchlist
9. Methodology & Limitations

### 4.4 统计要求

- 周报基于 article-level 数据重新计算。
- 不通过简单平均日报得出周报。
- 比较窗口必须一致。
- 当前周期未完整时必须标记 partial period。
- 对低样本国家或主题给出提示。

## 5. Monthly Strategic Review

### 5.1 用户目标

15–25 分钟阅读，理解结构变化。

### 5.2 研究重点

- 国家、主题、叙事长期结构。
- 重点事件回顾。
- 持续议题与新兴议题。
- 研究判断的验证与修正。
- 重要变化的长期意义。

### 5.3 建议章节

1. Executive Strategic Assessment
2. Monthly Overview
3. Structural Topic Dynamics
4. Country & Media Landscape
5. Major Events Review
6. Narrative Evolution
7. Sentiment & Stance Dynamics
8. Strategic Research Implications
9. Next Month Watchlist
10. Methodology & Limitations

### 5.4 统计要求

- 月报基于 article-level 数据重新计算。
- 不简单平均周报或日报。
- 默认使用自然月。
- 用户明确选择时才允许滚动窗口。
- 月中报告应明确标记 partial month，并使用公平比较窗口。

## 6. 统计与分析规则

### 6.1 文章数量

Article Count 是核心数量指标。不得用加权文章量替代核心文章量。

### 6.2 Topic / Board 重叠

一篇文章可以属于多个 topic/board：
- 单个 topic/board 内去重。
- 全局文章数去重。
- 不同 topic/board 之间允许重叠。
- 必须在相关图表或说明中提示主题统计可能重叠。

### 6.3 Stance

对象固定为 mainland China：
- Positive
- Neutral
- Negative
- Unclassified

Stance 与 Sentiment 分开。

只计算媒体自身立场；引用对象的声音单独保存。纯客观报道且没有可辨识方向性评价时归 Neutral。

Unclassified 保留在总文章数中，但不进入 P/N/N 比例分母。必须显示覆盖率和未分类原因。

### 6.4 Country

按来源所属国家统计，而不是事件发生地或文章提及国家。

### 6.5 时间

- 文章量按 `published_at`。
- 事件时间按 `event_time`。
- 未知时保持 NULL。
- publication proxy 必须明确标注。
- `first_seen_at` 不作为核心情绪统计时间。

### 6.6 样本量

任何国家、主题、立场或事件比较都应提供必要的样本量和覆盖说明。

不得把媒体样本推断为国家政府立场或全民舆论。

## 7. 数据与 LLM 分工

确定性程序负责：
- 文章计数。
- 比例和变化率。
- 国家/主题/事件分布。
- 时间序列。
- 样本量和覆盖率。
- 质量门禁中的确定性检查。

LLM 负责：
- 解释变化。
- 归纳事件进展。
- 比较媒体 framing。
- 综合主题与叙事变化。
- 提出有条件的研究假设。
- 形成观察清单。

LLM 不负责生成未经数据支持的统计数字。

LLM confidence 不得展示为模型真实准确率。

## 8. 质量门禁与证据治理

报告发布前应检查：
- 统计数据是否完整。
- 分析任务是否完成。
- 关键结论是否有证据。
- 证据是否与结论相关。
- 是否存在事实与推断混写。
- 是否存在样本过小却做强结论。
- 是否把引用对象立场误当成媒体立场。
- 时间字段是否正确。
- 是否存在重复发现。
- 是否存在过度推断。

质量门禁未通过时，UI 应显示限制或不完整状态，不得伪装成完整报告。

## 9. 报告呈现规则

- 结论前置。
- 章节标题表达研究问题或判断，而不只是数据库字段名称。
- 图表服务于结论。
- 每张图表显示时间范围、样本量和必要口径。
- 重要发现可以打开证据。
- 证据不足时明确标记。
- 正文避免重复展示相同结论。
- 方法论和限制可以折叠，但不能完全隐藏关键限制。

## 10. 报告与 Evidence Explorer

报告发现应链接至 Explorer，并携带：
- 时间范围。
- 相关国家。
- 主题或叙事。
- 事件 ID 或文章 ID（如有）。
- 其他必要筛选条件。

Explorer 的结果应能返回报告上下文。

## 11. 导出

Markdown 导出与 UI 使用同一章节结构和核心内容。

不得出现：
- UI 有结论而导出缺失。
- 导出章节顺序与 UI 不一致。
- 指标在 UI 和导出中口径不同。
- 导出使用另一套未经验证的 LLM 内容。

## 12. 验收

- 日报可在 3–5 分钟内完成重点阅读。
- 周报可解释一周变化，而不是汇总七份日报。
- 月报能表达结构变化，而不是平均四份周报。
- 重要判断区分 Observation / Interpretation / Hypothesis。
- 关键发现能追溯到证据。
- 统计由确定性程序生成。
- 样本量和覆盖率清楚。
- 时间字段没有混用。
- UI 与 Markdown 导出一致。
