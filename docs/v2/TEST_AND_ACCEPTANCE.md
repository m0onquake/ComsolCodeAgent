# Agent 框架与模型交付验证

## 1. 验证目标

当前开发目标是跑通 [目标框架](BEARING_AGENT_ARCHITECTURE_V2.md)，并通过同一个 Agent 入口交付
[案例目录](MODEL_CASES.md) 中的多个轴承模型。本文件只定义现行验证规则，不记录旧阶段关闭标准、
历史测试数量或无法复核的报告。实施顺序见 [ROADMAP.md](ROADMAP.md)。

分开报告四类结果：代码合同通过、Agent 链路通过、单个模型工程预览通过、严格物理验证通过。
任意一类不能替代另一类，历史 artifact 不能冒充本次执行。

## 2. 最小完整框架验证

### 2.1 需求与执行权限

- 自然语言解析为 BearingSpec/TopologyIntent，保留显式、继承、默认和派生值来源。
- 缺参数、几何冲突或未支持拓扑返回 clarification/unsupported，不伪造可执行规格。
- Action 固定 Registry snapshot 中的 ID/version/kind/capability，执行前再次校验。
- Kernel 与通用 Runtime 保持领域中立；Skill、检索文本和模型输出均不授予执行权限。

### 2.2 真实检索接入

- 生产入口实际调用 HybridRetriever，查询包含规格、变更集、拓扑、版本和验收模式。
- 先校验来源、状态、引用是否可读取以及兼容性，再排序；记录命中、拒绝与采用反馈。
- 缺失 artifact 不得通过引用复验，不能因为 JSON 声明 verified 就复用为可信案例。
- 空库或没有相容案例时返回空 ContextPack，已有确定性 Builder 仍可继续。
- 不把固定 _verified_context()、伪造 record id 或固定 retrieve 事件当成检索成功。

### 2.3 路由与 manifest DAG

- Route Resolver 解析已注册能力；参数变化采用相容参数路径，几何变化采用确定性重建。
- DAG 节点声明前置条件、输入输出、预算、rollback 和后置门，节点引用 capability。
- 实际 RunManifest 有节点执行记录；只有一份未执行的 DAG 文件不算集成完成。
- 旧 BearingWorkflowTool 可以作为兼容适配器，必须复用既有模型、修复和审计能力。
- 覆盖无命中、相容复用、确定性重建、无权限/不支持、禁用扩展及失败停止。
- 未注册拓扑只能经受控候选路径处理，不能获得任意代码执行权限。

### 2.4 记忆反馈

- preview 成功写 Observation/结果索引；失败写 FailureCase，保留结构化错误、最后可信点和复现入口。
- 严格成功提交 VerifiedCase candidate；复验成功的修复按合同提交 RepairCase candidate。
- MemoryGovernance 是晋升入口；preview、未经复验候选及引用已删除的记录不得进入 verified memory。
- 新写入记录可在后续查询中找到，且有输入、版本、来源、运行关联及采用反馈。
- 写入失败需可观察，不覆盖更早的模型运行错误，也不能伪装为已写入。

## 3. 单个模型交付规则

### 3.1 A/B 建模

严格校验规格、单位和几何关系；成功建立几何、材料、选择集、接触、边界条件与网格。
检查域数量、保持架连通性、轴向包络、兜孔、完整滚道/外支承周向覆盖及显式接触 pair。
选择非空不等于覆盖完整。无法读取几何测量时失败关闭，不进入 C 求解。

### 3.2 C 求解与恢复

- 达到用户指定的实际目标载荷；每点记录状态、耗时、独立超时及持久 checkpoint。
- transaction checkpoint、可信 progress checkpoint 和最后尝试点必须分开。
- 只有收敛、实际载荷正确、应力/位移有限、保护输入不变且版本相容的已保存进度可复用。
- 显式绑定初值与所选 solution，不能只假设 preusesol 自动继承了上一步。
- API、几何、网格、非收敛、超时与物理审计失败分开分类。
- 修复通过注册策略执行，有预算、修改范围、verifier 和 rollback，不改用户规格或阈值。
- 硬终止后不再向已死亡 worker 发清理 RPC；下一次受控运行使用新 worker。
- 未确认终止时隔离资源，不并行启动同一模型或把取消声明为求解成功。

### 3.3 D 工程预览交付

默认模型演示采用 engineering_preview，必须同时满足：

- 本次真实 COMSOL 目标步完成，A/B 结构审计通过；
- [G1.1](adr/0020-bearing-explicit-tolerance.md) 要求规格、延续和修复容差一致，目标解求解后读回 `sol1/s1.stol`，预览审计拒绝缺失或漂移的绑定。变更该策略后独立打开交付 MPH 复核容差、载荷和同解结果；
- 目标应力使用 solid.mises/1[Pa]，有限且为正，并满足版本化近似应力范围；
- 位移使用 solid.disp/1[m]，有限；记录单位和数据来源；
- 数值、COMSOL 原生应力图绑定同一 dataset/solution；
- solved MPH、审计 JSON、规格和 artifact 索引存在，SHA-256、Builder/COMSOL/schema 版本完整；
- 严格物理项以真实状态或“后处理跳过”记录，不能把缺失检查写成已通过；
- preview 永远保持 promotion_eligible=false。

默认近似应力范围、实际容差与具体审计合同见 [BEARING_DOMAIN.md](BEARING_DOMAIN.md)。
严格平衡在 preview 中可作为 warning 或明确标注为跳过，不阻断此级交付。
只有静态检查、几何、部分载荷点、历史图或历史 MPH 均不算本次模型交付。

### 3.4 严格验证与可信记忆

strict_verified 在工程预览要求之外，还要求实际载荷、支承反力、内外接触传力、
稳定项、方向与物理一致性等版本化严格门全部通过。
只有通过严格审计且 provenance/引用有效的记录才能进入 VerifiedCase 晋升治理。
单个模型通过不扩大到其他尺寸、方向、载荷、Builder 版本或轴承族。

### 3.5 批量模型的计数

首批按 [ROADMAP.md](ROADMAP.md) 交付至少三组不同几何配置，同时复现已有成功工况。
同一几何仅改变载荷方向属于多个工况，不能充当多个不同几何模型。
相同 Agent 入口须真实串起需求、检索、路由、DAG、求解、审计和记忆写入；
独立 solver 脚本通过只可作为组件基线。
每例分别报告通过/失败，不用成功案例替代未运行案例。

## 4. 代码与集成测试

使用仓库虚拟环境，先最小相关集合，再在实现切片完成前运行完整套件：

~~~bash
.venv/bin/python -m pytest tests/test_v2_memory.py tests/test_v2_plan_execution.py tests/test_v2_bearing_domain.py -q
.venv/bin/python -m pytest tests/test_core.py -q
.venv/bin/python -m pytest tests/test_bearing_domain.py -q
.venv/bin/python -m pytest tests/test_web.py -q
.venv/bin/python -m pytest -q
.venv/bin/ruff check <本次修改的文件或目录>
git diff --check
~~~

普通测试使用 fake/replay 验证合同，不冒充真实仿真。
文档单独修改只需链接、格式和引用核对，不运行无关长求解。
外部 LLM 与真实 COMSOL 是显式运行的独立 gate，记录实际 usage/耗时，不能推测调用成功。
旧测试数量或历史“complete”标签不代替当前测试结果。

## 5. 真实运行与证据保留

默认 4 cores，每例总预算 5400 s，并设置独立逐载荷点超时；不得通过无限延时或重试伪装稳定。
使用唯一 session/model/run ID 和隔离 artifact 目录，默认串行执行长求解。
成功和失败均保存结构化结果，失败也记录 error code、最后可信 checkpoint 与复现命令。

执行前重检案例目录的来源、版本和文件哈希。删掉的报告应标记 unavailable，不用旧摘要恢复已验证状态。
模型资产可以复用，但新任务必须重新绑定规格、执行相应阶段和审计。
Git 提交保持小范围；大型 MPH/PNG 不混入架构提交。清理证据按明确保留策略处理，
引用失效必须同步索引和记忆状态。

## 6. 实现切片的完成条件

- 本切片声明的链路实际接通，没有用固定上下文或未执行 DAG 代替实现；
- 相关合同、失败路径、完整非 COMSOL 套件及修改范围 Ruff 通过；
- 涉及模型执行的切片具备本次真实目标步和选定审计证据；
- 需要运行的 gate 未执行或环境不可用时，明确写为未验证，不声明该能力完成；
- 结果与记忆等级一致，文档和当前案例目录已更新；
- 不覆盖用户已有改动，不混入无关文件；
- 后续扩展范围与尚未支持的情况可见。

不要求补齐已删除的历史报告或重跑所有方向后才继续集成；也不能为了交付速度取消当前模型审计。

## 7. 部件参考接入门

按 [G0](BEARING_SEED_DEVELOPMENT.md#2-当前切片-g0-如何验收) 同时检查本地数据核验和
Driver 实际送入 Planner 的字段。覆盖索引与 artifact 损坏、缺版本、禁用、只改载荷、
引用串池与空库。仅有合成数据测试通过时单独标明真实证据未复验。组件引用不得改变
Action、整机采用率、D 阶段或记忆晋升。


## G2 只读分段验收

- 先运行 `tests/test_v2_bearing_segments.py` 与 `tests/test_v2_code_tools.py`。覆盖合同图、AST 位置、
  导出、维度、pair 方向、绑定、消费接口、失效、权限和零副作用。
- 以 `python -m comsol_agent.v2.domains.bearing.segments --rollers 8` 读取真实仓库。
  必须产生可追溯的 `ready=true` 快照并单列运行时未知项。试验或工作区变动导致可信映射失效时，
  输出结构化诊断并停止。复用时重新读取受控源码。
- 复验需求覆盖、显式容差、参数路由、全量离线测试和种子校验。G2 命令不需要模型 API、
  COMSOL 或目标源码写权限。运行时与物理门仍依对应任务卡。见 [G2 交接](BEARING_SEED_G2_HANDOFF.md)。
