# PR-024 多语言文案与无障碍键盘操作

## 背景

前端文案散落在静态 HTML 和脚本中，语言切换与键盘交互没有统一契约。

## 目标

- 增加 zh-CN 默认字典和 en-US 示例字典
- 提供 `t`、`setLocale`、`applyDataI18n` 接口以及语言选择器
- 保持稳定的 ARIA 名称、focus-visible 样式和 reduced-motion 规则

## 架构变化

- 新增 `frontend/i18n.js`，支持 locale fallback、变量替换和 `data-i18n`
- `frontend/index.html` 引入语言选择器和可翻译标记
- `frontend/styles.css` 增加语言控件、屏幕阅读器隐藏文本和 reduced-motion 规则
- `tests/test_frontend_contract.py` 增加语言字典和无障碍静态契约
- `experiments/EXP-025-i18n-accessibility` 提供静态 smoke

## 验证结果

- 前端契约测试 `11 passed`
- smoke 覆盖 catalog、ARIA、focus-visible、reduced-motion 和 locale switch
- 未执行真实浏览器、读屏软件或多设备矩阵，相关指标保持 `null`

## 回滚方式

移除 `i18n.js`、语言选择器和新增 CSS 即可恢复现有中文界面。API 与证据字段不受影响。

## 尚未解决的问题

- en-US 当前覆盖核心控件，完整业务文案需要后续补齐
- 真实读屏和浏览器键盘回归尚未执行
