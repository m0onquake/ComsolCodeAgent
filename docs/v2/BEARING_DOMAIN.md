# V2 轴承领域插件

## 1. 支持边界与当前目标

当前正式领域合同主要支持 3D 单列圆柱滚子轴承、Boolean 兜孔保持架、内外两组全局滚道接触、
内孔径向载荷和外圈支承。BearingSpec 显式保存几何、数量、游隙、相位、方向、载荷、网格、
求解容差、schema 和 provenance。当前 Builder 版本以 models.py 的 BUILDER_VERSION 为准，
本次文档核对为 1.2.0；不以旧报告推导全参数或全方向支持范围。

下一步通过目标 Agent 框架生成多个不同配置的模型，优先复用已通过的案例。
当前案例、原始证据和未验证候选见 [MODEL_CASES.md](MODEL_CASES.md)。
框架开发与模型交付顺序见 [ROADMAP.md](ROADMAP.md)，不再按历史阶段验收标签组织工作。

## 2. 最小修改路由

classify_changes() 产生版本化 BearingChangeSet：

- 载荷、方向、网格和求解参数走已注册 parameter override，恢复相容 configured checkpoint，
  仅修改类型化参数或相应物理/求解器节点；
- solver_relative_tolerance 映射到 COMSOL Stationary 的 stol，写入后读回，不伪装为 model parameter；
- 几何尺寸、游隙、滚子数量和相位影响实体与选择，走确定性 Builder 重建；
- 未注册 family/拓扑当前返回 unsupported，不能宣称已实现新轴承族；
- 已支持变更不触发全模型 LLM 重写。

目标 Route Resolver 通过固定 Registry snapshot 解析能力。
任何复用都必须校验输入、Builder/COMSOL/schema、模型内容哈希，再执行本次求解与选定审计。

## 3. A–D 建模与求解合同

- A：规格、单位和几何关系校验。
- B：创建内外圈、滚子、保持架、选择、材料、接触、载荷、支承与网格，通过构建后硬门。
- C：初始化与逐载荷点延续，记录状态、耗时、预算和可信进度。
- D：本次目标步数值、原生图、solved MPH 与审计报告。

Builder 只接受 BearingSpec，执行已审阅的本地资产，不提供任意 Python/Java/Shell 工具。
空间选择根据当前规格计算，不能残留基准模型的固定坐标。

### 3.1 保持架与接触覆盖

BearingSpec@1.1 按轴向合同确定性派生：

~~~text
cage_width = bearing_width - 2 * cage_to_ring_axial_clearance
cage_pocket_length = roller_length + 2 * cage_pocket_axial_clearance
~~~

默认每端保持架—轴承间隙 0.25 mm、每端滚子—兜孔间隙 0.2 mm。
保持架须在轴向包络内，兜孔长于滚子，两端至少各有 0.1 mm 连续端环。
冲突返回 clarification 和参数建议，需确认规格修改，不能暗中改几何。

Form Assembly 关闭自动 pairs，仅有声明的两组全局滚道 pair。
构建后硬门要求内外圈各一域、保持架单一连通域、各分割滚子两域，
没有绑定实体/pair 的自动 dcnt* 接触。

Builder 1.2 补全内外滚道和外圈支承的周向选择；面积和包围盒必须匹配完整圆柱侧面。
测量面积相对容差 0.1%、坐标绝对容差 1e-5 mm，失败或测量不可读均禁止进入 C。
几何变化导致的旧 checkpoint 不兼容，不能只改版本号恢复。
技术决策见 [ADR 0012](adr/0012-bearing-cage-axial-geometry-contract.md)、
[ADR 0014](adr/0014-complete-cylindrical-boundary-coverage.md)。

### 3.2 可信进度与修复

每个成功载荷点经 bearing.progress-trust 校验实际载荷、目标应力/位移有限、
几何/材料/pair/载荷表达式保护指纹、版本相容及持久化成功后，才晋升可信进度。
transaction checkpoint 用于候选回滚；progress checkpoint 可作为下一候选起点。
进度门不代表工程预览或严格审计已通过，见 [ADR 0013](adr/0013-trusted-progress-and-repair-transactions.md)。

非收敛修复由注册 Solver Strategy 执行，限定初始化、稳定化、延续、求解器、接触参数和网格范围。
不能修改用户目标载荷、几何、材料、pair、结果或审计阈值。
API、几何、网格、非收敛、超时和物理审计失败分开处理。

显式初始化 initialize_contact 默认关闭，只允许全新确定性建模且必须提供固定策略绑定；
拒绝 resume/参数覆盖。初始化求解计入预算，不能用该开关掩盖缺失几何或放宽审计。
是否默认启用及适用范围应根据本次真实案例决定并记录。

### 3.3 求解 profile

engineering_preview 使用目标缩放的稀疏延续，默认总预算 5400 s。仅自然语言预览在本轮未指定且无继承值时默认相对容差 0.01。strict_verified 沿用严格 profile 和规格默认值 0.001。
两种模式按最终规格执行，包括初始化和接触修复。记录具体点、容差读回、种子绑定和修复。
预览目标解必须有 `sol1/s1.stol` 读回证据，详见 [ADR 0020](adr/0020-bearing-explicit-tolerance.md)。
原生初值必须显式绑定 solution/seed，不能只靠 preusesol 声明继承。

## 4. Auditor 与结果等级

- Geometry：几何关系、保持架连通性、域数量、包络、兜孔和完整周向覆盖。
- Selection：载荷、支承、滚道、聚合与逐滚子选择非空且符合定位合同。
- Contact：显式 pair 身份、source/destination 与物理绑定正确。
- Physics：实际载荷、支承/接触传力、稳定项、方向和物理一致性。
- Engineering Preview：结构门、本次目标步、有限正应力、有限位移、同解原生图与 solved MPH。

应力使用 solid.mises/1[Pa]、位移使用 solid.disp/1[m]，保存 expression/unit/dataset/solution/source。
原生图与数值绑定相同解。默认工程预览近似应力范围为 1e3..1e9 Pa，
也可使用显式的期望应力与相对容差策略，策略及版本必须记录。
严格平衡在 preview 中只可按合同标 warning 或明确跳过，不能写成严格通过。

preview 始终 promotion_eligible=false；只有 strict_verified 成功可提交 VerifiedCase candidate，
之后仍经过 MemoryGovernance。详见 [ADR 0011](adr/0011-layered-engineering-preview-and-strict-physical-acceptance.md)。

## 5. 框架集成与多模型交付

通过适配器复用本页能力，接入真实检索、Route Resolver、manifest DAG 与分级记忆写入。
独立回归脚本可以验证组件，不能代替生产自然语言入口的完整链路。
先用现有圆柱滚子族交付不同几何配置，再新增第二轴承族；方向变化与轴承族泛化分别统计。

Skill 只描述工作流，不授权执行。每次运行使用唯一模型和隔离目录，默认串行、4 cores、
每例独立预算和逐点超时。结果与失败都保留版本、checkpoint、原生图/MPH 哈希和复现入口。
删除引用后不能继续把该案例当成 verified；重新使用时必须复验文件及版本。
