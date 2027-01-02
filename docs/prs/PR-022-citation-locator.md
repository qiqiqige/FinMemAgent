# PR-022 表格单元格高亮、引用复制与页码跳转

## 背景

引用抽屉已经显示页码和表格标识，但复核者还需要看到具体单元格，复制可直接放入审计记录的引用，并跳转到对应文档页。

## 目标

- 固化 `EvidenceLocator` 字段和跨文档校验
- 返回已存储 chunk、表格和页 metadata，不暴露原始上传字节
- 在证据抽屉还原 headers、单位、行列和值
- 高亮已知 row/column，缺失坐标保持为空
- 提供安全的引用复制和带 evidence_id 的页码跳转

## 架构变化

- 后端增加 evidence locator 查询契约和 `GET /v1/documents/{doc_id}/evidence/{evidence_id}`
- 前端证据抽屉增加 table cell rendering、`data-evidence-cell`、`aria-current`、复制引用和页码跳转操作
- 静态契约测试覆盖引用操作、单元格标识和可访问性属性
- `experiments/EXP-023-citation-locator` 提供合成数据 smoke 和结果文件

## 验证结果

- EXP-023 smoke 覆盖 locator schema、表格结构、目标高亮、复制格式、页码 URL、缺失坐标和跨文档隔离
- 真实 PDF viewer、浏览器 Clipboard 权限和远程服务没有在 smoke 中执行，相关线上指标保持 `null`
- 全量 pytest 结果应写入合并时的日报，不在该 PR 文档中虚构准确率、QPS、P95 或 GPU 指标

## 回滚方式

回滚 evidence endpoint 和前端 locator 操作即可恢复已有引用芯片和证据抽屉。后端未知 evidence_id 继续返回 404。

## 尚未解决的问题

- 本地 viewer URL 需要接入真正的 PDF 页面渲染器
- 复杂跨页表格的 row/column 坐标需要解析器提供稳定映射
- 浏览器复制权限和多设备跳转需要真实浏览器验收
