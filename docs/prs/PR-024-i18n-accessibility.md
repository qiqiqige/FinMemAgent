# PR-024 多语言文案与无障碍键盘操作

## 背景

前端默认使用中文，文案没有统一 catalog。抽屉、引用和上传动作需要一致的键盘关闭、焦点可见性和 reduced-motion 行为。

## 目标

- 提供 `zh-CN` 默认 locale 和 `en-US` 扩展示例
- 统一 `t(key)` 与 `data-i18n` 文案入口
- 为 drawer、按钮、输入框、引用表格增加 aria 语义
- 用 Escape 关闭抽屉并回收焦点
- 尊重 `prefers-reduced-motion`

## 架构变化

- `frontend/i18n.js` 提供 locale catalog、默认语言和切换函数
- `frontend/index.html` 引入 i18n 脚本并补充 dialog/label 语义
- `frontend/app.js` 增加键盘关闭和焦点回收
- `frontend/styles.css` 增加 `:focus-visible` 和 reduced-motion 规则
- `experiments/EXP-025-i18n-accessibility` 提供静态 smoke

## 验证结果

实验结果记录 catalog 覆盖、aria 语义、Escape、焦点回收、reduced-motion 和 locale 切换指标。没有执行真实读屏软件、多浏览器矩阵、模型、远程 API 或 GPU 运行，准确率、QPS、P95 和 GPU 指标保持 `null`。

## 回滚方式

移除 i18n 脚本和键盘增强即可恢复中文静态文案。对话、引用、trace 和会话 API 不受影响。

## 尚未解决的问题

- 需要在 Chrome、Edge、Firefox 和至少一种读屏软件上做人工验收
- 现有历史文案仍可逐步迁移到 catalog
