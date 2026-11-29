# GNI Evidence Explorer Specification
## 原有分析页面整合、功能保留与路由迁移规范

版本：1.0  
适用范围：`web/src/pages/*`、`web/src/components/*`

---

# 1. 目标

将现有多个独立分析页面整合为一个 Evidence Explorer 研究入口。

不是删除原有能力，而是将分散的分析功能统一到一个研究工作台中。

Explorer 主要承担：
- 文章证据查询。
- 事件追踪。
- 国家媒体比较。
- 主题分析。
- 叙事分析。
- 情感与立场核查。
- 历史趋势研究。

# 2. Explorer 页面结构

顶部：

```text
Evidence Explorer
搜索文章、事件、国家或叙事

[Articles] [Events] [Countries] [Topics]
[Narratives] [Sentiment & Stance] [Trends]

当前视图内容
```

视图切换使用 Tabs 或二级导航。

筛选器只显示当前视图相关的选项。

所有视图共享：
- 统一时间窗口。
- 统一视觉样式。
- 统一空状态和错误状态。
- 统一证据抽屉。
- 统一返回报告的导航。

# 3. Articles：文章浏览器

当前实现：
`web/src/pages/Explorer.tsx`

已有能力：
- 关键词搜索。
- 国家筛选。
- 来源筛选。
- 主题筛选。
- Sentiment 筛选。
- Stance 筛选。
- 分页。
- 文章详情跳转。
- Evidence Drawer。

这些能力全部保留。

## 3.1 目标页面

顶部：
- 搜索框。
- 时间窗口。
- 国家筛选。
- 来源筛选。
- 主题筛选。
- 立场筛选。
- 情感筛选。

默认状态只显示搜索框、时间窗口和一个“筛选”入口。点击筛选后显示更多条件，避免初始页面出现过多控件。

列表建议字段：
- 发布时间。
- 国家 / 媒体。
- 文章标题。
- 主题标签。
- 情感。
- 对华立场。
- 证据入口。

排序默认按 `published_at` 倒序。

保留当前分页逻辑，不在本轮增加无限滚动。

## 3.2 Article Detail

当前实现：
`web/src/pages/ArticleDetail.tsx`

保留：
- 标题。
- 来源和国家。
- 发布时间。
- 原文链接。
- Article ID。
- Sentiment。
- Stance。
- Stance Target。
- Expression Owner。
- Analysis Schema Version。
- Topics。
- Narratives。
- Evidence。
- Relevant Content 摘录。

视觉改造：
- 标题和来源信息放在页面顶部。
- 分析结果以结构化卡片显示。
- 原文摘录和证据片段单独呈现。
- `quoted_actor` 必须明确显示为引述对象，不能误导为媒体自身立场。
- 原文不可用时显示真实限制。

不增加新的文章分析维度。

# 4. Events：事件浏览与详情

当前实现：
- `web/src/pages/Events.tsx`
- `web/src/pages/EventDetail.tsx`

## 4.1 事件列表

当前 `Events.tsx` 只有一个简单列表，按事件时间排序，最多获取 50 个事件。

改成更适合研究的事件列表。

每条事件显示：
- 事件标题。
- 事件状态。
- 事件时间。
- 关联文章数。
- 涉及国家数。
- 主要来源。
- 最近报道时间。
- 重要性或风险标记（仅使用已有真实字段）。

提供基础筛选：
- 时间范围。
- 国家。
- 事件状态。
- 关键词。

不要新增复杂事件关系图。

## 4.2 事件详情

保留当前 EventDetail 的能力。

当前页面已经包含：
- overview
- timeline
- coverage
- cross_country
- assessment
- evidence

这些能力是有价值的，不应重写为简单事件详情页。

重新组织为：

1. Event Overview
   - 事件摘要。
   - 事件时间和时间可信度。
   - 参与主体。
   - 事件状态。
   - 重要性。
   - 关联文章和国家。

2. Event Timeline
   - 事件实际发展节点。
   - 媒体报道发布时间。
   - 两种时间必须分开。
   - 事件时间未知时不得使用发布时间伪造。

3. Media Coverage
   - 报道量。
   - 国家分布。
   - 来源分布。
   - 报道时间变化。

4. Cross-country Comparison
   - 各国媒体报道差异。
   - 主题和叙事差异。
   - 样本量和立场覆盖率。

5. Assessment
   - 事件背景。
   - 发生了什么。
   - 关键进展。
   - 媒体报道。
   - 跨国差异。
   - 影响分析。
   - Watchlist。

6. Evidence
   - 代表文章。
   - 原文片段。
   - Evidence Drawer。
   - 支持与反向证据。

保留现有事件详情 API，不为 UI 重构重建事件模型。

# 5. Countries：国家媒体比较

当前实现：
`web/src/pages/Countries.tsx`

已有能力：
- 国家选择。
- 多国比较。
- 文章数量。
- 报道变化。
- 来源数量。
- 立场覆盖率。
- Sentiment。
- 主题分布。
- 重点事件。
- 代表文章。
- 单国媒体注册详情。

全部保留。

目标页面：

顶部选择 2–4 个国家进行比较。

每个国家显示：
- 报道文章数。
- 与上期变化。
- 活跃报道来源数。
- 主题分布。
- Sentiment。
- Stance 分布和覆盖率。
- 代表事件。
- 代表文章。

比较表必须保证同一时间窗口和一致的统计口径。

样本不足时显示明确提示。

不得把国家媒体样本写成国家政府立场。

国家详情可以通过国家卡片点击进入。

# 6. Topics：主题分析

当前实现：
`web/src/pages/Topics.tsx`

已有四大板块 × 十五固定议题结构。

保留现有 taxonomy，不在本轮扩展分类体系。

目标页面：

第一层：
- 四大板块概览。
- 15 个议题的文章量。
- 主题变化。
- 主题文章量占比。
- 主题间允许重叠的说明。

第二层：
- 选定议题趋势。
- 国家分布。
- Stance 分布和覆盖率。
- 主要驱动事件。
- 主要报道媒体。
- 代表性叙事。
- 相关文章。

主题详情必须能跳转到 Article Explorer，并保留筛选条件。

# 7. Narratives：叙事分析

当前实现：
`web/src/pages/Narratives.tsx`

保留：
- Narrative Cluster 列表。
- 叙事详情。
- 相关国家。
- 支持文章。
- Counter Evidence。
- 时间信息。
- 趋势状态。

目标展示：
- 叙事名称。
- 核心主张。
- 主要报道国家。
- 相关文章数量。
- 首次观察时间。
- 最近观察时间。
- 当前趋势状态。
- 支持证据。
- 反向证据。

叙事趋势状态可使用现有值：
- emerging
- dominant
- declining
- diverging
- migrating
- diffusing

实际枚举以当前后端契约为准，不擅自新增状态。

不得推断媒体之间存在协调传播，除非有独立证据。

# 8. Sentiment & Stance：情感与立场

当前实现：
`web/src/pages/SentimentStance.tsx`

保留为 Explorer 内的独立研究视图。

明确区分：

Sentiment：
- 媒体报道的情绪倾向。

Stance：
- 媒体自身对中国大陆的立场。

必须显示：
- Positive。
- Neutral。
- Negative。
- Unclassified。
- Coverage Rate。
- 样本数量。
- Expression Owner。
- Target。

媒体自身表达和 quoted_actor 必须区分。

纯客观报道且没有明确方向性媒体评价时归为 Neutral。

不得通过将引用对象的立场继承给媒体来提高覆盖率。

# 9. Trends：历史趋势

当前实现：
`web/src/pages/Trends.tsx`

现有页面以简单条形图、情感表格和主题列表呈现。

升级为：
- 报道量历史趋势。
- 国家趋势。
- 主题趋势。
- 立场变化。
- 时间窗口对比。

优先复用现有 SVG/CSS 图表组件。

每条趋势必须显示：
- 时间窗口。
- 指标定义。
- 样本数量。
- 数据来源。
- 是否存在不完整周期。

不新增无数据支撑的社媒兴趣曲线。

# 10. Alerts 与 Outlook

## Alerts

当前实现：
`web/src/pages/Alerts.tsx`

保留现有情报预警和系统告警的区别，以及 acknowledge、resolve、close 等操作。

但不再作为普通研究人员的一级产品入口。

入口：
- 日报的“查看全部信号”。
- Explorer 的相关信号跳转。
- 管理入口。

系统告警不得伪装成舆情研究结论。

## Outlook

当前实现：
`web/src/pages/Outlook.tsx`

其观察清单和条件性展望融入：
- Daily Watchlist。
- Weekly Next Week Priorities。
- Monthly Strategic Outlook。

保留现有 API 与数据能力。

旧 `/outlook` 路由保留兼容，跳转至日报或月报对应的展望章节。

# 11. System：系统管理

当前实现：
`web/src/pages/System.tsx`

保留：
- 来源总量。
- 活跃来源。
- 文章总量。
- 分析积压。
- 排除文章。
- 来源健康。

不进入普通研究导航。

放在底部 Administration 区域。

不要假设系统已有用户权限系统；如果没有认证能力，不要制造虚假的权限控制。

# 12. 路由迁移

目标主要路由：

```text
/daily
/research
/explorer
/explorer/articles
/explorer/events
/explorer/countries
/explorer/topics
/explorer/narratives
/explorer/stance
/explorer/trends

/events/:id
/articles/:id

/alerts
/system
```

兼容旧路由：

```text
/               -> /daily
/reports        -> /daily
/outlook        -> /daily#watchlist
/countries      -> /explorer/countries
/topics         -> /explorer/topics
/narratives     -> /explorer/narratives
/stance         -> /explorer/stance
/trends         -> /explorer/trends
/events         -> /explorer/events
/explorer       -> /explorer/articles
```

`/events/:id` 和 `/articles/:id` 必须继续可用。

如果现有报告或证据链接使用旧路由，不能直接失效。

# 13. 全局搜索与证据抽屉

保留：
- `TopSearch`
- `CommandPalette`
- `EvidenceProvider`
- `EvidenceDrawer`
- `EvidenceContext`

更新 Command Palette 导航项，删除旧的主导航列表。

搜索结果仍然支持文章、事件、国家、来源。

证据抽屉继续支持：
- 原文摘录。
- Evidence Segment。
- 原文偏移高亮。
- 证据来源限制。
- 相关证据导航。

# 14. Explorer 验收

- 所有原有分析能力仍可访问。
- 主要导航只有三个产品入口。
- 文章、事件、国家、主题、叙事、立场、趋势都可以在 Explorer 中使用。
- 旧路由不失效。
- 报告中的跳转链接能正确定位。
- 证据抽屉可以从所有视图打开。
- 时间窗口一致。
- 样本量和数据局限明确。
- 不新增没有明确用户价值的分析页面。
