# Bearing Agent V2 开发路线

## 1. 当前交付目标

尽快跑通用户原先规划的轴承 Agent 框架，再通过同一个 Agent 入口生成、求解并交付几组不同的轴承模型，包含已有可复核的案例。

框架顺序为：自然语言需求 → BearingSpec/TopologyIntent → 真实检索 → 变更分类/路由 → 静态验证 → COMSOL A–D → 分类修复 → 审计 → 记忆反馈。
目标架构见 [BEARING_AGENT_ARCHITECTURE_V2.md](BEARING_AGENT_ARCHITECTURE_V2.md)，实施决策见 [ADR 0016](adr/0016-agent-framework-and-model-delivery-first.md)。

不再以历史阶段标签、旧报告补齐或完整方向矩阵作为架构集成前置条件。每次模型交付仍须通过本次真实求解和所选审计。

## 2. 实现基线与实际缺口

| 能力 | 当前基础 | 本轮需要接通的部分 |
|---|---|---|
| Intake/Planner | 已有类型化规格、变更分类、固定能力绑定 | 保持真实自然语言入口到执行的连续链路 |
| 检索 | 生产入口已使用 HybridRetriever、引用复验、ContextPack | 增强案例积累和检索评估 |
| 执行与修复 | 已有圆柱滚子 Builder 1.2、A–D、进程 worker、可信进度与注册接触策略 | 用适配器复用，不重写现有求解能力 |
| 记忆 | Observation/FailureCase 已经治理写入 candidate | 扩充严格候选和修复案例证据 |
| 路由与工作流 | Registry delivery DAG 执行静态门和 A–D 适配节点 | 细分节点，增强恢复和新拓扑能力 |
| 模型交付 | 有可复核的独立真实案例 | 尚不能将独立求解脚本成功当作完整新框架已跑通 |
| 新轴承族 | 当前正式合同主要支持圆柱滚子轴承 | 先完成首批交付，再增加独立注册的第二轴承族 |

这里的“已有”是可复用实现，不等于目标架构的生产链路已经集成完成。
不使用旧测试数量、被删除的报告或历史通过状态推导当前完成度。

## 3. 实施顺序

### A. 跑通最小完整 Agent 链路（当前下一步）

按小提交顺序完成，但以同一条生产链路可运行为交付目标：

1. 在生产 Driver 中用真实 HybridRetriever 替换固定上下文；按规格、拓扑、版本、验收模式查询，空库也能继续确定性建模。
2. 接入最小记忆反馈：preview 写 Observation，失败写 FailureCase，严格通过才提交 VerifiedCase/RepairCase candidate；全部晋升经过 MemoryGovernance。
3. 接入最小 Route Resolver，通过 Registry snapshot 解析现有参数修改/确定性重建能力。
4. 用 manifest DAG 串接上述步骤，节点复用现有 Builder、Runtime、Repair、Auditor；允许保留 BearingWorkflowTool 作为适配器。
5. 从真实自然语言入口完成一个现有案例的新鲜 A–D 求解，交付数值、原生图、MPH 和可追踪 RunManifest。

完成判据：

- retrieval 事件对应真实查询，有引用/拒绝原因，不能只显示固定的“已检索”文本；
- 路由与 DAG 实际被执行，不能仅生成一份未参与运行的 manifest；
- 能找到需求、检索、路由、执行、审计及记忆写入之间的同次运行关联；
- 相关合同、集成和完整非 COMSOL 测试通过；
- 真实案例通过选定的工程预览审计，且不冒充 strict_verified。

每接通一个边界先做最小测试，不为文档整理或未影响求解的独立修改启动长 COMSOL 回归。
不等待向量服务、复杂重排、第二轴承族或新拓扑生成全部完善才交付这条链路。

### B. 通过同一框架交付首批模型

案例定义与当前可用记录见 [MODEL_CASES.md](MODEL_CASES.md) 和 [model_cases.json](model_cases.json)。

- 首先经完整 Agent 入口重新生成现有 10 滚子 -X/1 N、+Y/1 N 案例，证明接入无功能回退。
- 再生成 8 滚子小尺寸案例，并在当前 Builder 上重新求解；旧版本成功不能直接继承。
- 使用已注册 Builder 增加第三组几何配置，优先评估目录中的 12 滚子候选，必要参数由输入确认。
- 首批目标至少三组不同几何配置；同一几何的两个载荷方向算两个工况，不算两个不同几何模型。
- 每个模型分别交付规格、目标载荷、应力、位移、审计等级、原生图、solved MPH 和复现入口。
- 单个变体失败时保存 checkpoint、结构化原因与有限修复结果，不阻止其他已支持案例交付。
- 真实 COMSOL 案例默认串行、4 cores、每例独立总预算与逐载荷点超时。

完成判据是 Agent 实际交付这些模型，不是独立 Builder 脚本生成几何或复制历史结果。

### C. 扩展第二轴承族

在 A/B 的可交付链路上增加一个独立领域插件，包含规格、Builder、选择/接触合同、延续和审计。
选择对象以当前可复用实现、用户需要和实际求解成本为依据；未完成前不声称支持任意轴承类型。
第二轴承族至少有一个本次真实目标步交付，Kernel 不增加轴承族分支。

### D. 增强检索与受控新拓扑

积累案例后再优化语义向量、关联排序、采用反馈、失效重验和成本表现。
无相容 Builder 时才启用局部 Builder Extension/PatchSet，经过 schema、AST/API allowlist、
权限、隔离 A/B、几何硬门、拓扑假设确认、真实求解及审计。不能用自由生成代替现成确定性能力。

## 4. 变更与完成记录

2026-10-30：最小链路已通过生产自然语言入口交付 medium-10-pos-y，含真实记忆命中、
两个实际 Kernel DAG 节点、本次 A–D、原生图/solved MPH 和候选 Observation。
见 [交付记录](AGENT_DELIVERY_20261030.md) 与 [案例索引](model_cases.json)。
工程预览不等于严格验证；当前切片通过通用入口串行交付其他目录案例，显式共享记忆库并
保存逐例汇总，见 [多模型交付记录](MULTI_MODEL_DELIVERY_20261030.md)。本轮保持两节点 DAG，
暂不增加向量服务或新拓扑生成。

首批串行交付已完成：medium-10-neg-x、small-8-pos-y、用户确认的 baseline-12-candidate
均通过本次工程预览。前两例经既有有界非收敛修复；12 滚子首轮 TIMEOUT 保留失败证据，
确认终止后以既有显式初始化新跑成功，合计仍在单例预算内。共享记忆保留三条新候选
Observation 和一条 FailureCase，无 VerifiedCase 晋升。三组几何已具备可复核的完整框架结果。

每个提交只包含当前任务文件，保留工作区其他用户修改。实施时记录本次测试和真实运行状态，
不再把开发路线写成历史 artifact 路径与旧通过数量的汇编。

一个切片完成后更新实际集成状态、可复现入口、仍未支持的范围和下一切片。
证据被删除或版本不兼容时标记不可复核；不得继续用它晋升记忆或宣称当前物理支持。
工程预览与严格验证的边界见 [TEST_AND_ACCEPTANCE.md](TEST_AND_ACCEPTANCE.md)。

## 5. 部件模板与受控分段生成

2026-12-15 通过 [ADR 0018](adr/0018-component-references.md) 增加只读部件参考。
G0 接通 V2 Driver、证据过滤和 Planner 独立引用。已用历史真实部件证据和模拟响应验证
plan_only，不据此声明真实模型调用或新一轮整机通过。按 [开发手册](BEARING_SEED_DEVELOPMENT.md)
按 G1 需求覆盖、G2 只读源码、G3–G4 上下文与局部提案推进，G5 才评估隔离执行，G6–G8 验证物理、
修复与配对效果。整机收敛修复的实算步骤仍按 [不收敛复盘](CONVERGENCE_REVIEW_20261214.md) 执行。

G1 已接入需求覆盖门，完整规格继续沿用原路由，能力缺口和模式冲突在检索前阻断。
[G1.1](BEARING_SEED_G1_1_HANDOFF.md) 修正未映射片段对账、轴向力归属和显式容差读回。工程预览继续禁止晋升。
[G2](BEARING_SEED_G2_HANDOFF.md) 已交付六类分段合同及选择与接触的只读快照，基于真实资产复核上下游。
下一张卡为 [G3 分阶段参考与 Prompt](BEARING_SEED_DEVELOPMENT.md#g3--分阶段参考与-prompt)。
