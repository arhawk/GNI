# GNI Product V2 Refactor Documents

本目录包含 GNI 从分散式舆情后台重构为小而精美的研究型产品所需的产品和工程规格。

## 文件清单

| 文件 | 用途 |
|---|---|
| `00_PRODUCT_BOUNDARY.md` | 产品定位、范围、固定数据与分析规则 |
| `01_UI_UX_DESIGN.md` | 全局导航、视觉语言、页面布局和交互 |
| `02_REPORT_SPEC.md` | 日报、周报、月报产品规格 |
| `03_EVIDENCE_EXPLORER_SPEC.md` | Explorer 子视图、旧页面整合与路由迁移 |
| `04_ENGINEERING_IMPLEMENTATION.md` | 文件级工程范围、实施顺序、接口与测试约束 |
| `05_ACCEPTANCE_CHECKLIST.md` | 最终验收清单 |

## 建议放入仓库的位置

```text
docs/product_v2/
```

## 使用顺序

1. 先阅读 `00_PRODUCT_BOUNDARY.md`，确定产品边界和不可变规则。
2. 阅读 `01_UI_UX_DESIGN.md`，确定目标信息架构和页面体验。
3. 阅读 `02_REPORT_SPEC.md`，确定报告内容和数据表达。
4. 阅读 `03_EVIDENCE_EXPLORER_SPEC.md`，确定旧分析能力如何整合。
5. 阅读 `04_ENGINEERING_IMPLEMENTATION.md`，按依赖顺序实施。
6. 使用 `05_ACCEPTANCE_CHECKLIST.md` 验收。

## 重要说明

这些文档是产品重构目标规格，不等于已经完成代码实现或测试通过。

工程实施前，Cursor 必须对照当前分支代码逐项核验文件路径、API 契约和真实数据字段。若本文档中的代码现状描述与当前仓库不一致，应记录差异并以当前代码为事实依据；不得凭文档猜测实现。

统计方法和数据模型的既有权威文档仍然有效，尤其是仓库中的统计方法论文档。产品文档不得擅自覆盖数据库事实或改变既定统计口径。
