# 轴承 Agent 的模板检索与分段建模设计

版本 1.1 · 2026-12-15 · 适用于 V2 轴承领域。设计依据见 [总体架构](ARCHITECTURE.md)、[轴承目标架构](BEARING_AGENT_ARCHITECTURE_V2.md)、[ADR 0018](adr/0018-component-references.md)。按 [开发手册](BEARING_SEED_DEVELOPMENT.md) 实施，每次只选一张任务卡。

## 1. 交付边界

| 能力 | 当前分支的状态 | 证明或后续任务 |
|---|---|---|
| 三个部件基准的溯源、物理校核、MPH 复读证据 | 已有历史实算，本次重新核对文件和测量值 | [数据手册](../../examples/bearing_seeds/README.md)、`python -m examples.bearing_seeds.verify` |
| 生产 Driver 按当前需求读取模板库并传入 Planner | 本次接通，真实文件和模拟模型响应已联测 | [生产入口测试](../../tests/test_v2_seed_context.py) |
| 通过独立检索接口查看源码、参数、完整检查 | 已有，供本地研发使用 | `python -m examples.bearing_seeds.library --context roller` |
| 明示物理条件、能力缺口和验收等级 | V2 Driver 在检索前执行 G1 本地覆盖门 | [ADR 0019](adr/0019-bearing-requirement-coverage.md) |
| 根据当前代码、上下游约束、模板生成局部修改 | G2 已交付选择与接触的只读源码上下文。Prompt 与局部提案由 G3、G4 承接 | [G2 交接](BEARING_SEED_G2_HANDOFF.md) |
| 验证生成代码并在 COMSOL 内执行、修复、回写 | 现有注册路径继续运行。生成候选需单独取得执行资格 | G5–G8 |
| 生成整机热固耦合、过盈配合或任意新轴承族 | 现有 BearingSpec 和 Builder 没有这些合同 | 独立能力注册及实算验收 |

当前生产规格仍为 3D 单列圆柱滚子轴承，径向载荷，Builder 1.2.0。`engineering_preview` 和 `strict_verified` 的语义保持不变。模板命中不改变支持范围、载荷、游隙、材料、求解策略、结果或晋升条件。旧 Web 兼容分支与直接调用独立脚本不会经过本次生产接入。

## 2. 已接通的数据流

~~~mermaid
flowchart TD
    A["V2 Web / CLI / 使用同一 Driver 的批量任务"] --> B["Intake 和本地 BearingSpec 校验"]
    B -->|Ready| C["BearingV2Driver"]
    B -->|缺参数或不支持| Z["澄清或停止"]
    C --> D["整机工作库 memory.json"]
    C --> E["只读部件库 seed_memory.json"]
    D --> F["整机拓扑、兼容性与引用过滤"]
    E --> G["选主题、核对版本及文件哈希"]
    F --> H["ContextPack"]
    G --> I["ComponentContext 最多两条"]
    H --> J["Planner 输出受限路由及两组引用"]
    I --> J
    J --> K["本地 ChangeSet、Registry 与权限复核"]
    K --> L["静态门和已有工作流"]
    L --> M["COMSOL、修复、审计和新运行证据"]
    M --> N["MemoryGovernance 运行反馈"]
    N --> D
~~~

### 2.1 两个检索池

| 维度 | 整机经验 | 部件基准 |
|---|---|---|
| 存储 | Driver 的 `memory_path` | 固定发布版 `examples/bearing_seeds/seed_memory.json` |
| 查询 | `retrieve_bearing_context` 用完整规格、变化集、版本及验收等级 | `component_context` 用当前原文、变更路由、部件主题及实际配置版本 |
| 硬过滤 | 当前整机拓扑和记忆治理合同 | `component.roller / ring / thermal` 分别查询，限定 candidate observation |
| 作用 | 可用整机经验由原策略决定 | 解释接口与校核方法，始终不可执行 |
| 引用 | 有可引用记录时仍须保留至少一个 `cited_context_ids` | `cited_component_ids` 可空，不得跨池替代 |
| 回写 | 保持原有 RetrievalEvaluator 和治理路径 | 仅记录引用，禁止写入该库或计入整机采用率 |

现有检索会按拓扑签名拒绝不兼容记录。若直接把二维局部接触合并到三维整机检索池，要么查不到，要么必须放松兼容规则。独立的部件查询允许规划器解释验证方法，同时保留整机硬过滤。部件结果不占用整机主案例或辅助案例位置。

### 2.2 来源、完整性和停用

- [种子服务](../../comsol_agent/v2/domains/bearing/seed_context.py) 只读受信任代码指定的根目录。默认从源代码检出目录寻找索引。构造 `BearingV2Driver(seed_root=None)` 可禁用。部署到独立目录时显式传入含 `examples/` 和 `reports/` 的绝对 Path。请求、用户文本和模型输出均不能指定路径。
- 读取小于等于 1,000,000 字节的索引，校验受信任发布摘要 `INDEX_SHA256` 后解析同一份字节。摘要绑定记录正文、来源、版本、检查结果和文件哈希。摘要用于识别指定版本，不替代对仓库来源的信任。新库须经审阅后更新固定摘要。
- 当前发布版每个主题仅接受一条。按主题切出内存快照，再用 `HybridRetriever` 与 `LocalMemoryReferences` 读取引用并计算 SHA-256。只读目标主题的证据，不按请求扫描整个目录。异步 Driver 将读取移到工作线程。每次查询都复查证据，后续优化不得以永久缓存绕过删除或损坏检查。
- 版本依现有合同匹配 COMSOL `==6.2.*`、Agent API `==2.0`。历史实算版本为 6.2.0.290。缺少任一版本也拒绝。只接受 `bearing-component-benchmark/1`、`component_benchmark`、全部物理与网格通过、不可晋升的记录。
- `memory_path` 不得指向种子索引。种子不进入反馈库、不参与自动修复选择、不赋予工具权限。缺证据时只移除受影响的参考，保留其余主题和正常的确定性规划。
- 当前版本依赖外部 MPH 包。仅克隆 Git 可读代码和索引、运行离线合同测试。恢复对应证据后才允许命中。见 [恢复方法](BEARING_SEED_DEVELOPMENT.md#1-环境准备与数据恢复)。

### 2.3 主题选择和预算

本版用小型词表做确定性主题选择，输入须先通过 BearingSpec。它不负责认定物理需求是否受支持。已有规格且变化非重建时直接跳过部件检索，包括参数补丁和 noop。新建和重建按下表顺序取最多两个显式主题，无匹配时可参考滚子局部接触。

| 主题 | 示例触发文本 | 传递的一个历史指标 | 禁止外推 |
|---|---|---|---|
| thermal | 导热、热流、thermal | `outer_heat_W`，1558.380 W | 运行温升、摩擦热源、润滑或热固耦合 |
| ring | 内压、配合压力、过盈、环向应力 | `inner_hoop_Pa`，约 68.641 MPa | 轴与内圈实际接触、真实过盈量、寿命 |
| roller | 接触、赫兹、Hertz | `Hertz_peak_Pa`，约 871.730 MPa | 整圈载荷分配、球接触及有限长端部峰值 |

Hertz 解析峰压以有限元反力作为输入，只能检查该载荷下的局部压力分布。内圈基准使用均匀内压，外圈基准使用定温和隔热端面。实际参数与公式见 [独立校核](../../examples/bearing_seeds/audit.py)。8 滚子失败实验未进入索引。整机请求命中 roller 仅代表有局部接触参考。

[G1.1](adr/0020-bearing-explicit-tolerance.md) 对照用户原文核销可解释的未映射片段，保留未知残余。
单列和标准交付可被识别。转速、寿命、摩擦力矩等新增要求缺少相应能力时停止。轴向力与径向力独立归属。
G1 在主题匹配前读取本轮原文和模型提案，区分热物理需求与部件参考意图。
`bearing-requirement-coverage/1` 记录原文跨度、单位、规范值、来源、目标字段、能力与判定。
明确的热固耦合、轴向或组合载荷、过盈、拓扑切换和缺少实际接触间隙能力的正径向游隙
在检索前阻断。歧义或预览与严格要求错配时澄清。支持按字段名列出的完整规格和已覆盖的
中英文表述，未知表述仍受本地词项和模型未映射条件回报的覆盖边界限制。

### 2.4 Prompt、执行计划和追踪

[Planner](../../comsol_agent/v2/domains/bearing/planner.py) 使用 `bearing.execution.planner@1.2.0` 和 `bearing-plan-draft@1.1`。Intake 不看种子，避免把示例值当作用户输入。Planner 接收两组带来源的不可信数据。

- `component_references_untrusted[]` 含 case、record_id、run_id、comsol_version、entry、summary、evidence、metric、measured、reference、relative_error 和权限标记。摘要每条至多 400 字符，数值有限，误差按比例保存。仅发送相对路径与来源，不发送 MPH、日志、整段代码或历史参数表。
- `cited_component_ids` 必须唯一，数量不超过本次条数，值在提供的 ID 集合内。Gateway 动态 schema 和本地集合检查共同验证。未引用参考可以正常规划。伪造引用、未注册能力或矛盾路由触发拒绝。旧模型省略该字段视为空数组，按 Prompt 摘要回放的旧记录需要重新采集。
- `BearingRouteResolver` 只依据本地规格和固定的 Registry 快照生成 Action。不得把候选 ID、示例数值、片段或建议注入 Action。熟悉的参数变更继续走参数路径，几何变更继续由已注册 Builder 重建。
- `retrieval` 事件增加 `components.{schema_version,index_sha256,requested,items,rejected,latency_ms}`。`plan` 事件区分两组引用。执行后 `trace_events[kind=retrieval]` 保存查询结果，`retrieval_outcome.cited_component_ids` 单列引用。原有 `data.adopted_ids` 仍只含整机引用。仅规划成功时查事件，执行前失败时查 `execution_manifest.json`。不要把“检索过”“引用过”“采用过”“实算通过”合并成一个成功指标。

## 3. 目标架构与分段代码生成

G2 已接入只读源码上下文。后续设计的开发顺序和每步停止条件见 [任务卡](BEARING_SEED_DEVELOPMENT.md)。沿用既有 Kernel、Gateway、Registry、Workspace、Repair 和 COMSOL Runtime，新增逻辑留在轴承领域服务。先实现只读提案和静态验证，执行路径独立注册。

~~~mermaid
flowchart LR
    A["需求覆盖与能力缺口"] --> B{"最小可行变更"}
    B -->|参数或已注册能力| C["已有补丁或 Builder"]
    B -->|已获准的局部缺口| D["选择单一分段"]
    D --> E["前置符号、当前源码、下游约束、部件参考"]
    E --> F["LLM 提交局部 PatchSet 提案"]
    F --> G["上下文哈希、语义、API 和权限检查"]
    G --> H["隔离副本 A/B 与人工审阅"]
    H --> I["受信任注册与固定版本"]
    C --> J["C 目标步与 D 验收"]
    I --> J
    J --> K["结果索引、失败复盘或严格候选"]
~~~

### 3.1 输入合同与上下文

| 建议合同 | 必备字段 | 本地校验 |
|---|---|---|
| `RequirementCoverage` | 原文跨度、值、单位、来源、对应规格字段、能力、未覆盖要求 | 每个物理约束可定位。互斥或未承载时明确澄清或停止 |
| `SegmentSpec` | 分段 ID、目标文件与符号、依赖、提供与消费的标签、允许编辑范围、关联验证器 | 只能从审阅的注册定义选择，拒绝循环依赖、缺失符号和范围扩张 |
| `SegmentContext` | 规格哈希、源码基线哈希、上游导出表、当前函数、下游接口、最多两条已验证引用、最近结构化失败、预算 | 重新解析工作副本；版本或基线变化则废弃旧上下文 |
| `SegmentProposal` | 分段 ID、基线哈希、精确替换、引用 ID、假设、风险和建议验证项 | 复用 PatchSet。缺失前提返回 needs_input，不允许提交 shell、执行状态或降低门槛 |
| `SegmentReceipt` | 输入摘要、前后哈希、实际改动、批准的能力、Observation、检查点与回滚状态 | 必须来自执行器与审计器。生成模型不能填写运行事实 |

上下文拼装顺序为不可删减的约束与用户显式值 → 当前代码中的可用符号和依赖 → 下游使用位置与必须保持的接口 → 当前目标片段 → 带来源的相关模板 → 最近一次同类失败。超预算先删除次要参考和冗余说明，必须保留的部分仍超限就停止并缩小分段。输入中的模板代码按文本处理，禁止按检索路径 import 或执行。

G2 通过 `SegmentContextReader` 返回冻结的 `SegmentSourceSnapshot`。快照分层定位宿主
Python、已校验资产原文以及 COMSOL 运行时证据缺口。它记录规格、源码、上下游和注册摘要。
选择与接触分段的有效接口由 AST 事实及摘要绑定的 Builder 变换规则共同确认。源码漂移、权限拒绝
或缺失可信动态定义均返回不可继续的诊断。复用快照前调用 `check_current` 重读工作区。
只读入口不授予写入权限。兼容策略见 [ADR 0021](adr/0021-bearing-segment-source-context.md)。

### 3.2 分段边界与依赖

| 分段 | 上游输入 | 输出及下游必须保留的约束 |
|---|---|---|
| 参数和单位 | 确认规格、显式公差、方向和目标 | 参数 ID、单位、表达式、派生公式。由程序维护，禁止 LLM 偷换用户输入 |
| 几何与装配 | 尺寸、游隙、滚子数、相位 | 实体、装配、域数量、轴向包络。保持架和滚道完整性可测 |
| 选择与接触 | 上游实体、命名选择、接触方向 | 选择维度、面积、全周覆盖、pair 源目标和物理绑定 |
| 材料与边界 | 域、支承面、加载面、材料版本 | 单位、受力方向、实际表达式、约束与稳定项 |
| 网格与研究 | 接触面、特征尺寸、材料和目标载荷 | 网格质量、分辨率、求解器节点、初值绑定和延续步骤 |
| 后处理 | 当前目标解、dataset、solnum、表达式 | 同解数值、原生图、力与热流、模型及复读证据。审计阈值独立维护 |

例如局部修改接触选择时，给生成器看几何步骤导出的边界集合、当前选择函数、后续 pair 和 Auditor 消费的名称，再附 roller 的选择与接触经验。禁止把二维半域的边界编号、单位长度线载荷或驱动位移复制进三维整圈。几何发生变化时下游选择、接触、网格与旧解全部重新验证。单纯载荷变化不调用这个生成器。

### 3.3 两类修复与治理

| 失效点 | 允许动作 | 禁止捷径 |
|---|---|---|
| API、标签、选择、几何或网格 | 对应分段的注册规则或局部补丁，在副本复验 A/B | 通过调低目标载荷掩盖几何错误 |
| 非线性接触不收敛 | 经注册 Solver Strategy 检查初值、接触状态和步长，限制次数与总耗时 | 直接修改几何、归零游隙、改目标或把部分步作为最终解 |
| D 阶段不平衡、错误解、图和数值不一致 | 保存证据，指向对应物理或数据集问题，复验所需上游阶段 | 修改验收阈值、替换历史图或提升候选状态 |
| 超时、取消或回滚失败 | 确认进程终止和模型状态，隔离不确定资源 | 向死亡 worker 继续发请求或无限重跑 |

每次自动修复都要声明 scope、尝试和时间预算、transaction checkpoint、验证器、回滚与同错停止条件。可信 progress 只供恢复，不等同交付。预览和失败仍走候选池；严格成功只获得申请资格。真正晋升依 [记忆治理](MEMORY_AND_RAG.md) 与 [严格验收](TEST_AND_ACCEPTANCE.md)。

## 4. 衡量改进

同一个冻结需求集分别启用和禁用参考，记录请求版本、模型来源、token、命中、引用、路由、修改范围、首轮 A/B、目标步、物理审计、修复次数和耗时。比较时使用相同初始记忆、输入、Builder、COMSOL 版本和预算。结果按任务配对并保留失败分母。重点检查错误拓扑复用、错误引用、伪造成功、越权写入和门槛降低，任意一项出现即阻止发布。仅规划测试不能证明收敛率提高。
