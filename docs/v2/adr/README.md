# Architecture Decision Records

本目录记录 V2 中影响多个模块、难以无损回退或需要长期保持一致的架构决策。

## 使用规则

- 文件名格式：`NNNN-short-title.md`。
- 状态使用 `Proposed`、`Accepted`、`Superseded` 或 `Deprecated`。
- 一个 ADR 只处理一个核心决策。
- 已接受的 ADR 不直接改写结论；需要变更时新增 ADR，并在旧记录中标注替代关系。
- 实现代码和开发文档若与已接受 ADR 冲突，应先更新决策记录或明确说明例外。

## 索引

| 编号 | 决策 | 状态 |
| --- | --- | --- |
| [0001](0001-extension-first-agent-kernel.md) | 采用扩展优先的领域无关 Agent Kernel | Accepted |
| [0002](0002-extension-trust-lifecycle-and-resolution.md) | 扩展信任、生命周期与确定性解析策略 | Accepted |
| [0003](0003-workspace-sandbox-and-code-iteration-boundary.md) | 工作区、Shell 策略沙箱与代码迭代回滚边界 | Accepted |
| [0004](0004-memory-governance-persistence-and-retrieval.md) | 记忆治理、持久化与检索执行门禁 | Accepted |
| [0005](0005-comsol-runtime-worker-checkpoint-and-tool-boundary.md) | COMSOL 单客户端、Worker、检查点与工具权限边界 | Accepted |
| [0006](0006-diagnosis-bounded-repair-and-worker-execution.md) | 诊断、有限修复与同步 COMSOL handler 执行边界 | Accepted |
| [0007](0007-repair-contract-enforcement-and-recovery-failure.md) | 修复合同执行、验收治理与恢复二级故障 | Accepted |
| [0008](0008-controlled-model-gateway-and-llm-planning.md) | 受控 Model Gateway 与 LLM 解释/规划边界 | Accepted |
| [0009](0009-pinned-plan-execution-bridge.md) | 固定计划到 Kernel/Registry/Runtime 的执行桥 | Accepted |
| [0010](0010-durable-sessions-and-recyclable-comsol-worker.md) | 持久会话与可回收 COMSOL 子进程 Worker | Accepted |
| [0011](0011-layered-engineering-preview-and-strict-physical-acceptance.md) | 分层的工程预览与严格物理验收 | Accepted |
| [0012](0012-bearing-cage-axial-geometry-contract.md) | 保持架轴向几何合同与构建后硬门 | Accepted |
| [0013](0013-trusted-progress-and-repair-transactions.md) | 可信载荷进度与修复事务分离 | Accepted |
| [0014](0014-complete-cylindrical-boundary-coverage.md) | 完整圆柱接触与支承覆盖 | Accepted |
| [0015](0015-single-direction-p0-acceptance.md) | 历史阶段关闭规则 | Superseded by 0016 |
| [0016](0016-agent-framework-and-model-delivery-first.md) | 最小完整框架与多模型交付优先 | Accepted |
| [0017](0017-minimal-delivery-dag-and-feedback.md) | 最小交付 DAG 与运行反馈 | Accepted |
| [0018](0018-component-references.md) | 轴承部件基准作为独立只读规划参考 | Accepted |
| [0019](0019-bearing-requirement-coverage.md) | 轴承需求覆盖门 | Accepted |
| [0020](0020-bearing-explicit-tolerance.md) | 轴承需求对账与显式求解容差 | Accepted |

| [0021](0021-bearing-segment-source-context.md) | 轴承分段源码与动态导出复验 | Accepted |

## 新建模板

复制 [TEMPLATE.md](TEMPLATE.md)，补齐上下文、决策、后果和验证方式。决策内容应尽量可通过接口约束或测试验证，而不只表达偏好。
