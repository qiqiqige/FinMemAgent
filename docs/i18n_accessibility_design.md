# EXP-025 多语言文案与无障碍键盘操作设计

## 背景

前端可见文案散落在 HTML 和 JavaScript，当前只覆盖中文。抽屉、引用芯片和上传控件缺少一致的键盘关闭、焦点回收和 reduced-motion 行为。

## 目标

- 建立可扩展的 `zh-CN`、`en-US` 文案字典，默认中文，切换不改变 API 或证据字段
- 为主要按钮、输入区、抽屉、引用表格提供可访问名称、键盘操作和焦点可见性
- Escape 关闭抽屉并将焦点返回触发按钮，Tab 不穿透遮罩
- 尊重 `prefers-reduced-motion`，不让动画成为完成任务的必要条件
- 静态 contract 可在无浏览器环境验证

## 契约

`I18nCatalog` 每个 key 在默认 locale 必须存在。用户可见文本通过 `t(key)` 或 `data-i18n` 获取，证据、doc_id、页码、evidence_id 等数据不得翻译。

交互组件必须提供 `aria-label` 或关联 label。drawer 具备 `role=dialog`、`aria-modal=true`、可见焦点样式和 Escape 处理。图片装饰使用空 alt，信息图片必须有描述。

## 验收指标

- `catalog_key_coverage_rate`
- `missing_aria_label_rate`
- `drawer_escape_close_rate`
- `focus_return_contract_rate`
- `reduced_motion_rule_rate`
- `locale_switch_smoke_rate`

未执行真实读屏软件和多浏览器兼容性测试时，相关线上指标保持 `null`。

## 回滚

保留中文静态文案作为默认 fallback，移除 i18n 脚本和键盘增强不会影响 chat、证据和 trace API。
