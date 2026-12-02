# Deterministic Event Matching PR 改造说明：Action-level Event Identity

**状态：** Implementation specification  
**适用分支：** `cursor/deterministic-event-matching-2d3a`  
**产品决策：** Event 粒度采用 **A：具体行动级事件（Action-level Event）**  
**范围：** 修订当前 deterministic event matching PR；先审计、Dry Run、校准，再决定是否启用持久化  
**约束：** 不引入 Embedding / Vector DB / 新增 LLM 调用 / 大型人工词表；本轮原则上不做数据库迁移

---

## 0. 本文目的与优先级

本文将 GNI 已确定的事件粒度决策转化为当前确定性事件匹配 PR 的工程改造要求，重点解决人工抽查发现的 **same-type multiple-instance false merge（同类型多实例错误合并）**。

本文是当前 PR 的专项改造规格，不替代 GNI 的总产品蓝图、数据契约和现有事件指纹文档。若实现需要改变现有字段、关系枚举或数据库结构，必须先说明原因、影响范围和兼容方案，不得自行扩大范围。

实施时应先阅读并对齐：

- `docs/EVENT_FINGERPRINT.md`
- `docs/EVENT_INTELLIGENCE_IA.md`
- `docs/BLUEPRINT_V4.md`
- `docs/DATA_SCHEMA.md`
- 当前 PR 的实际代码和测试

如本文与旧版 Event Fingerprint 中“相似指纹即可匹配”的规则存在冲突，以本文的 **具体行动身份优先、正向证据合并、实例冲突阻断** 原则修订匹配决策；不得因此改变文章采集、文章分析、Topic、Narrative、情感/立场或统计口径。

## 1. 已冻结的产品语义：一个 Event 是一次具体行动

### 1.1 定义

GNI Event 表示一个具有可识别现实行动边界的具体行动实例。它不是议题、政策主题、行为类别或长期争端。

判断核心问题：

> 这些文章是否在报道同一次具体现实行动，而不仅仅是描述相似的行动？

基本区分：

| 概念 | 负责回答 | 示例 |
|---|---|---|
| Topic | 讨论什么议题 | 中美贸易、半导体、外交关系 |
| Event | 发生了哪一次具体行动 | 某机构在某日发布某项具体公告 |
| Narrative | 媒体如何解释、评价和框定 | 国家安全、经济威胁、技术竞争 |
| Article | 哪篇媒体内容提供报道或证据 | Reuters 对该公告的报道 |

Topic 可以长期延续；Narrative 可以跨多个事件出现；Event 必须指向具体行动实例。

### 1.2 事件边界规则

| 情况 | 预期处理 |
|---|---|
| 同一具体公告被不同媒体、不同语言报道 | SAME_EVENT |
| 同一行动被不同措辞转述 | SAME_EVENT |
| 同一政策下不同的独立公告 | 不同 Event |
| 政策宣布与正式发布实施细则 | 分开建 Event；可建立 RELATED_SUB_EVENT |
| 宣布措施与措施实际生效/执行 | 分开建 Event；可建立关系 |
| 同一政策后续扩大制裁名单或新增措施 | 若构成独立行动，建立不同 Event |
| 同一议题下不同具体措施 | 不同 Event |
| 评论、分析或回顾文章提及既有行动 | 不因背景提及而新建 Event；只有明确报道同一行动时才关联 |
| 同一行动后续报道补充细节 | 可关联原 Event，不因发布时间不同而新建 Event |
| 准备、提议、决定、签署、实施等阶段 | 根据是否形成独立、可识别的现实行动判断，不机械地全部合并或拆分 |

**重要：** “同一政策”不等于“同一事件”；“同一主体 + 相似动作 + 相似对象”也不充分证明是同一次行动。

### 1.3 多阶段关系

不同阶段若构成独立行动，应分别成为 Event，并可用现有关系类型表达上下游关系：

- `SAME_EVENT`：同一次行动的多篇报道。
- `RELATED_SUB_EVENT`：同一政策/行动序列中的独立阶段或子行动。
- `SAME_TOPIC_DIFFERENT_EVENT`：议题相同，但具体行动实例不同。
- `UNRELATED`：无足够关联或存在明确冲突。
- `INSUFFICIENT`：证据不足，不能安全判断。

优先复用现有枚举与数据关系。若当前代码没有完全对应的关系，不要未经审计就新增数据库枚举；先提出兼容映射方案。

---

## 2. 当前校准结果与问题定位

当前 PR 校准信息（约值，仍可能随 PR 运行变化）：

| 指标 | 当前值 |
|---|---:|
| Extraction Coverage | 0.92 |
| Event Linking Rate | 0.91 |
| Proposed-link Precision | 0.20 |
| False Merge Rate | 0.80 |
| FSR（应链接子集） | 0.38 |
| Unresolved Candidate Rate | 0.09 |

评估材料：

- 约 500 篇合成文章：用于场景覆盖与压力测试。
- 约 240 对人工抽查文章对：用于校准匹配边界。
- 人工抽查不是自动生成的 Phase C 金标；不得把合成标签或算法自标结果冒充人工金标。

主要错误模式：**同类型多实例被错误合并**。即主体、动作、对象可能相同或相近，但它们对应不同的现实行动实例。

因此，本轮主要瓶颈已经从候选提取转向 Event Instance Disambiguation。不要以提高 linking rate 为首要目标，也不要只调低或调高一个全局阈值。

> 指标分母必须沿用当前评估脚本的明确定义并在报告中写出。不得仅凭 Precision 与 False Merge Rate 的数值互补关系，擅自推断 240 对的抽样分母或样本构成。

---

## 3. 改造原则与非目标

### 3.1 必须遵守

1. 候选召回与是否合并分离：相似度只用于召回候选，不直接触发 SAME_EVENT。
2. 自动合并需要正向身份依据；“没有发现冲突”不等于“证明是同一次行动”。
3. 明确的实例身份冲突优先于相似度分数。
4. 缺失字段不是冲突，但会降低自动合并资格。
5. 对信息不足的候选允许保持独立或 unresolved，不为提高链接率而猜测。
6. 聚类必须检查簇级一致性，阻止传递性桥接错误。
7. 保留原始自然语言字段与证据；Key 只是辅助索引。
8. `event_time` 必须表示行动发生/宣布时间；不得用 `published_at` 覆盖 `event_time`。
9. 确定性模式不得调用 LLM；不得增加 LLM Token。
10. 保持 Dry Run 零生产写入、幂等、可审计、可回滚。

### 3.2 本轮明确不做

- 不部署 Embedding 模型或向量数据库。
- 不引入新的 LLM 事件裁判或重跑文章 LLM 分析。
- 不维护庞大的 Actor / Action 人工同义词词表。
- 不为本次匹配临时改造整个事件数据模型。
- 不改写 Topic、Narrative、Sentiment、Stance 和报告统计口径。
- 不以合成数据分数替代真实人工抽查。
- 不把“同一政策主题”直接当作父 Event 并合并所有行动。

---

## 4. Event Identity：具体行动身份表示

先复用现有 Fingerprint/Card 数据构造匹配阶段的内部身份对象。除非审计证明现有持久化字段无法承载必要信息，否则本轮不新增数据库列。

建议的内部结构（字段名称可按现有代码规范调整）：

```python
@dataclass
class EventIdentity:
    actor: str | None
    action: str | None
    object: str | None
    target: str | None

    event_time: datetime | None
    event_type: str | None
    location: str | None
    qualifiers: dict[str, object]

    instrument: str | None
    reference_ids: list[str]
    identity_evidence: list[str]
    completeness: str
```

### 4.1 六类身份维度

| 维度 | 作用 | 说明 |
|---|---|---|
| Actor | 核心身份 | 谁采取行动；机构/主体身份要尽量具体 |
| Action | 核心身份 | 具体做了什么；区分提议、宣布、签署、发布、实施、撤销等行动阶段 |
| Object / Target | 核心身份 | 对什么对象采取行动；保留对象粒度 |
| Event Time | 实例锚点 | 行动发生/宣布时间，不等同于文章发布时间 |
| Instrument / Reference | 强身份锚点 | 法案、行政命令、公告、清单、文件编号、会议/声明名称等 |
| Location | 辅助身份锚点 | 对有实际地点意义的行动提供佐证；必须保留地点类型语义 |

现有 Fingerprint 的 `target`、`event_type`、`qualifiers` 等字段继续保留，不要为了套用上述表格而删除现有字段。

### 4.2 Reference / Instrument 证据来源

优先复用现有文章和结构化结果中已存在的信息：

- 官方文件编号、法案编号、行政命令编号。
- 公告、声明、会议或制裁清单的具体名称。
- 可靠的官方文件 URL。
- 文件标题、版本、发布日期。
- 文章中明确引用的政策工具或行动标识。

约束：

- URL 不同不自动代表不同事件；同一文件可能存在多个 URL、镜像或版本。
- 同一文件编号是强正向证据，但仍需确认 Actor / Action 语义不矛盾。
- 同一政策的不同修订版本可能对应不同阶段，需结合文件内容与行动边界判断。
- 不能只凭标题关键词相同就认定同一行动。
- 暂时无法可靠提取的字段保持 NULL，不要编造。

### 4.3 时间语义

必须分别使用：

- `event_time`：行动发生或正式宣布的时间。
- `published_at`：文章发布时间。
- `first_seen_at`：系统首次发现文章的时间。

`published_at` 可用于候选召回或展示“报道时间代理”，但不得写入或伪装成 `event_time`。如果真实行动时间不明确，保持 NULL；可在诊断中记录 publication-time proxy，但必须显式标记。

不能仅因报道日期相差超过固定窗口就断言不同事件；同一公告可能被后续报道。也不能仅因时间接近就认定同一事件。

---

## 5. 三层匹配流水线

### Layer 1 — Candidate Retrieval（候选召回）

目标：找出可能报道同一行动的候选，不在这一层做最终合并决定。

复用已有确定性能力：

- SQL / 数据库过滤与已有索引。
- Actor Key、Action Key、Object Key（若存在）。
- 自然语言字段归一化。
- RapidFuzz。
- TF-IDF cosine。
- Token Jaccard / overlap。
- Event time 与发布时间辅助窗口。
- 现有 Summary、Qualifiers 和 evidence 文本。

要求：

- 保留宽召回，但设置可解释的候选来源。
- 不得因缺少 `actor_key` 或 `action_key` 就直接丢弃有可用自然语言身份信息的候选。
- Key 缺失时可使用自然语言字段召回。
- 不把召回分数当作合并置信度。
- 不新增 Embedding 或 LLM 调用。

### Layer 2 — Event Identity Verification（行动实例验证）

对每个候选对执行以下检查：

1. Actor 身份兼容性。
2. Action 的具体语义与阶段兼容性。
3. Object / Target 粒度与一致性。
4. Event time 的一致性或可解释差异。
5. Instrument / Reference 是否相同、不同或未知。
6. Location 是否提供支持或冲突。
7. Evidence 是否共同指向同一次具体行动。

输出至少包含：

- `decision`
- `confidence`（算法分数，不是真实准确率）
- `positive_evidence[]`
- `conflicts[]`
- `missing_identity_fields[]`
- `decision_basis`
- `candidate_retrieval_reasons[]`

#### 5.2.1 明确冲突检查

需要识别但不能过度推断的冲突包括：

- 不同且明确的行动对象。
- 不同的独立政策工具或官方行动文件。
- 明确属于不同现实行动的日期/地点/行动阶段。
- Actor 不同且没有可验证的代表、授权或组织关系。
- 一方描述提议/计划，另一方描述另一项独立的实际执行行动。
- 其他有文章证据支持的实例身份冲突。

缺失值不能当作冲突。仅有不同 URL、不同媒体、不同报道日期，也不能当作冲突。

#### 5.2.2 自动 SAME_EVENT 的门槛

自动合并必须具备正向身份依据。可接受的依据组合包括：

- 同一具体官方 Reference / Instrument，且 Actor、Action 无实质矛盾。
- 同一具体公告或行动身份，且 Actor、Action、Object/Target、Event Time 等信息共同吻合。
- 明确的同一行动报道证据，且不存在实例冲突。

以下情况不能自动 SAME_EVENT：

- 仅仅 Topic 相同。
- 仅仅 Actor 相同。
- Actor + Action 相似，但没有实例身份依据。
- 文本相似度很高，但具体行动实例不明确。
- 缺少关键身份字段，且没有其他强身份锚点。
- 只有“没有发现冲突”，没有正向证据。

若现有数据不足以判断，返回 `INSUFFICIENT` 或保留独立候选，不强行合并。

### Layer 3 — Cluster Consistency（事件簇一致性）

禁止使用无约束的传递闭包或“与簇内任意一张卡相似就加入”的规则。

反例：

- A：美国宣布对中国电动车加征关税。
- B：美国调整对中国商品的贸易措施（描述宽泛）。
- C：美国对中国半导体产品实施出口限制。

若 A 与 B、B 与 C 都有文本相似性，不能因此把 A、B、C 合并为一个 Event。

加入已有簇前：

1. 与簇的代表身份比较。
2. 与簇内核心成员比较。
3. 检查是否有明确身份冲突。
4. 检查候选是否通过宽泛中间卡片桥接不同实例。
5. 确认加入后整个簇仍指向同一次具体行动。

不要求候选与簇内每篇低质量背景文章都高度相似，但必须与代表身份和足够的核心证据一致。宽泛、缺失信息的卡片不得单独成为连接两个簇的桥梁。

若簇中出现两个有证据支持的不同具体行动身份，应阻止继续合并，并输出 cluster conflict / split proposal。不得静默覆盖或自动破坏已有人工确认关系。

---

## 6. 关系决策与优先级

决策顺序建议：

1. 先检查硬身份冲突。
2. 再检查强正向身份锚点。
3. 再检查具体行动阶段与关系。
4. 再检查簇级一致性。
5. 最后才使用相似度分数辅助决策。
6. 证据仍不足则保持 unresolved。

伪代码仅用于表达语义，具体函数必须按当前项目已有实现落地：

```python
def decide_relation(a, b):
    conflicts = detect_explicit_instance_conflicts(a, b)
    if conflicts:
        return DIFFERENT_EVENT_OR_UNRELATED

    if has_shared_specific_reference(a, b) and identities_compatible(a, b):
        return SAME_EVENT

    if has_positive_same_action_instance_evidence(a, b):
        return SAME_EVENT

    if are_independent_action_stages(a, b):
        return RELATED_SUB_EVENT

    if same_topic_but_distinct_action_instance(a, b):
        return SAME_TOPIC_DIFFERENT_EVENT

    if lacks_sufficient_identity_evidence(a, b):
        return INSUFFICIENT

    return existing_fallback_relation(a, b)
```

注意：`has_positive_same_action_instance_evidence` 必须由可审计的字段和证据组合实现，不得退化成“总相似度超过阈值”。

关系语义必须与现有 `contracts.py`、模型枚举和 API 兼容。若当前关系枚举不一致，先给出映射和迁移影响，不要直接改 schema。

---

## 7. Cluster Representative 与证据更新

代表卡优先级应由身份证据质量决定，不应简单选择文章数量最多、发布时间最早或文本最长的卡片。

建议优先考虑：

1. Actor 清晰。
2. Action 具体。
3. Object / Target 清晰。
4. Event Time 有可靠证据。
5. 有官方文件或直接行动 Reference。
6. Evidence 可追溯且字段完整。

后续文章可以补充身份信息、提升事件摘要质量，但不能因为代表卡变化而静默改变 Event 的现实行动身份。

遇到税率、金额、日期、名单等信息不一致时，不得立即拆分或合并。先区分：同一公告的报道误差、不同版本、后续修订、不同产品范围或不同独立行动。证据不足时保持冲突待审。

---

## 8. 诊断日志与可解释性

每一次拟合并、拒绝合并、关系判定和簇级冲突，都应能输出机器可读诊断。第一阶段可写入 Dry Run JSON/CSV，不要求新增数据库列。

示例：有具体共同身份锚点的同一行动：

```json
{
  "decision": "SAME_EVENT",
  "confidence": 0.94,
  "positive_evidence": [
    "same_actor",
    "same_action_instance",
    "same_target",
    "same_official_reference"
  ],
  "conflicts": [],
  "missing_identity_fields": [],
  "decision_basis": "shared_specific_action_reference"
}
```

示例：相同议题下的不同具体行动：

```json
{
  "decision": "SAME_TOPIC_DIFFERENT_EVENT",
  "confidence": 0.91,
  "positive_evidence": [
    "same_actor",
    "similar_action",
    "same_topic"
  ],
  "conflicts": [
    "different_policy_instrument",
    "different_action_date"
  ],
  "missing_identity_fields": [],
  "decision_basis": "distinct_action_instances"
}
```

示例：缺乏实例证据：

```json
{
  "decision": "INSUFFICIENT",
  "confidence": null,
  "positive_evidence": ["same_topic", "similar_summary"],
  "conflicts": [],
  "missing_identity_fields": [
    "event_time",
    "instrument",
    "reference_ids"
  ],
  "decision_basis": "no_positive_instance_identity_evidence"
}
```

诊断至少记录文章/候选 ID、候选事件 ID、cluster ID、决策、正向证据、冲突、缺失字段、触发规则、候选召回原因、匹配版本和 Dry Run 批次 ID。

`confidence` 只是规则/模型内部判断分数，不能表述为实际正确概率。

---

## 9. PR 代码审计与改造范围

必须先检查当前分支实际代码和 PR diff，不得假定文件结构与旧版本完全一致。

重点追踪当前事件流水线：

`ArticleAnalysis.structured_result → event_candidates → ArticleEventCandidate → FingerprintCard → normalize → candidate retrieval → pairwise relation → clustering → Event / EventArticle`

重点检查（路径若有变化，以仓库实际结构为准）：

| 模块 | 审计与改造重点 |
|---|---|
| `src/gni/events/extract.py` | 事件候选提取、自然语言字段保留、时间语义 |
| `src/gni/events/fingerprint.py` | 指纹字段、身份信息、归一化和身份冲突 |
| `src/gni/events/match.py` | 候选召回与关系判定分离、SAME_EVENT 门槛 |
| `src/gni/events/service.py` | cluster consistency、桥接保护、写入边界 |
| `src/gni/events/llm_grouping.py` | deterministic 路径必须零 LLM；保留现有可选兼容路径 |
| `contracts.py` / `models.py` | 仅审计兼容性；本轮默认不改 schema |
| 配置与测试 | 阈值、开关、人工校准数据、回归测试 |

修改前输出简短审计结论：当前 false merge 的实际触发代码、属于 pairwise 还是 transitive/cluster 问题、现有字段是否足够、最小修改文件集。不得在没有审计的情况下大范围重写模块。

---

## 10. 评估方案

### 10.1 两类数据集的职责

**A. 约 240 对人工抽查**

作为主要校准依据。先记录抽样方法、正负样本构成、标签定义和无法判断样本。不能默认所有 240 对都是 proposed links，也不能擅自更改 Precision、False Merge Rate、FSR 的分母。

检查样本是否覆盖：

- 算法已链接的文章对。
- 未链接但人工认为应链接的文章对。
- 同类型多实例负样本。
- 同一行动不同表达。
- 同一政策不同阶段。
- 同一主题不同措施。
- 背景提及。
- 信息不完整、无法判定的样本。

若当前抽样没有覆盖上述类型，应明确说明评估偏差；必要时增补分层样本，而不是重写旧标签。

**B. 约 500 篇合成文章**

只用于压力测试和边界场景覆盖，不作为主要准确率金标。至少构造以下测试：

| 场景 | 预期结果 |
|---|---|
| 同一官方公告，多媒体不同措辞 | SAME_EVENT |
| 同一行动，跨语言或同义改写 | SAME_EVENT（在现有能力可识别范围内） |
| 同 Actor / Action，不同 Object | 不合并 |
| 同 Actor / Object，不同措施 | 不合并 |
| 同政策，不同独立公告 | 不合并 |
| 宣布、实施细则、生效、执行 | 分开建 Event，按语义建立关系 |
| 同一行动，不同发布时间 | 可合并 |
| 历史背景提及 | 不新建 Event |
| 缺失 Actor / Target | 可召回，不自动猜测合并 |
| 宽泛中间卡片连接两个事件 | 不得桥接合并 |
| 同一文件的不同 URL / 镜像 | 不应仅因 URL 不同而拆分 |
| 同一文件的修订版本 | 根据实际行动阶段判断 |
| 簇中出现不同明确身份 | 阻止合并，输出冲突/拆分建议 |

### 10.2 指标定义

至少报告：

- Extraction Coverage。
- Event Linking Rate。
- Pairwise Linking Precision。
- False Merge Rate。
- False Split Rate / FSR。
- Unresolved Candidate Rate。
- Event Cluster Purity。
- Cluster Fragmentation。
- LLM Calls / Tokens。
- 自动合并数量、拒绝数量、unresolved 数量、拟拆分簇数量。

每个指标必须给出分子、分母、样本来源、是否人工标注及计算方式。区分 Article-level linking rate、Pairwise precision 和 Cluster purity，不得混用。

建议下一轮研发目标（不是效果保证）：

| 指标 | 目标 |
|---|---:|
| Extraction Coverage | ≥ 0.90 |
| Manually inspected Pairwise Precision | ≥ 0.85 |
| False Merge Rate | ≤ 0.15 |
| Additional LLM Calls | 0 |
| Additional LLM Tokens | 0 |

Precision 和降低 False Merge 优先于 Linking Rate。Unresolved 可以适度增加。240 对样本量有限，应报告不确定性/置信区间，并避免将小样本点估计解释成普遍准确率。

---

## 11. 实施阶段与验收门槛

### Step A — Audit（只读审计）

- 阅读当前 PR diff 和实际代码。
- 对人工抽查中的 false merge 分类。
- 定位具体规则和触发路径。
- 确认当前 Fingerprint 字段能否支持最小身份验证。
- 输出审计报告与最小修改方案。

**验收：** 每类主要 false merge 都能对应到实际代码路径或明确的数据缺失原因。

### Step B — Identity Verification（最小匹配改造）

- 加入正向身份依据要求。
- 加入明确实例冲突检查。
- 将召回分数与合并决策分离。
- 保留自然语言字段，不强制依赖 Actor/Action Key。
- 对信息不足候选采取保守策略。

**验收：** 同 Actor / Action / Object 但不同具体行动的回归用例不会自动合并。

### Step C — Constrained Clustering（簇级约束）

- 加入代表卡与核心成员一致性检查。
- 阻断宽泛中间卡片的桥接合并。
- 输出 cluster conflict / split proposal。
- 保护人工锁定、人工确认及其他受保护关系。

**验收：** 合成桥接场景不会把两个不同的具体行动实例并入同一簇。

### Step D — Diagnostics（诊断）

- 所有自动合并与拒绝决策均有理由。
- Dry Run 可导出 JSON/CSV。
- 诊断记录能追溯 Article / Candidate / Event / Cluster。

**验收：** 可以解释任意一条拟合并记录为什么被认为是同一次行动。

### Step E — Evaluation（评估）

- 跑完整 500 篇合成压力测试。
- 对 240 对人工抽查样本重新评估。
- 同时检查 Pairwise 与 Cluster 级指标。
- 报告新旧逻辑的对比和 unresolved 增量。

**验收：** 不以 Linking Rate 单指标宣布成功；达到或解释未达到 Precision / False Merge 目标。

### Step F — Historical Dry Run（真实历史数据 Dry Run）

- 对真实历史文章运行新算法。
- 不写入 Event / EventArticle / rollup / lifecycle。
- 导出拟合并、拟拆分、拒绝和 unresolved 清单。
- 人工抽查高风险簇和变化最大的簇。

**验收：** Dry Run 零生产数据变更；结果可重复、可审计。

### Step G — Controlled Persistence（受控启用）

仅在 Step A–F 验收后提出启用方案。必须先说明：

- 是否会改变已有 Event ID。
- 是否需要拆分或合并历史事件。
- 如何保护人工确认关系。
- 如何记录历史和回滚。
- 如何验证幂等性。

未经明确验收，不得直接覆盖生产事件簇。

---

## 12. 工程约束与兼容性

- 默认不做数据库迁移；若确实必要，先提交单独理由和兼容方案。
- 不改变现有 `event_time` / `published_at` / `first_seen_at` 语义。
- 不丢弃没有标准 Key、但有自然语言身份信息的候选。
- 不强制维护庞大的动作同义词表。
- deterministic 模式下 LLM 调用数和 Token 数必须为 0。
- Dry Run 不得写入 Event、EventArticle、rollup 或 lifecycle。
- 保留现有 API / CLI 参数兼容性。
- 保留人工确认、锁定、合并/拆分历史和回滚能力。
- 不影响 Daily / Weekly / Monthly Report、Evidence Explorer、Topic、Narrative、Sentiment / Stance 的既有契约。
- 不得把媒体发布时间作为事件发生时间持久化。
- 任何新增配置必须有安全默认值、说明和测试。

---

## 13. 最终 PR 交付报告

Cursor 完成后必须提供：

1. 当前 false merge 的真实根因与分类。
2. 改动前后的匹配和聚类流程。
3. 修改文件清单及每个文件的目的。
4. 正向身份依据与硬冲突规则清单。
5. 同一行动 / 不同实例 / 不同阶段的回归案例。
6. 500 篇合成压力测试结果（明确非人工金标）。
7. 240 对人工抽查结果、抽样限制及指标分母。
8. Pairwise Precision、False Merge、FSR、Cluster Purity、Fragmentation。
9. 新增 unresolved、拒绝合并、拟拆分数量。
10. LLM 调用数和 Token 数。
11. Dry Run 零写入证据。
12. 数据库变更、历史事件影响及回滚方案。
13. 未解决问题和已知限制。

**禁止仅凭测试通过、Linking Rate 上升或合成数据得分宣布改造成功。**

---

## 14. 最终设计原则

GNI 的事件系统必须始终能回答：

> 这些文章为什么有资格被认为是在报道同一次现实行动？

如果答案只有“主题相同”“主体相同”“动作相似”或“文本相似度高”，就不足以自动合并。

**Topic 聚合议题；Event 识别具体行动；Narrative 解释媒体如何讲述这些行动。**

事件簇的可信度优先于事件链接数量。
