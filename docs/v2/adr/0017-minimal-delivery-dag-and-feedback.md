# ADR 0017：最小交付 DAG 与运行反馈

- 状态：Accepted
- 日期：2026-10-30
- 依据：[ADR 0016](0016-agent-framework-and-model-delivery-first.md)

Registry 注册 delivery path，声明静态门和既有 A–D workflow 两个节点；Planner 从 path 的
capability 顺序构造 Kernel Plan，静态门失败时停止后续执行。领域适配器复用初始化、修复与审计。
需求、检索、分类、执行与记忆反馈通过 turn/trace ID 关联，Kernel 保持领域中立。

MemoryType 兼容增加 observation 和 failure_case，structured 使用既有字典合同。
反馈通过 MemoryGovernance ingest/nominate，停留 candidate，预览和失败均不可执行。
严格完整审计可构造 typed VerifiedCase candidate，后续晋升仍须满足既有治理证据。
自动晋升保持关闭，不降低严格门槛。

记忆引用指向写反馈前的不可变 execution_manifest，最终 run_manifest 独立记录写入结果，
避免哈希循环。写入失败可观察并保留原始求解错误；采用反馈经 RetrievalEvaluator 回写。

验证包括空库、引用损坏、预览不可执行、记忆写入失败、DAG 静态失败停止及生产自然语言
入口新鲜 COMSOL。后续继续细分 A–D 节点和恢复能力，第二轴承族与新拓扑生成不在本次范围。
