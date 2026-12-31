# PR-006 PDF/OCR/版面与复杂跨页表格解析

## 背景

原后端文档解析只覆盖可复制文本和简单分隔符表格，扫描 PDF、坐标定位、OCR 失败边界和复杂跨页表格没有统一契约。财报问答若无法回到页码、坐标和单元格，后续检索与引用审计都不可靠。

## 目标

实现独立的布局解析入口，保留文档哈希、页面尺寸、block/cell bbox、OCR 来源与置信度、表头/单位/年度字段和跨页合并理由。旧 `DocumentParser` 与 `agent/preprocess/layout_pdf.py` 仍保留作为兼容基线，新增入口默认不改变旧 API 行为。

## 架构变化

- `backend/app/document/layout_schema.py` 提供 `LayoutDocument`、`LayoutPage`、`LayoutBlock`、`LayoutParseConfig`、OCR 与表格 span 契约。
- `backend/app/document/pdf_ingest.py` 提供 PyMuPDF PDF bytes/path 解析、稳定 page_id、嵌入文本/空页判定和可选 OCR fallback。
- `backend/app/document/ocr.py` 提供 OCR adapter protocol、callable adapter 和不可用适配器，异常写入 warning 而不是丢页。
- `backend/app/document/table_reconstruction.py` 提供坐标行分组、多级表头、单位/年度推断、原子 cell bbox 和稳定 table_id。
- `backend/app/document/cross_page_tables.py` 提供可解释的跨页候选评分、续表合并和 `continuation_uncertain` 质量标记。
- `experiments/EXP-007-document-layout` 提供合成 smoke fixture、运行脚本和 JSON 报告。

## 个人贡献

由 root 完成顶层设计、任务拆分、子 Agent 产物验收和缺失核心模块补齐。三个子 Agent 因服务额度限制中断，表格/跨页、测试/实验的已落盘产物被复用并修复，核心 layout/OCR/PDF 模块由 root 按设计实现。

## 实验配置与结果

- 配置：`experiments/EXP-007-document-layout/config.yaml`
- 命令：`python experiments/EXP-007-document-layout/run.py`
- 数据：合成三页 fixture，包含嵌入文字页、OCR 资格空页和续表页。
- 结果：`page_coverage=1.0`、`locator_valid_rate=1.0`、`table_structure_complete_rate=1.0`、`cross_page_merge_rate=1.0`、`ocr_fallback_rate=0.3333`。
- `accuracy`、`qps`、`gpu_deployment` 保持 `null`，没有把结构 smoke 当成生产指标。

## 测试结果

- 目标测试：`5 passed`。
- 文档基线回归：`1 passed`。
- 全量：`conda run -n pytorch python -m pytest -q` 得到 `323 passed, 13 skipped, 4 warnings`。
- `compileall` 和 `git diff --check` 通过。

## Token 变化

本项不调用回答模型，不报告 token 降幅。OCR/布局输出保留原文证据和坐标，后续压缩器再负责预算筛选。

## 失败样例

- OCR adapter 未配置：页面保留，写入 `ocr_unavailable:adapter_not_configured`。
- OCR adapter 抛异常：页面保留，写入 `ocr_failed:<Exception>`。
- 跨页证据分数不足：不强行合并，保留独立表并写入 `continuation_uncertain`。
- 损坏或空 PDF：抛出 `DocumentParseError`，不写半成品。

## 回滚方式

关闭新布局入口或回滚本分支即可，旧 `DocumentParser` 和旧预处理基线不受影响。

## 尚未解决的问题

- OCR 引擎尚未绑定真实 Tesseract/RapidOCR 服务，当前使用 adapter 契约和 fake smoke。
- 图片表格检测仍需接入真实渲染/OCR 识别器，当前结构恢复接受坐标 span/grid 输入。
- 尚无真实人工标注 PDF，因此没有生产级表格完整率或 OCR 准确率。
- 新布局入口尚未替换现有上传 API 的默认解析器，需在后续 API 版本中灰度接入。
