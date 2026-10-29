# Agent 当前交付状态

本页用于追踪当前框架与模型交付，不再汇编旧版本测试数量、历史成功率、旧磁盘状态或已删除报告。
总体开发顺序见 [ROADMAP.md](ROADMAP.md)，验证规则见 [TEST_AND_ACCEPTANCE.md](TEST_AND_ACCEPTANCE.md)。

## 当前基础

已有圆柱滚子 Builder、A–D Runtime、checkpoint/有界修复、Preview/Strict 审计和生产入口基础。
已有组件和独立真实求解不等于检索、动态路由、manifest DAG 与记忆反馈已经贯通。

## 当前待交付

1. 真实 HybridRetriever 接入生产 Driver，替换固定上下文。
2. 记忆结果写入、Registry Route Resolver 与 manifest DAG 形成同一可运行链路。
3. 通过该链路重新生成已有成功模型，再交付其他不同几何配置。
4. 后续增加第二个轴承族，而不修改 Kernel 的领域逻辑。

## 可复核案例

只使用 [MODEL_CASES.md](MODEL_CASES.md) 中仍存在、哈希可复验的记录。
这些记录证明相应规格/版本的独立模型工程预览，不证明新的完整 Agent 集成已经完成。
文件被清理后立即按目录规则标记 unavailable，不能用本页文字继续宣称可复核。

## 更新方式

实现完成后追加当前版本、运行入口、模型规格、检索/路由/DAG/记忆关联、测试结果与未解决项。
每项以当前文件和实际运行验证，不沿用旧里程碑的 complete 或固定测试数量。
发布与回滚约束见 [M9_RELEASE_MIGRATION_ROLLBACK.md](M9_RELEASE_MIGRATION_ROLLBACK.md)。
