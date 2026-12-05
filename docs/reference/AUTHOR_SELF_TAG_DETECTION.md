# 作者自标标签检测技术说明

关联操作说明见[内容标签管理](../user/CONTENT_TAG_MANAGEMENT.md)。

作者自标标签由简介前置结构化识别流程提取；作者运营信息及待人工判断记录使用独立数据表。原始表达和审核标准化名称分开保存。

## 内容标签管理中的审核与发布

作者标签管理已整合在 `/admin/content-tags?gender=male&source=author`。频道仅显示男频、女频，默认男频。来源查询通过 `work_pk` 连接 `works.gender`；未知性别记录保留在数据库，不进入任一频道。

待处理区域分为作者自标、平台原始、新增候选三块，默认独立折叠。作者自标在同一频道内按 `NFKC(normalized_text).strip()` 聚合。聚合操作只是一种审核工作视图，不改变来源行；详情逐条展示作品关联和原文证据。名称编辑会更新该名称组的规范化名称及审核说明，但保留 `raw_tag`、`original_block`、作品主键和标签顺序。

`POST /api/v1/admin/tag-taxonomy/sources/author-tags/review-group` 执行作者名称组审核。通过时必须选择审核通过的二级分类；事务中复用唯一同名且同二级分类的正式概念，或新建一个 `source_type='author_self_tag'` 概念，然后仅删除组内精确匹配的作者来源行。删除前证据快照写入既有审核日志。该流程不写 `standard_feature_relations`，不处理其他来源类型、性别频道或其他规范化名称。驳回和撤回则保留来源行并逐行写审核日志。

来源行清理后，对正式作者来源概念的状态撤回/调整使用 `PUT /api/v1/admin/tag-taxonomy/tags/{concept_id}/review`；审核历史使用 `/tags/{concept_id}/history`。其响应明确返回 `source_records_restored=0`，不会虚构已清理的作品来源关联。

平台原始标签按频道和规范化原始名称提供一次映射操作，后端对该名称组的原始平台记录逐行更新和审计；不同来源类别绝不因同名而合并。

## 当前性别范围限制

正式分类表没有性别作用域字段，当前目录属于男频。女频作者原始候选可以筛选和审核状态处理，但通过发布到正式目录的 API 会返回冲突错误，不会写入男频目录。`standard_feature_tag_candidates` 缺少作品/性别归属，因此无性别的新候选不映射进男频或女频。此次没有修改数据库 Schema。

本次变更未执行历史提取或正式数据库写入。
