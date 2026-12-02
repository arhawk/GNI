# GNI Product V2 Acceptance Checklist
## 产品、视觉、数据、工程和交付验收

版本：1.0  
日期：2026-11-29

---

## 1. 产品结构

- [ ] 默认首页为 Daily Intelligence Brief。
- [ ] 一级入口只有 Daily Brief、Periodic Research、Evidence Explorer。
- [ ] System 位于 Administration。
- [ ] 不再把 Global Dashboard 作为独立产品入口。
- [ ] 旧分析能力没有因导航整合而被删除。
- [ ] 不新增未经确认的产品模块。

## 2. Daily Brief

- [ ] 首屏显示报告日期、范围和数据更新时间。
- [ ] 首屏先显示总体判断和关键发现。
- [ ] 关键发现数量控制在 3–5 条。
- [ ] 重要发现区分 Observation / Interpretation / Hypothesis。
- [ ] 重要发现能够打开证据。
- [ ] Article Count 统计口径正确。
- [ ] Stance Coverage 清楚显示。
- [ ] 事件时间与发布时间分开。
- [ ] Research Relevance 不被表达为确定的经济结果。
- [ ] Watchlist 有明确的后续观察条件。
- [ ] 不重复展示 Dashboard 和日报的相同数据。
- [ ] 日报页面不依赖 Dashboard 双请求。

## 3. Weekly Research

- [ ] 周报基于文章级数据重新计算。
- [ ] 周报比较窗口明确。
- [ ] 不简单汇总日报。
- [ ] 事件演进有证据。
- [ ] 国家和媒体 framing 比较有样本量说明。
- [ ] 主题和叙事变化有历史上下文。
- [ ] 研究判断区分事实和解释。
- [ ] 下周 Watchlist 可追溯。

## 4. Monthly Strategic Review

- [ ] 默认使用自然月。
- [ ] 自定义滚动窗口有明确标识。
- [ ] 月中报告标记 partial period。
- [ ] 月报基于文章级数据重新计算。
- [ ] 不简单平均周报。
- [ ] 能体现结构变化和持续性。
- [ ] 包含研究判断回顾与修正。

## 5. Evidence Explorer

- [ ] Articles 可搜索和筛选。
- [ ] Events 可搜索和筛选。
- [ ] Countries 支持比较。
- [ ] Topics 保留既有 taxonomy。
- [ ] Narratives 支持证据与反向证据查看。
- [ ] Sentiment 与 Stance 分开。
- [ ] Trends 显示口径、窗口和样本量。
- [ ] 所有视图使用统一时间窗口语义。
- [ ] 报告跳转 Explorer 时保留筛选上下文。
- [ ] 证据抽屉在各相关视图正常工作。

## 6. 数据与方法

- [ ] 全局 Article Count 去重。
- [ ] Topic/Board 内文章去重。
- [ ] Topic/Board 之间允许重叠。
- [ ] Stance 对象为 mainland China。
- [ ] 引用声音不继承为媒体自身立场。
- [ ] 纯客观报道按规则归 Neutral。
- [ ] Unclassified 不进入 P/N/N 比例分母。
- [ ] Stance Coverage Rate 正确。
- [ ] Country 按来源所属国家。
- [ ] 文章量按 published_at。
- [ ] 事件时间未知时 event_time 保持 NULL。
- [ ] publication proxy 明确标识。
- [ ] 不把媒体样本外推为国家或全民立场。
- [ ] 统计由确定性程序生成。
- [ ] LLM 不生成未经计算的统计数字。

## 7. 视觉与交互

- [ ] 统一浅色研究型视觉系统。
- [ ] 页面标题、章节标题和正文层级明确。
- [ ] 没有过多彩色 KPI 卡片。
- [ ] 图表服务于研究判断。
- [ ] 图表包含时间范围和必要口径。
- [ ] Loading、Empty、Error 状态完整。
- [ ] 主要页面支持窄屏。
- [ ] 键盘焦点状态可见。
- [ ] 颜色不是唯一状态表达方式。
- [ ] 没有无效按钮或装饰性操作。

## 8. 路由和兼容

- [ ] `/` 跳转到 `/daily`。
- [ ] `/reports` 保持兼容。
- [ ] 旧国家、主题、叙事、立场和趋势路由保持兼容。
- [ ] `/events/:id` 可用。
- [ ] `/articles/:id` 可用。
- [ ] 旧报告中的证据链接可用。
- [ ] Command Palette 使用新导航结构。

## 9. 工程与测试

- [ ] 前端 build 通过。
- [ ] 前端 lint 通过。
- [ ] 后端 pytest 通过，或明确记录原有失败。
- [ ] 报告 API 测试通过。
- [ ] Report Package 测试通过。
- [ ] Quality Gate 测试通过。
- [ ] 日期窗口测试通过。
- [ ] 路由测试通过。
- [ ] 真实数据库验收完成，或明确标记未完成。
- [ ] 未引入无必要数据库迁移。
- [ ] 未删除原有核心分析服务。

## 10. 最终交付

- [ ] 完整文件改动清单。
- [ ] 关键架构决策说明。
- [ ] 测试命令和真实结果。
- [ ] 真实浏览器截图。
- [ ] 未完成事项和风险清单。
- [ ] 新旧文档冲突处理记录。
- [ ] Git diff 可审查。
