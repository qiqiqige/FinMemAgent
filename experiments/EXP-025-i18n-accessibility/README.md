# EXP-025 多语言文案与无障碍键盘操作

本实验使用静态源码检查验证中文默认文案、英文 locale 样例、键盘关闭抽屉、焦点回收、可见焦点和 reduced-motion 规则。

```bash
python experiments/EXP-025-i18n-accessibility/run.py
```

测试不启动浏览器、不调用模型和远程 API。读屏软件兼容性、多浏览器行为和真实 locale 切换体验需要后续人工验收。
