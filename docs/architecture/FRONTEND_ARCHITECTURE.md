# 前端架构

`frontend/` 是 NovelScope 唯一正式前端，使用 React + TypeScript + Vite，通过共享 API client 连接 `backend/webapp/` 中的 FastAPI 后端（Python 导入名为 `webapp`）。旧版静态前端已退役并删除，不再维护。

新增页面放在 `frontend/src/features/<业务域>/pages/`；页面专属组件、services 和 types 放在对应 feature 中。跨业务复用组件、API 基础 client、hooks 与类型放在 `frontend/src/shared/`。路由统一登记于 `frontend/src/app/router.tsx`。启动方式为项目根目录 `start.bat`，前端默认 5173，后端默认 8000，Vite 将 `/api` 代理到 FastAPI。

- 内容标签管理：`/admin/content-tags?gender=male&source=all`；频道为 `male|female`，默认 `male`；来源为 `all|author|platform|new`。
- 作者、平台来源记录根据 `work_pk` 与 `works.gender` 过滤，未知性别记录只留在数据库。
- 页面顶部有三个独立、默认折叠的待处理工作区；正式六维分类树只显示已审核的二级分类和三级概念。
- 作者来源同频道同规范化名称聚合审核；平台原始同名记录提供组级映射。聚合仅为 UI/工作流视图，不合并不同来源行。
- 女频正式分类目录尚未建立。当前无性别范围的候选不会投射到任一频道，女频作者标签的正式发布也被阻止。
- 频道切换通过带频道 key 的查询重新加载数据，并重置页面状态。

作者组审核接口使用现有 `standard_feature_source_tags` 与 `standard_feature_tag_audit_log`；正式概念发布和临时候选清理处于同一 SQLite 事务。来源快照保留在审计日志，不创建作品-正式概念关联。此流程和各来源 API 说明见 [内容标签管理](../user/CONTENT_TAG_MANAGEMENT.md) 与 [作者自标检测](../reference/AUTHOR_SELF_TAG_DETECTION.md)。
