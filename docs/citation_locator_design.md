# EXP-023 表格单元格高亮、引用复制与页码跳转设计

## 背景

当前引用芯片可以打开证据抽屉并显示页码、表格标识和原文，但没有把表格结构还原成可定位的单元格，也没有复制引用或跳到文档页的明确操作。财报用户需要快速复核“哪一行、哪一列、哪一页”。

## 目标

- 将已验证 citation 映射为稳定的 `EvidenceLocator`
- 在证据抽屉展示表头、单位、行列和值，并高亮命中的表格单元格
- 支持复制“结论 + 页码 + 表格/单元格 + evidence_id”格式的引用
- 支持页码跳转，优先打开本地文档 viewer URL，缺少 viewer 时显示可复制页码，不伪造可用链接
- 保持引用只读，任何跳转和复制都不能改变证据内容

## 契约

`EvidenceLocator` 字段包括 `evidence_id`、`doc_id`、`page`、`table_id`、`row`、`column`、`bbox`、`quote`、`source_kind`。row/column 缺失时保持 null，不能猜测单元格。

后端新增 `GET /v1/documents/{doc_id}/evidence/{evidence_id}`，只返回已存储的 DocumentChunk、匹配的 TableBlock 和 page metadata。不存在或跨文档 ID 返回 404。响应不包含上传原始字节或 secret。

## 前端交互

- 证据抽屉增加“复制引用”“打开第 N 页”“表格定位”操作
- 表格证据显示二维表格，命中的 row/column 使用 `data-evidence-cell="..."` 和 `aria-current="true"` 高亮
- 复制成功使用 toast，Clipboard API 不可用时降级为可选文本框，不丢失引用
- 页码跳转必须带 doc_id、page 和 evidence_id，禁止只拼接用户输入到 URL

## 验收指标

- `locator_schema_valid_rate`
- `table_cell_render_rate`
- `highlight_target_rate`
- `citation_copy_format_rate`
- `page_jump_target_rate`
- `missing_locator_no_guess_rate`
- `cross_document_locator_leak_rate`

真实 PDF viewer、浏览器复制权限和跨设备跳转没有在静态 smoke 中执行时，相关线上指标保持 `null`。

## 回滚

删除 evidence endpoint 和前端操作按钮即可回滚。原有引用芯片和证据抽屉必须保持可用，后端 404 不能导致整个回答失败。
