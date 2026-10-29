# ADR 0012: 保持架轴向几何合同与构建后硬门

- 状态：Accepted
- 日期：2026-09-05
- 决策者：COMSOL Agent V2 maintainers
- 替代：固定 `cage_width=16 mm` 和自动 assembly pair
- 被替代：无

## 上下文

轴承宽度和滚子长度参数化后，固定的 16 mm 保持架会在窄轴承中超出端面；当保持架和
兜孔同宽时，差集又会将保持架切成多个不连续扇区。Form Assembly 自动生成的 `ap*` pair 和
`dcnt*` 接触不在“两个全局滚道 pair”合同内，并引入了额外约束和求解路径依赖。

## 候选方案

1. 继续使用固定 16 mm，只在小尺寸案例特判：实现简单，但无法覆盖任意支持参数，且会污染
   Builder 分支。
2. 让 Solver Strategy 在非收敛后调整保持架：会改变求解结果，违反用户几何不可由求解修复篡改的边界。
3. 在轴承领域合同中显式建模轴向间隙，由 Builder 派生几何，并在 COMSOL 构建后硬审计实际拓扑。

## 决策

采用方案 3。`BearingSpec` 显式保存 `cage_to_ring_axial_clearance_mm` 和
`cage_pocket_axial_clearance_mm`。保持架宽度和兜孔长度由版本化几何策略确定性派生；
用户值无法保留正轴向间隙和连续端环时，Intake 只能给出修改建议并要求确认。

Form Assembly 关闭自动 pair，Builder 仅创建已声明的内/外滚道 pair。Builder 执行 handler 在进入
C 求解前检查实际 COMSOL 域数、保持架连通性、pair registry，以及系统接触 feature 是否绑定了合同外实体或 pair。这些规则
属于轴承领域 Builder/Auditor，不进入 Kernel、Runtime、Planner 或非收敛 Solver Strategy。

## 后果

- 轴承宽度、滚子长度和保持架间隙变化后，保持架仍在轴承内并保留连续端环。
- 不可满足的几何在 COMSOL 前尽早返回可解释的修改选项；真实构建结果仍有 fail-closed 硬门。
- Builder 和 Skill 分别升版到 `1.1.0`，旧 Builder checkpoint 不得与新几何复用。
- 旧的 COMSOL 成功证据不能替代新 Builder 的真实验收。

## 验证

- 单元测试覆盖多种轴承宽/滚子长组合、无法连通的保持架、自动 pair/`dcnt*` 拒绝和
  Intake 用户确认。
- 修改范围 Ruff 和完整非 COMSOL pytest 必须通过。
- 使用唯一模型名和隔离 artifact 目录运行必要的新鲜 A/B 几何验证，再执行该模型的目标求解与审计。
  首批模型范围按 [ADR 0016](0016-agent-framework-and-model-delivery-first.md) 跟踪，不要求先补齐历史方向矩阵。
