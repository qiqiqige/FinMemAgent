# PDF/OCR/版面与复杂跨页表格解析设计

## 目标

为财报、研报、监管法规、保险条款和金融合同提供可审计的文档解析入口。解析结果必须同时保留原始字节哈希、页码、坐标、章节、表格结构、OCR 来源和跨页关系。摘要或推断内容不能覆盖原文证据。

本项只处理“从文档字节到结构化证据对象”的边界，不负责向量化、排序、答案生成或训练。线上入口使用 `backend/app/document` 契约。已有 `agent/preprocess/layout_pdf.py` 作为算法参考和基线对照，不直接作为服务插件运行。

## 现状与问题

- `backend/app/document/parser.py` 已支持纯文本、HTML、PyMuPDF 文本抽取和简单分隔符表格。
- `backend/app/document/models.py` 已有 `DocumentManifest`、`DocumentPage`、`TableBlock`、`DocumentChunk`，但缺少 OCR/版面来源、页级尺寸、旋转、块类型和跨页证据关系。
- `agent/preprocess/layout_pdf.py` 已包含坐标行合并、无框表格、双栏检测、多级表头和续表启发式，未与新的后端解析契约统一。
- 扫描 PDF、图片表格、合并单元格、表头/单位绑定和跨页表格稳定 ID 尚未形成可重复的端到端接口。

## 设计原则

1. **原文优先**：OCR 只增加候选文本并保存置信度，不能静默替换可复制的 PDF 文本。
2. **定位可回放**：每个 page、block、cell、chunk 都能通过 `doc_id + page + bbox` 回到原始文件。
3. **结构先于摘要**：表格按单元格和表头/单位绑定，导航摘要只能作为 metadata。
4. **确定性 ID**：同一文档字节和解析器版本生成稳定的 `page_id`、`block_id`、`table_id`、`evidence_id`。
5. **软失败**：单页 OCR 或单张表格失败时保留页面和 warning，不能丢弃整份文档。
6. **可替换适配器**：PyMuPDF 是默认无 OCR 适配器，OCR 适配器可接 Tesseract/rapidocr/docling，服务层不依赖某个厂商。

## 数据契约

### ParseConfig

- `parser_version`
- `enable_ocr`、`ocr_language`、`ocr_dpi`
- `enable_image_tables`
- `max_pages`、`max_table_cells`
- `merge_gap_pages`
- `min_ocr_confidence`

### DocumentPage 扩展字段

- `page_id`，稳定值 `sha1(doc_id|page|parser_version)`
- `width`、`height`、`rotation`
- `text_source`，枚举 `embedded_text|ocr|mixed|empty`
- `ocr_confidence`，页面加权均值，可为空
- `blocks`，每个 block 包含 `block_id`、`kind`、`text`、`bbox`、`source`、`confidence`
- `warnings`

### TableBlock 扩展字段

- `table_id`，跨页合并前后都稳定
- `page_spans`，页码和每页 bbox
- `header_rows`、`column_keys`
- `unit`、`currency`、`periods`
- `cells` 中保存 `row_id`、`column_key`、`bbox`、`source`、`confidence`、`is_continuation`
- `continuation_of` 和 `continuation_pages`
- `reconstruction_method`，例如 `vector_lines|text_grid|ocr_grid|hybrid`
- `quality_flags`，例如 `header_missing`、`unit_unbound`、`column_count_mismatch`

### Evidence provenance

每个输出 chunk 的 metadata 至少包含 `parser_version`、`source_type`、`page_id`、`bbox` 或 `cell_refs`、`table_id`、`content_hash`、`warnings`。`evidence_id` 必须能映射回一个或多个原子事实，不允许只保存模型摘要。

## 处理流程

1. **文件登记**
   - 读取字节、计算 SHA-256、推断媒体类型和版本。
   - 拒绝超出大小/页数上限的输入并返回结构化错误。
2. **页面探测**
   - 读取页尺寸、旋转、嵌入文本块和坐标。
   - 依据字符密度、文本块数量和图像面积判定 `embedded_text`、`mixed` 或 `empty`。
3. **OCR 适配**
   - 只对 `empty` 或低文本密度页面调用 OCR。
   - OCR 输出必须带 bbox、confidence、语言和引擎版本。
   - OCR 不可用时保留页面并写入 `ocr_unavailable` warning。
4. **版面归一化**
   - 去除重复页眉页脚、规范阅读顺序、识别双栏和章节。
   - 保留原始 block 坐标，禁止把坐标信息只写进字符串。
5. **表格重建**
   - 优先使用矢量线和文本坐标，退化到无框网格，再退化到 OCR 网格。
   - 识别多级表头、单位、币种、年度和合并单元格。
   - 对每个单元格生成原子引用，列数不一致时设置质量标记而不是静默补值。
6. **跨页合并**
   - 依据列数、表头相似度、单位、页边界几何和显式“续表”标记建立候选边。
   - 采用阈值和可解释原因合并，保留每个页 span 和原始 table id。
   - 合并失败时保留独立表并设置 `continuation_uncertain`。
7. **证据块生成**
   - 页面父块、坐标子块、表格原子块分别生成。
   - 表格 chunk 的 token 估算和 `fact_ids` 来自单元格，不能将整张表复制为一段摘要。
8. **质量审计**
   - 输出 warning、quality flags、页面覆盖率、表格完整率、OCR 页比例和压缩前后字符统计。

## 失败边界

- 输入为空、格式不支持、文件损坏时返回 `DocumentParseError`，不写入半成品。
- 单页 OCR 失败时页面 `text_source=empty`，保留页尺寸和错误 warning。
- 复杂表格无法确认列关系时保留原始 cell bbox，并标记 `column_count_mismatch`。
- 跨页合并置信不足时不得强行拼接，使用 `continuation_uncertain`。
- 任何 OCR/版面异常都必须进入 trace metadata，不能只打印日志。

## 工具权限与资源预算

解析 Agent 仅可调用文件读取、PDF 页面渲染、OCR、表格结构化工具，不可调用回答模型。默认单页渲染不超过 200 DPI，单页 OCR 超时 15 秒，整份文档默认 200 页上限。配置通过环境变量和 `ParseConfig` 控制，测试使用 fake OCR，不要求本地 GPU。

## 验收标准

### 功能

- 可解析包含可复制文字、扫描页、双栏、无框表格和跨页续表的 smoke PDF。
- 每个 page/block/table/cell 都有稳定 ID 和可用坐标。
- 表头、单位、年度绑定可从结构化字段读取。
- 跨页表格保留 page spans、continuation 关系和合并理由。
- OCR 不可用时能软失败并保留 warning。

### 质量指标

- `page_coverage == 1.0`，除非输入页超过配置上限。
- `locator_valid_rate == 1.0`，所有 emitted evidence 的页码和 bbox 合法。
- `table_structure_complete_rate`、`cross_page_merge_rate`、`ocr_fallback_rate` 进入实验报告。
- 不虚构真实准确率。无人工金标时只报告 smoke 结构指标。

### 工程

- 单元测试覆盖模型兼容、OCR fallback、bbox、表头/单位、跨页合并和坏 PDF。
- `experiments/EXP-007-document-layout` 提供 README、config、run.sh、固定 smoke fixture 和 JSON 结果。
- 失败样例必须保留输入哈希、warning 和可复现命令。
- 通过现有全量测试后才能申请 PR。

## 实施拆分

- Agent A 负责后端解析契约和适配器，文件范围为 `backend/app/document/layout_schema.py`、`backend/app/document/pdf_ingest.py`、`backend/app/document/ocr.py` 及必要的 `backend/app/document/__init__.py` 导出，不改测试和实验目录。
- Agent B 负责表格结构恢复和跨页合并，文件范围为 `backend/app/document/table_reconstruction.py`、`backend/app/document/cross_page_tables.py`，不得修改 Agent A 文件。
- Agent C 负责测试、smoke fixture、实验脚本、PR 文档和日报，不修改 `backend/app/document` 实现文件。

## 回滚

该项通过单独分支 `refactor/document-layout-pipeline` 交付。若结构恢复造成检索回归，只需回滚本分支或关闭新解析器开关，保留现有 `DocumentParser` 和 `agent/preprocess/layout_pdf.py` 基线。
