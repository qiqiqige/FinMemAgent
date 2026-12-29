# FinMemAgent 上游仓库清单

- 仓库地址：`https://github.com/qiqiqige/FinMemAgent`
- 当前主仓库路径：项目根目录
- 当前基线：`90437b158f064851ec1ff5a8fb312e33072ff424`
- 运行时策略：原仓库代码保留在 `agent/`，新运行时在 `backend/app/`，两者共享同一 Git 历史和 `origin` 远程

## 审计边界

`backend/app/integrations/finmemagent_bridge.py` 只读取 Git commit、关键源码存在性和索引路径，并生成 dry-run 迁移计划。它不会导入或执行旧 `PipelineService`。这样可以保留赛事基线的可追溯性，同时让新的 Agent 协调、文档解析、检索和压缩模块拥有独立接口。

## 同步和分支

```bash
git fetch origin
git checkout main
git pull --ff-only
```

功能开发在短生命周期分支完成。当前开发分支为 `refactor/native-agent-runtime`，未执行 force push 或自动推送。
