# ADR 0016：框架贯通与多模型交付优先

- 状态：Accepted
- 决策来源：用户要求清理过时开发证据和阶段验收叙述，尽快跑通原规划的 Agent，并生成包含已有成功案例在内的不同轴承模型。
- 替代：[ADR 0015](0015-single-direction-p0-acceptance.md) 的阶段关闭规则和前置条件。

## 决策

以用户原规划的框架为目标：需求 → 真实检索 → 分类/路由 → 静态验证 → COMSOL 分阶段执行
→ API/建模修复或求解器修复 → 选定审计 → 分级记忆反馈。
现有 Builder、Runtime、Repair、Auditor 经适配器复用，Kernel 保持领域中立。

先接通一条能从真实需求运行到模型交付和记忆反馈的最小完整生产链路；
真实 HybridRetriever、最小 memory sink、Registry 路由与 manifest DAG 按小提交完成。
不要求所有模块增强、新轴承族或全方向矩阵全部完成才提供首个可运行 Agent。

之后经相同入口交付至少三组不同几何配置，优先复现已有可复核的工况，
再扩展第二轴承族与受控局部生成。方向变化不计为新的几何模型或轴承族。

## 文档与证据

现行开发文档不再保留旧阶段验收表达、旧测试计数、过期磁盘状态或已删除报告的成功率汇编。
原始历史可由 Git 追溯；旧 ADR 链接保留替代关系。没有删除或伪造原始仿真结果，
也不修改运行时仍可能引用的历史资产。

有效案例收敛到 [MODEL_CASES.md](../MODEL_CASES.md) 和 [model_cases.json](../model_cases.json)；
必须注明规格、Builder 版本、真实结果等级、文件与哈希，以及是否经过当前完整框架。
证据缺失为 unavailable，不能靠摘要恢复可信状态或晋升记忆。

## 不变的边界

- 每次交付仍要本次真实目标步、结构审计、正确的数据集/解、原生图与 solved MPH。
- preview 不是 strict_verified，MemoryGovernance 晋升门不变。
- 修复有范围、预算、checkpoint、rollback 和 verifier，不改用户规格或审计阈值。
- 新拓扑只产生受控局部扩展；权限、静态门、隔离构建与必要确认仍适用。
- 不绕过 Registry/Kernel，独立脚本成功不等于目标 Agent 已集成完成。
- 保护用户未提交修改，文档整理不运行无关长 COMSOL 求解。

## 验证

文档修改检查本地链接、JSON schema/规格兼容、引用存在性、结果及 artifact 哈希与 diff 格式。
实现按 [ROADMAP.md](../ROADMAP.md) 和 [TEST_AND_ACCEPTANCE.md](../TEST_AND_ACCEPTANCE.md)
运行相关测试及必要的新鲜真实案例，不沿用旧测试计数声明完成。
