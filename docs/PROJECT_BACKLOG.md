# FinGraph Insight 后续待完成清单

这份清单是项目的持续工作边界。每一项工作必须先补充顶层设计、输入输出契约、验收标准和回滚方式，再进入实现。完成后更新状态、提交 SHA、实验结果和已知限制。

## 当前已完成

- [x] 原 FinMemAgent 历史保留在唯一主仓库
- [x] Agent manifest、类型化 handoff 和 LangGraph 协调层
- [x] 父子分块、表格块、父块回填、上下文压缩和证据预算
- [x] PostgreSQL checkpoint、Redis cache、Qdrant 持久化
- [x] Phoenix/Langfuse OTLP exporter 接口
- [x] Transformers Qwen3-0.6B 本地服务和 OpenAI-compatible endpoint
- [x] FastAPI chat、文档上传、trace、模型健康和 Agent invoke API
- [x] EXP-005 PEFT/TRL LoRA tool-policy smoke
- [x] Docker Desktop WSL 数据迁移到 E 盘
- [x] 前端基础上传、chat、引用和服务健康链路

## P0 前端产品重构

- [x] 以 `docs/frontend_product_redesign.md` 为唯一顶层设计重写首屏和会话流程
- [x] 单列对话主布局，文档作为上下文，trace 改为审计抽屉
- [x] 空状态增加任务场景卡、示例问题、换一批和示例财报
- [x] 输入区增加智能调度下拉、附件入口、停止和重试状态
- [x] 执行计划内嵌回答流，支持规划、检索、表格分析、验证和澄清状态
- [x] 引用芯片跳转到证据抽屉，展示页码、表格和原文
- [x] 前端显式状态机覆盖离线、降级、澄清和失败恢复
- [x] 移动端和窄屏验收，消除横向滚动
- [x] 前端契约测试和静态可回放 smoke

## P1 数据和检索深度

- [x] PDF OCR、版面坐标、图片表格和复杂跨页表格解析（EXP-007：布局契约、OCR soft-failure、坐标证据、表格重建和跨页合并已实现）
- [x] embedding 模型、Qdrant collection 生命周期和增量索引（EXP-008：provider 指纹、manifest、幂等增量 upsert/delete/reconcile/health 已实现）
- [x] BM25、向量和结构化字段的混合检索调优（EXP-009：三通道契约、RRF 融合、过滤、去重、多样性和向量回退已实现）
- [x] 实体、公司、年度、产品和文档版本隔离（EXP-010：scope 契约、规范化、过滤守卫、澄清和父块/表格隔离已实现）
- [x] 选项级检索的召回回归集和跨文档压力测试（EXP-011：独立 option query、coverage、shared evidence、scope/fallback trace 和跨文档 smoke 已实现）

## P1 评测和训练

- [x] 人工复核集和审计标注流程（EXP-006 已提供审计记录契约和人工复核字段）
- [x] 弱标签、训练金标、版本总分锚点分层管理（EXP-006 已隔离四类 record_kind）
- [x] 引用定位、事实覆盖、单位一致、unsupported claim 和延迟评测（EXP-006 已提供无金标质量聚合器）
- [x] 真实轨迹上的工具选择 SFT（EXP-012：轨迹 schema、证据门、JSONL 动作数据集、LoRA dry-run 配置和 shadow evaluator 已实现）
- [x] DPO/KTO 偏好训练和 shadow mode（EXP-013：偏好契约、chosen/rejected 证据门、DPO/KTO JSONL、policy registry 和离线 shadow 已实现）
- [x] 离线 GRPO，奖励函数必须经过证据质量门（EXP-014：group 对齐、evidence hard gate、可解释 reward、advantage smoke、registry 和 replay 已实现）
- [x] 策略版本、数据版本、奖励版本和 adapter registry（EXP-015：artifact fingerprint、bundle 兼容检查、active pointer、rollback 和 replay 已实现）

## P1 生产工程

- [x] 用户认证、workspace 隔离、文档权限和审计日志（EXP-016：Principal、workspace ACL、dev/OIDC token boundary、FastAPI dependency 和 append-only audit log 已实现）
- [x] Secret Manager、API 限流、请求取消和超时治理（EXP-017：SecretProvider/redaction、token bucket、RequestContext、deadline、timeout/retry 已实现）
- [x] PostgreSQL migration、备份、恢复和数据删除策略（EXP-018：migration planner、backup/restore preflight、tombstone、retention、legal hold 和 workspace isolation 已实现）
- [x] Qdrant/Redis/PostgreSQL 生产连接池和故障注入测试（EXP-019：bounded pool、租约、health、fail mode、FaultInjector 和 redaction 已实现）
- [x] Phoenix/Langfuse 生产认证、采样和告警（EXP-020：生产配置、secret ref、redaction、tail sampling、bounded queue、error buffer 和 alert dedup 已实现）
- [x] CI、镜像发布、staging、远程 API 配置和回滚脚本（EXP-021：发布契约、不可变镜像校验、staging 配置脱敏、健康门、GHCR workflow、dry-run pointer rollback 已实现）

## P2 体验和交付

- [x] 会话历史、搜索、导出和失败样例回放（EXP-022：JSONL session store、搜索、workspace 隔离、JSON/Markdown 导出、失败 dry-run replay 和前端历史抽屉已实现）
- [x] 表格单元格高亮、引用复制和页码跳转（EXP-023：EvidenceLocator、文档范围校验、表格单元格高亮、引用复制、safe page jump 和证据 endpoint 已实现）
- [x] 解析进度、索引进度和模型服务状态解释（EXP-024：ProgressSnapshot/Store、上传阶段写入、progress/retry API、模型健康 explanation 和前端轮询已实现）
- [x] 多语言文案和无障碍键盘操作（EXP-025：zh-CN/en-US catalog、locale selector、dialog semantics、Escape/Tab focus trap、focus return 和 reduced-motion 已实现）
- [ ] 产品级演示数据和可复现验收脚本

## 不跑偏规则

- [ ] 没有设计文档和验收标准的功能不进入主线
- [ ] 没有真实数据的训练只允许标记为 smoke 或 dry-run
- [ ] 不报告未测得的准确率、QPS、P95 或 GPU 部署结果
- [ ] 主线只合并稳定能力，实验必须独立目录和结果文件
- [ ] 每次工作结束更新本清单、日报和 PR 描述

