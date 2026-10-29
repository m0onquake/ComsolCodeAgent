# ADR 0015：P0 按单方向目标步验收关闭

- 日期：2026-10-29
- 状态：已接受
- 决策来源：用户明确要求“在一个方向上施加应力并通过验收即可标记p0完成”。
- 生效合同：`bearing.p0.single-direction@1.0.0`

## 决策

将 P0 的方向覆盖要求改为：至少一个受支持方向施加指定径向载荷，完成本次真实
COMSOL 目标步与 A/B/C/D，并通过既有 `engineering_preview` 个案验收，即可标记
P0 `complete`。工程表述为“施加载荷并计算应力”，不将应力值作为施加载荷替代。

仍需保留该通过案例的目标应力、有限位移、结构审计、同 dataset/solution 原生图、
solved MPH、版本及 SHA-256 证据。诊断取消、部分收敛和 mock 不算通过。
本次仅修改 P0 里程碑的覆盖范围，不修改 Builder、Solver Strategy、Runtime、
个案审计阈值或 `strict_verified`/MemoryGovernance 晋升门。

原“小尺寸 +Y/0.2 N 加中等规格四方向全部完成”不再是 P0 关闭及后续架构集成的
前置条件，改为独立的参数/方向覆盖回归。未验证方向不能被描述为已验证。
原要求与失败记录作为历史保留；本 ADR 及新版验收节覆盖历史中的强制矩阵措辞。

## 当前验收依据

Builder 1.2 的中等规格 -X/1 N 已通过 A–D 工程预览：29 solves、1 次真实自动修复，
目标应力 75192.60213494353 Pa，位移 4.981694840122855e-8 m。
同解 PNG/MPH 哈希已复核，补充支承 X 反力约 +0.999994 N。
因此按新合同将 P0 标记 `complete`。精确路径与哈希见
[单方向关闭索引](../evidence/p0-single-direction-acceptance-20261029.json)。

## 后续工作

解除 P0 对真实 HybridRetriever、记忆候选 sink、Route Resolver 和 manifest DAG
集成的前置阻塞，按目标架构顺序继续。其余方向与尺寸回归继续独立跟踪，
P0 关闭不等于 M9、整个 V2 目标、全参数覆盖或严格物理验收完成。
工程预览案例仍不得晋升 VerifiedCase/verified memory。
