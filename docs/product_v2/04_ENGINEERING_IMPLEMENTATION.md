# GNI Engineering Refactor & Acceptance Plan
## Cursor 代码改造映射、实施顺序、接口约束与验收标准

版本：1.0  
仓库：`arhawk/GNI`  
基线：`main`，2026-11-29 云仓库审查版本

---

# 1. 当前工程实际情况

本次审查确认，当前工程已经具备完整的基础能力。

## 1.1 前端现状

### 全局 Shell

`web/src/App.tsx`

当前：
- 左侧 240px 导航。
- Global Dashboard 首页。
- Reports 报告中心。
- 多个独立分析页面。
- 全局搜索和命令面板。

问题：
- 主导航与目标产品边界不一致。
- 多个独立分析页面使产品显得像后台管理系统。
- 首页 Dashboard 与报告内容存在重叠。

### 视觉系统

`web/src/App.css`  
`web/src/index.css`  
`web/src/components/intel.css`  
`web/src/components/narrative/narrative.css`  
`web/src/components/tables/tables.css`

当前采用深色后台风格。

目标：
- 建立统一浅色研究工作台视觉系统。
- 保留现有组件能力。
- 统一颜色、间距、字体、卡片、表格和响应式布局。

### 报告页面

`web/src/pages/Reports.tsx`

当前文件约 2000 行，包含：
- ReportsPage。
- 日历。
- DailyBrief。
- WeeklyPeriodBrief。
- MonthlyPeriodBrief。
- 多种数据适配和重复展示逻辑。

问题：
- 日报额外调用 `fetchDashboard()`。
- ExecutiveOverview 依赖 DashboardPayload。
- 日报事件使用 `mergeDailyEvents()` 合并两套数据。
- Dashboard Signals 与日报 Signals 再次合并。
- 报告各周期独立维护较多渲染逻辑。
- ReportPackage 和前端章节并没有完全统一。

目标：
拆分成可维护的独立页面和组件，不再把所有报告实现放在一个 2000 行文件里。

建议文件结构：

```text
web/src/
├── App.tsx
├── layouts/
│   └── AppShell.tsx
│
├── pages/
│   ├── DailyBriefPage.tsx
│   ├── PeriodicResearchPage.tsx
│   ├── Reports.tsx
│   ├── Explorer.tsx
│   ├── ArticleDetail.tsx
│   └── EventDetail.tsx
│
├── components/
│   ├── reports/
│   │   ├── ReportHeader.tsx
│   │   ├── ExecutiveJudgmentPanel.tsx
│   │   ├── KeyMetricsStrip.tsx
│   │   ├── ResearchFindingCard.tsx
│   │   ├── EventSummaryCard.tsx
│   │   ├── ResearchRelevancePanel.tsx
│   │   ├── ReportMethodologyAccordion.tsx
│   │   ├── DailyReportContent.tsx
│   │   ├── WeeklyReportContent.tsx
│   │   └── MonthlyReportContent.tsx
│   │
│   ├── explorer/
│   │   ├── ExplorerNavigation.tsx
│   │   └── ExplorerFilterBar.tsx
│   │
│   └── design/
│       └── ...
```

以上为建议组织结构，不要求为了满足目录形式而拆分所有组件。

现有 `Reports.tsx` 可以保留为路由兼容或重新导出入口。

## 1.2 当前独立页面

| 当前文件 | 目标处理 |
|---|---|
| `Overview.tsx` | 不再作为独立 Dashboard；根路由重定向到 Daily |
| `Reports.tsx` | 拆分日报与周期报告 |
| `Explorer.tsx` | 改为 Evidence Explorer 容器 |
| `Events.tsx` | 整合到 Explorer Events |
| `EventDetail.tsx` | 保留独立详情路由 |
| `Countries.tsx` | 整合到 Explorer Countries |
| `Topics.tsx` | 整合到 Explorer Topics |
| `Narratives.tsx` | 整合到 Explorer Narratives |
| `SentimentStance.tsx` | 整合到 Explorer Stance |
| `Trends.tsx` | 整合到 Explorer Trends |
| `ArticleDetail.tsx` | 保留独立详情路由 |
| `Outlook.tsx` | 展望内容整合进报告 |
| `Alerts.tsx` | 保留，作为辅助信号管理入口 |
| `System.tsx` | 保留为管理入口 |

不得因为页面被整合，就删除对应 API 或后端服务。

## 1.3 当前后端报告架构

已确认：

- `src/gni/reports/daily.py`
- `src/gni/reports/weekly.py`
- `src/gni/reports/monthly.py`
- `src/gni/reports/orchestrator.py`
- `src/gni/reports/package_composer.py`
- `src/gni/reports/quality_gate.py`
- `src/gni/reports/narrative/assessment.py`
- `src/gni/reports/narrative/evidence.py`
- `src/gni/reports/narrative/assessment_validator.py`

三种报告均已调用 `ReportOrchestrator`，并组装：
- assessments
- assessments_meta
- visualizations
- quality_gate
- report_package

因此，本轮不应重建报告生成引擎。

---

# 2. 必须解决的具体技术问题

## 2.1 日报不再双请求

当前 `ReportsPage` 日报流程：

```text
fetchDailyReport()
fetchDashboard()
       ↓
DashboardPayload + DailyReport
       ↓
merge / fallback / dedup
       ↓
DailyBrief
```

目标：

```text
fetchDailyReport()
       ↓
DailyReport Payload
       ├── sections
       ├── assessments
       ├── assessments_meta
       ├── visualizations
       ├── quality_gate
       └── report_package
                ↓
          Daily Brief UI
```

具体修改：

- 移除日报页面对 `fetchDashboard()` 的依赖。
- 移除 Dashboard 与日报数据的重复合并逻辑。
- 不再用 Dashboard 结果作为日报的隐式 fallback。
- ExecutiveOverview 改为消费日报自己的 `overview_stats`、`v1_stats` 和 `assessments`。
- 事件直接使用日报返回的 `sections.major_events`。
- 异动事实使用日报的 `sections.anomalies` 和 `sections.signals`。
- 分析推断使用 Canonical Assessments。
- 14 日趋势优先使用日报 `daily_volume_trend` 或 `visualizations.trend_line`。

注意：移除前必须确认日报自身 payload 已提供所有必需展示数据。缺少字段时先补齐报告 payload，不允许通过继续请求 Dashboard 掩盖问题。

`/api/dashboard` 和后端 Dashboard 模块可以暂时保留，不需要因为前端不再显示 Dashboard 就删除。

## 2.2 统一报告展示契约

当前三个报告都返回多个数据区域。

前端应当只请求一个报告 payload，然后使用一个统一的 View Model Adapter，将其映射为展示组件所需的数据。

建议：

```text
Report API Payload
       ↓
Report View Model Adapter
       ↓
Unified Report Components
       ↓
Daily / Weekly / Monthly Layout
```

Adapter 只负责字段映射和格式转换，不得：
- 重新计算文章量。
- 重新计算比例。
- 改写 LLM 结论。
- 修改事件时间。
- 将 Unclassified 计入立场比例。

保留现有数据结构：
- `sections`：确定性统计和业务事实。
- `assessments`：Canonical 分析结果。
- `assessments_meta`：任务状态和版本。
- `visualizations`：确定性图表数据。
- `quality_gate`：报告质量状态。
- `report_package`：精选判断、观察清单、证据和导出。

当前 `ReportSectionContract.metrics` 主要只放入全局指标与 KPIs，不能假设它已经包含所有章节的详细统计。

如确有需要，按章节补充结构化 metrics / visualization 数据；不要复制出第二套独立的统计来源。

## 2.3 统一报告章节定义

当前发现：

- `package_composer.py` 的 Daily 章节定义为 6 章 + Appendix。
- Weekly 定义实际包含 chapter_1 至 chapter_9，另有 Appendix。
- Monthly 定义 chapter_1 至 chapter_8，另有 Appendix。
- `Reports.tsx` 中 Weekly 当前有 9 个章节标题。
- Monthly 当前有 9 个章节标题。
- Daily 当前是 ExecutiveOverview + 4 个正文章节 + 折叠方法论。

这几套定义必须统一。

执行要求：

1. 以 `GNI Report Product & UI Specification` 为目标章节定义。
2. 重新检查 `package_composer.py` 中的章节映射。
3. 检查每个 Assessment Task 是否被放入正确章节。
4. 检查每个章节的 metrics、visualizations、findings 和 evidence。
5. 避免同一 Task 的 key_findings 在多个章节重复出现。
6. 保证 Markdown 导出与 UI 使用相同的章节组织。
7. 保留原始数据和报告历史，不通过删除历史报告来解决结构不一致。

## 2.4 月报自然月模式

当前前端通过：

`fetchMonthlyReport({ end: selectedDate })`

这会走月报构建器的滚动 30 天模式。

目标：
- Monthly Strategic Review 默认选择 `YYYY-MM`。
- 调用 `fetchMonthlyReport({ month: selectedMonth })`。
- 只有用户明确选择自定义滚动窗口时，才使用 `end`。
- UI 显示自然月周期。
- 月中显示 partial period 和公平比较说明。
- 月度文章统计仍由后端文章级重新计算。

## 2.5 日期默认值

当前：

`DEFAULT_REPORT_DATE = '2026-11-26'`

不能长期使用硬编码历史日期作为默认日期。

改为：
- 首选报告时区当前日期。
- 如果当天没有数据，显示最近有数据的报告日期。
- 如果没有可用数据，显示空状态。
- 用户主动选择的历史日期必须保持不变。

已有 `todayShanghaiDate()` 可以复用，但需要处理无数据日期。

---

# 3. 后端文件改造范围

## 3.1 只做必要改动

| 文件 | 目标 |
|---|---|
| `src/gni/reports/daily.py` | 确保日报 payload 足以独立驱动日报 UI |
| `src/gni/reports/weekly.py` | 统一章节、指标和导出所需数据 |
| `src/gni/reports/monthly.py` | 统一章节与自然月数据 |
| `src/gni/reports/orchestrator.py` | 保留 Canonical 任务执行，不重建 |
| `src/gni/reports/package_composer.py` | 统一章节定义、findings、metrics、visualizations |
| `src/gni/reports/quality_gate.py` | 保留质量门禁，必要时补充检查 |
| `src/gni/core/contracts.py` | 仅在展示契约确实缺字段时做兼容增量修改 |
| `src/gni/api/routers/reports.py` | 保证日期参数、报告接口和导出行为一致 |

## 3.2 不应修改的核心能力

除非发现具体缺陷，否则不修改：

- `src/gni/ingestion/*`
- `src/gni/processing/*`
- `src/gni/analysis/*`
- `src/gni/events/*`
- `src/gni/metrics/*`
- `src/gni/infrastructure/models.py`
- 现有数据库迁移历史。

不因为 UI 需要改变而重建数据表。

如果需要新增字段，先说明：
- 为什么当前字段不足。
- 为什么不能通过 View Model Adapter 解决。
- 是否需要数据库迁移。
- 如何向后兼容。
- 如何回滚。

没有明确必要性，不执行数据库迁移。

---

# 4. 前端具体改造顺序

## Step 1：设计系统与全局 Shell

修改：
- `App.tsx`
- `App.css`
- `index.css`
- `intel.css`
- `narrative.css`
- `tables.css`

完成：
- 浅色专业视觉。
- 三个一级导航。
- 统一顶部栏。
- 全局搜索。
- 响应式布局。
- 统一组件样式。

先完成 Shell，再接入页面。

## Step 2：日报

修改：
- `Reports.tsx`
- `ExecutiveOverview.tsx`
- `DailySectionHelpers.tsx`
- `ReportViewChrome.tsx`
- `ReportVisualizations.tsx`
- `narrative/*`
- `tables/*`

新增或拆分：
- `DailyBriefPage.tsx`
- `DailyReportContent.tsx`
- `ExecutiveJudgmentPanel.tsx`
- `KeyMetricsStrip.tsx`
- `ResearchFindingCard.tsx`
- `EventSummaryCard.tsx`

先保证日报单 API 完整展示，再处理周报月报。

## Step 3：周报和月报

拆分：
- `WeeklyReportContent.tsx`
- `MonthlyReportContent.tsx`
- 公共 `ReportHeader`
- 公共 `ResearchFindingCard`
- 公共 `ReportMethodologyAccordion`

确保各周期只保留自己的特色内容。

## Step 4：Evidence Explorer

将现有页面作为 Explorer 子视图。

不要重新实现已经存在的 API。

## Step 5：路由与兼容

更新：
- `App.tsx`
- `CommandPalette.tsx`
- 所有旧页面内的链接。
- 报告与 Explorer 之间的下钻路径。

旧路由必须能正常跳转。

## Step 6：视觉和交互细节

完成：
- 表格。
- 图表。
- 证据抽屉。
- Empty / Loading / Error。
- 响应式。
- 报告导出。
- 搜索。
- 日期选择。

---

# 5. API 与数据约束

优先使用现有 API：

```text
GET /api/reports/daily
GET /api/reports/weekly
GET /api/reports/monthly

POST /api/reports/daily/analyze
POST /api/reports/weekly/analyze
POST /api/reports/monthly/analyze

GET /api/reports/daily/package
GET /api/reports/weekly/package
GET /api/reports/monthly/package
```

Explorer 继续使用现有：
- Articles API。
- Evidence API。
- Events API。
- Countries API。
- Topics API。
- Narratives API。
- Sentiment/Stance API。
- Trends API。
- Alerts API。
- System API。

不得在前端复制后端统计逻辑。

不得使用静态 mock 数据冒充真实结果。

不得在 GET 报告时触发 LLM。

---

# 6. 测试要求

## 6.1 后端

执行：
- 全部现有 pytest。
- 报告统计测试。
- ReportOrchestrator 测试。
- Assessment Validator 测试。
- Report Package Composer 测试。
- Quality Gate 测试。
- 日报/周报/月报 API 测试。
- 月中自然月比较测试。
- 时间窗口测试。

不得因为历史测试失败而直接删除测试。

如果存在原有失败：
- 先记录基线。
- 区分本次改动造成的失败与原有失败。
- 本次改动新增失败必须修复。

## 6.2 前端

执行：
- `cd web && npm run build`
- `cd web && npm run lint`

如果仓库已有 Playwright 测试，继续运行。

至少验证：
- `/daily`
- `/research`
- `/explorer`
- `/explorer/articles`
- `/explorer/events`
- `/explorer/countries`
- `/explorer/topics`
- `/explorer/narratives`
- `/explorer/stance`
- `/explorer/trends`
- `/events/:id`
- `/articles/:id`

## 6.3 数据验收

至少使用真实数据库验证：
- 日报。
- 周报。
- 月报。
- 文章搜索。
- 事件详情。
- 证据抽屉。
- 国家比较。
- 主题分析。
- 立场覆盖率。

如果 Cursor 当前运行环境没有连接真实数据库，必须明确标记为“未完成真实数据验收”，不得用 mock 数据声称通过。

---

# 7. UI 验收标准

至少提供真实浏览器截图：

1. Daily Brief 首屏。
2. Daily Brief 完整报告。
3. Weekly Report。
4. Monthly Report。
5. Evidence Explorer Articles。
6. Evidence Explorer Events。
7. Event Detail。
8. Article Detail + Evidence Drawer。

检查：
- 页面是否简洁。
- 标题层级是否清晰。
- 信息是否重复。
- 卡片是否过多。
- 图表是否真实。
- 页面是否有明显空白或拥挤。
- 是否能从报告顺利进入证据。

---

# 8. 文档治理

新增以下文档：

```text
docs/product_v2/
  00_PRODUCT_BOUNDARY.md
  01_UI_UX_DESIGN.md
  02_REPORT_SPEC.md
  03_EVIDENCE_EXPLORER_SPEC.md
  04_ENGINEERING_IMPLEMENTATION.md
  05_ACCEPTANCE_CHECKLIST.md
```

本轮重构完成后：
- 更新 README。
- 更新 PRD 和产品范围入口。
- 更新报告产品规格。
- 更新导航与页面说明。
- 标记过时的 Dashboard 产品文档。
- 保留统计方法论文档。
- 保留历史架构审计文档，但标注其审计日期和适用版本。
- 不允许旧文档继续声称不存在的功能已经实现。

---

# 9. 最终验收矩阵

| 领域 | 必须达到的结果 |
|---|---|
| 产品导航 | 只有 Daily / Periodic Research / Evidence Explorer 三个主要入口 |
| 首页 | 不再显示独立 Global Dashboard |
| 视觉系统 | 专业浅色、统一、响应式 |
| 日报 | 一次请求、无 Dashboard 双数据源、无重复结论 |
| 周报 | 重点解释变化、事件演化和跨国差异 |
| 月报 | 自然月、长期趋势、结构变化和判断回顾 |
| Explorer | 现有文章、事件、国家、主题、叙事、立场和趋势能力全部可访问 |
| 事件详情 | 原有时间线、覆盖、跨国分析、研判和证据能力保留 |
| 文章详情 | 原有分析结果和原文证据保留 |
| 证据链 | 关键结论可下钻到原始文章 |
| 统计 | 原有统计定义不被修改 |
| LLM | 不生成统计数字，不因页面加载自动调用 |
| 报告导出 | Markdown 与页面章节一致 |
| 兼容 | 旧路由继续有效 |
| 测试 | 后端测试、前端构建和 lint 通过 |
| 截图 | 提供真实运行页面截图 |
| 文档 | 新规范与实际代码一致 |

# 10. Cursor 最终执行要求

不要将本任务理解为“给现有页面换主题色”。

这是一次有明确目标的产品呈现层重构。

执行时：
1. 先核对当前分支和 Git 工作区。
2. 逐文件确认本规范与当前代码的映射。
3. 按实施顺序开发。
4. 每一阶段运行对应测试。
5. 不删除数据、不随意迁移数据库。
6. 不更改已冻结的产品范围和统计口径。
7. 遇到真正影响产品或数据的未知问题才向用户提问。
8. 完成后提交完整改动清单、测试结果和真实截图。

最终以产品边界、UI/UX 规范、报告规格和 Explorer 规格为验收依据，而不是以“保留了多少旧页面”为验收依据。
