# EXP-023 表格单元格高亮、引用复制与页码跳转

本实验验证稳定的 evidence locator、表格单元格渲染和高亮、引用复制格式、页码跳转目标，以及跨文档和缺失定位的守卫。

## 运行

```bash
python experiments/EXP-023-citation-locator/run.py
```

runner 使用合成 `DocumentChunk`、`TableBlock` 和静态前端源码检查，不打开真实 PDF viewer，也不访问远程 API。

## 验收

- locator 的必填标识与可选 row/column/bbox 字段可序列化
- 表格 headers、unit、cells 和命中单元格可以被恢复
- row/column 缺失时保持 `null`，不能猜测坐标
- 复制内容包含 quote、页码、表格或 evidence_id
- 页码 URL 同时携带 doc_id、page 和 evidence_id
- 跨文档证据不会被另一个文档的 locator 读取

真实浏览器权限和 PDF viewer 没有在该 smoke 中执行，相关线上指标保持 `null`。
