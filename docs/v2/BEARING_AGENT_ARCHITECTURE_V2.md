# Bearing Agent V2 目标架构

状态：**Normative / Target Architecture**

适用范围：`comsol_agent/v2/domains/bearing/` 及其与 V2 Kernel、Memory、Repair、COMSOL Runtime 的集成

兼容基线：复用当前圆柱滚子轴承 Builder 1.2、A–D Runtime、几何硬审计、逐载荷点执行、接触修复、Preview/Strict Auditor 和 Web/CLI 能力；版本以代码和扩展 manifest 为准。

## 1. 目标

Bearing Agent V2 必须从“固定圆柱滚子工作流”演进为“能够检索、选择、生成、验证、修复和积累经验的轴承领域 Agent”，同时不降低当前实现的确定性、安全性和真实 COMSOL 验收要求。

当前交付优先级是先用现有能力跑通本文件的最小完整框架，再通过相同 Agent 入口生成多组
不同几何模型，包含已有可复核案例。开发切片见 [ROADMAP.md](ROADMAP.md)，首批模型见
[MODEL_CASES.md](MODEL_CASES.md)。已有组件不等于生产链路已贯通，旧阶段关闭标签不再是集成前置条件。

目标架构固定为：

```mermaid
flowchart TD
    U["用户自然语言需求"] --> IR["BearingSpec / TopologyIntent"]
    IR --> T{"变更分类"}

    T -->|"仅载荷、材料、网格等参数"| REUSE["复用已验证模型、checkpoint 或代码资产"]
    T -->|"注册拓扑内的几何变化"| BUILDER["确定性 COMSOL Builder"]
    T -->|"全新或未注册拓扑"| GEN["LLM 生成局部 Builder / PatchSet"]

    IR --> RET["案例、资产与错误记忆检索"]
    RET --> REUSE
    RET --> BUILDER
    RET --> GEN

    REUSE --> STATIC["统一静态语义验证"]
    BUILDER --> STATIC
    GEN --> STATIC

    STATIC --> EXEC["COMSOL A–D 分阶段执行"]
    EXEC -->|"API、选择集或建模错误"| REPAIR["诊断并局部修复"]
    REPAIR --> STATIC

    EXEC -->|"A/B 建模通过"| SOLVE["初始化与逐载荷点延续"]
    SOLVE -->|"NON_CONVERGENCE"| PHYS["求解器与接触修复策略"]
    PHYS --> SOLVE

    SOLVE -->|"目标载荷收敛"| AUDIT["工程预览或严格物理审计"]
    AUDIT -->|"strict_verified 通过"| MEM["提交 VerifiedCase candidate"]
    AUDIT -->|"preview 通过"| OBSMEM["写入 Observation，不晋升可信案例"]
    AUDIT -->|"失败"| FAILMEM["写入 FailureCase / RepairOutcome"]

    MEM --> GOV["MemoryGovernance 审核与晋升"]
    FAILMEM --> RET
    GOV --> RET
```

## 2. 不可违反的架构规则

1. Kernel、Runtime 和通用 Planner 保持领域中立，不得硬编码轴承族、COMSOL 错误字符串或求解配方。
2. BearingSpec、变更分类、几何公式、Builder、Validator、Auditor 和 solver strategy 必须位于轴承领域扩展中。
3. 检索只提供上下文和候选，不能替代类型校验、权限校验、真实执行或物理审计。
4. 已支持拓扑优先使用参数补丁或确定性 Builder；LLM 不得为参数变化重写整个模型。
5. LLM 对新拓扑只能生成局部 Builder extension 或 PatchSet，不得直接获得任意 Python、Java、Shell 或 COMSOL 执行权限。
6. 每次修复必须声明适用错误、修改范围、预算、checkpoint、rollback 和 verifier。
7. 修复不得修改用户目标载荷、几何、材料、接触对、结果值或审计阈值，除非用户明确确认一份新的 BearingSpec。
8. COMSOL API 成功、几何建模成功、求解收敛、工程预览通过和严格物理审计通过是相互独立的状态。
9. `engineering_preview` 永远不能晋升 VerifiedCase；只有 `strict_verified` 可以进入可信记忆治理流程。
10. 所有模型、checkpoint、图、结果和记忆必须携带输入、Builder、扩展、COMSOL 和 schema 版本及 SHA-256 provenance。

## 3. 核心类型化合同

### 3.1 Requirement Contract

自然语言首先转换为：

- `BearingSpec`：已注册轴承族的完整参数；
- `TopologyIntent`：轴承族、载荷类型、维度、接触拓扑和用户尚未确认的假设；
- `ValueOrigin`：每个值标记 explicit、inherited、default 或 derived；
- `Clarification`：合同无法满足时返回错误码、建议修改和确认问题。

LLM 只负责解释用户意图。Pydantic 合同、几何合同和 Policy 决定规格是否可执行。

### 3.2 Change Contract

`BearingChangeSet` 必须将变化分类为：

- `parameter_only`：载荷、材料、网格、容差和其他不会改变拓扑的受控参数；
- `registered_geometry`：当前轴承族 Builder 支持的几何或重复实体变化；
- `new_topology`：没有相容 Builder 的轴承族、维度、接触或约束拓扑；
- `unsupported`：超出权限、物理能力或产品范围，必须停止并请求确认。

分类器输出事实，Planner 只能在允许的 route 中选择，不能覆盖分类结果。

### 3.3 Retrieval Contract

真实检索查询至少包含：

- topology signature 和 build signature；
- BearingSpec 参数与变化集；
- Builder、COMSOL、Agent 和 schema 版本；
- acceptance mode；
- 若发生失败，则包含错误类别、错误码、阶段和 fingerprint。

检索结果分为：

- `VerifiedCase`：只可作为复用候选；
- `RepairCase`：只可作为修复候选；
- `FailureCase`：用于风险提示和排除已知失败路径；
- `ApiRule` / `Observation`：只作为非权威上下文。

生产 Driver 不得使用固定 `_verified_context()` 代替真实 Retriever。

### 3.4 Route Contract

Route Resolver 必须通过 Registry snapshot 解析能力，不绑定具体实现类：

| Route | 前置条件 | 输出 |
|---|---|---|
| `reuse_verified_asset` | 版本和签名相容的 VerifiedCase 或 B checkpoint | 参数化执行路径 |
| `deterministic_builder` | Registry 中存在支持 TopologyIntent 的 Builder | 固定 Builder DAG |
| `generated_local_extension` | 无相容 Builder，用户允许新拓扑开发 | 隔离的 Builder/PatchSet candidate |
| `clarification` | 缺少关键参数或几何合同不可满足 | 确认问题，不调用 COMSOL |
| `unsupported` | 权限、物理能力或产品范围不允许 | 结构化终止状态 |

## 4. 三条建模路径

### 4.1 复用路径

复用对象可以是经过验证的 Builder 代码、configured B checkpoint 或模型资产，但不得复用旧结果冒充本次求解。复用必须通过：

1. topology/build compatibility；
2. Builder、COMSOL 和 schema 版本检查；
3. 当前用户输入重新绑定；
4. 静态验证；
5. 本次真实 C/D 执行和选定审计。

### 4.2 确定性 Builder 路径

当前 `bearing.cylindrical-roller.builder` 是首个正式轴承族能力，版本以 Registry 为准。新增轴承族必须独立提供：

- BearingSpec 子合同；
- topology matcher；
- Builder manifest；
- geometry hard gate；
- named selections 和 contact contract；
- continuation path；
- Auditor；
- 版本兼容与迁移规则。

删除或禁用一个轴承族插件，不得要求修改 Kernel 或其他轴承族注册表。

### 4.3 受控局部生成路径

新拓扑生成必须遵循：

1. LLM 生成局部 Builder extension 或 exact PatchSet；
2. 输出必须符合固定 schema，并声明目标文件、API surface、选择集和权限；
3. 禁止全仓重写、任意依赖安装和未经批准的外部执行；
4. 先通过 AST、manifest、COMSOL API allowlist、单位和静态语义验证；
5. 在隔离模型名和 artifact 目录中执行 A/B；
6. 通过几何硬审计并经用户确认拓扑假设后，才允许进入 C；
7. 只有严格审计通过后，生成的 Builder 才能进入可信扩展发布流程。

## 5. 统一静态语义验证

三条路径必须进入同一个 Static Gate。该 Gate 至少包含：

- schema、单位、范围和来源验证；
- topology/build signature 验证；
- manifest schema、依赖、冲突和权限验证；
- COMSOL API 和属性 allowlist 验证；
- 选择集、接触对、材料和边界条件声明完整性验证；
- 禁止残留基准模型固定坐标；
- 生成 PatchSet 的目标范围和 diff 验证；
- checkpoint 兼容性验证。

静态通过只表示“允许尝试运行”，不得表述为模型、求解或物理正确。

## 6. COMSOL A–D 执行合同

- A：输入、单位、几何关系和 topology contract；
- B：几何、选择、材料、物理、接触和网格，运行 geometry hard gate 并保存 configured checkpoint；
- C：初始化和逐载荷点延续，每点独立超时、状态、耗时和 checkpoint；
- D：目标步结果、dataset、solution number、原生图、solved MPH 和审计证据。

Runtime 只执行注册 handler 和通用生命周期，不理解轴承修复语义。

### 6.1 两类 checkpoint

- `transaction_checkpoint`：修复候选开始前的安全回滚点；
- `progress_checkpoint`：修复执行中已收敛且通过最小可信门的最新载荷点。

候选失败时必须恢复 transaction checkpoint。只有通过最小可信门的 progress checkpoint 才可晋升为下一候选的恢复起点，避免既回到头部重算，也避免传播假收敛状态。

## 7. 两条修复回路

### 7.1 建模与 API 修复

适用于 API、属性、选择集、Builder 和网格构建错误：

```text
Diagnosis → deterministic rule / RepairCase / local patch
          → Static Gate → A/B re-execution → verifier
```

修复必须是局部修改；不得用求解器参数掩盖几何或选择集错误。

### 7.2 求解器与接触修复

适用于 `NON_CONVERGENCE`：

```text
Diagnosis → manifest SolverStrategy → checkpoint
          → initialization / load refinement / solver adjustment
          → target solve → selected audit → commit or rollback
```

`bearing.contact-nonconvergence@1.0.0` 是兼容基线；`1.1.0` 在此基础上增加可信进度恢复、
显式收敛解初值继承与失败区间细分，仍通过 manifest Solver Strategy 注册。
后续策略选择应综合错误 fingerprint、当前载荷点和历史 RepairCase 成功率，而不是依赖 Kernel 中的条件分支。

## 8. 审计与记忆闭环

| 运行结果 | 允许写入 | 禁止行为 |
|---|---|---|
| Preview 通过 | Observation、artifact index、性能指标 | 晋升 VerifiedCase |
| Strict 通过 | VerifiedCase candidate | 绕过 MemoryGovernance 直接可信化 |
| 运行失败 | FailureCase、最后可信 checkpoint、复现命令 | 删除失败证据 |
| 修复严格验证成功 | RepairCase candidate 和 RepairOutcome | 将未复验策略标记为成功 |
| 修复失败 | RepairOutcome、fingerprint、rollback 状态 | 降低审计阈值后宣称成功 |

MemoryGovernance 是唯一晋升入口。检索采用相容性、来源、验证状态、时效和历史采用结果排序。

## 9. Manifest DAG 与职责边界

目标 Workflow 由 manifest DAG 声明：

```text
intake
→ retrieve
→ classify
→ resolve_route
→ static_validate
→ execute_A_B
→ solve_C
→ audit_D
→ memory_sink
```

节点只引用 capability，不引用具体 Python 类。现有 `BearingWorkflowTool` 在迁移期作为兼容适配器；其内部能力逐步移入 DAG 节点，但对外请求、Observation、artifact 和审计结果保持兼容。

职责固定如下：

- Kernel：通用状态、预算、取消、Trace 和 Agent loop；
- Planner：提出并引用 Registry 中的能力组合，不决定工程事实；
- Domain plugin：BearingSpec、分类、Builder、策略、Validator、Auditor；
- Runtime：隔离执行、阶段、超时、checkpoint 和 artifact；
- Repair：诊断、候选编排、验证、rollback 和预算；
- Memory：存储、检索、相容性、反馈和治理；
- Skill：描述工作流与用户交互，不授予权限。

## 10. 兼容迁移顺序

先交付最小完整框架，再逐步扩大模型范围：

1. 用真实 `HybridRetriever` 替换固定上下文，处理无命中和引用失效，保持 Planner 输出兼容。
2. 接入 preview Observation、FailureCase 和严格验证后的 VerifiedCase/RepairCase candidate sink。
3. 引入 Registry Route Resolver 和最小 manifest DAG，用适配器调用现有 Builder/Runtime/Repair/Auditor。
4. 从同一生产入口完成一个真实模型的需求→检索→路由→执行→审计→记忆反馈，避免只有独立组件演示。
5. 用该框架复现现有可复核工况，再交付至少三组不同几何配置；不同载荷方向不算不同几何模型。
6. 通过独立插件增加第二轴承族，最后再开放受控局部生成路径。

可信 transaction/progress checkpoint 已是现有 Runtime 合同，迁移时保持，不再列为尚待实现的步骤。
不要求补齐旧报告或先完成全方向矩阵，见 [ADR 0016](adr/0016-agent-framework-and-model-delivery-first.md)。
个案物理审计与严格记忆晋升门保持不变。
每一步都必须运行现有非 COMSOL 回归和相应真实 COMSOL gate。若新编排与旧行为不一致，以真实执行、审计合同和本文件的不变量为判定依据。

## 11. 目标架构验收标准

目标架构只有在以下条件全部满足时才算落地：

1. 同一 Kernel 无领域分支地执行至少两个轴承族；
2. 参数、注册几何和新拓扑分别进入三条不同路径；
3. 真实 Retriever 参与规划，并保留引用和采用反馈；
4. 新拓扑生成只产生局部受控扩展，经过 Static Gate 和用户确认；
5. API/建模错误与非收敛进入不同修复回路；
6. progress checkpoint 能跨修复候选复用且不会传播未验证状态；
7. strict 成功、preview 成功和失败分别进入正确的 memory sink；
8. 禁用任一 Builder、策略或轴承族不需要修改 Kernel、Runtime 或无关注册表；
9. 所有真实运行具有独立 artifact 目录、复现命令和完整 provenance；
10. 当前圆柱滚子轴承功能和验收证据无回退。
