# V2 轴承领域插件

## 1. 边界与支持范围

M7 在 `comsol_agent/v2/domains/bearing/` 提供圆柱滚子轴承领域插件。Kernel、Runtime 和 Repair
包不导入该插件；能力由 10 个 manifest 经 Registry 动态发现、校验、启停和固定快照。

当前类型化范围是 3D 单列圆柱滚子轴承、Boolean 兜孔保持架、内外两组全局滚道接触、内孔径向
载荷和外圈支承。`BearingSpec` 显式保存尺寸、滚子数量、总径向游隙、兜孔径向/轴向间隙、保持架与轴承端面的轴向间隙、相位、方向、
载荷、网格、求解容差、schema 和 provenance。几何合同允许零游隙和已验证的正游隙配置；不把
静态相似或历史结果当作物理正确。

本次真实严格验收验证了 10 滚子、45/90 mm 内外径、20 mm 宽度、7.5×17 mm 滚子、1.5 mm
总径向游隙、0.3 mm 兜孔间隙、7.5° 相位、+X、1 N。四方向都可由确定性代码配置且不会触发
全量 LLM 重写；但 -X、±Y 尚未由本次 M7 gate 晋升为 verified 参数签名，必须继续经过真实
求解和相同严格审计。

## 2. 最小修改路由

`classify_changes()` 产生版本化 `BearingChangeSet`：

- 载荷、方向、网格和求解参数使用 `bearing.parameter-override`，恢复相容 B 检查点后只改类型化
  参数或对应物理/求解器节点；`solver_relative_tolerance` 映射为 COMSOL Stationary
  feature 的 `stol`，必须写入后读回，不冒充 model parameter；
- 尺寸、径向/兜孔游隙、滚子数量和相位会影响已构建几何、重复实体或选择定位，因此使用已注册
  `bearing.cylindrical-roller.builder` 确定性重建；
- 未知 family 或拓扑返回 `unsupported_topology`；
- 上述支持变更的 `requires_llm` 均为 false。

参数路径和重建路径都必须重新求解并运行严格物理审计。默认工程预览可按第 4 节的
近似应力门交付；参数覆盖不等于复用旧结果。

## 3. A–D Builder 与延续

- A：严格规格和几何关系，创建内外圈、滚子和保持架；
- B：命名选择、两组全局接触、材料/物理和局部网格，保存 configured checkpoint；
- C：按方向/相位生成动态载荷序列，分块继承收敛解并保留最近 B/收敛检查点；
- D：导出原生图、solved MPH 和审计 JSON。

Builder 的公开输入只有 `BearingSpec`。执行 handler 只能运行内部固定的、经过审查的 V1
确定性资产，不接受用户源代码，也不增加任意 Java/Python/Shell 工具。
内/外滚道、外圈支承、内孔和逐滚子接触选择框由 `BearingSpec` 中的半径、直径、宽度和
滚子长度动态计算；几何重建不得沿用基准模型的空间坐标。

### 3.1 保持架轴向几何合同

`BearingSpec@1.1` 不再使用受审阅资产中固定的 `cage_width=16 mm`。Builder 按
`bearing.cage-axial-layout@1.0.0` 确定性派生：

```text
cage_width = bearing_width - 2 * cage_to_ring_axial_clearance
cage_pocket_length = roller_length + 2 * cage_pocket_axial_clearance
```

默认每端保持架—轴承间隙为 `0.25 mm`，每端滚子—兜孔间隙为 `0.2 mm`。硬合同要求
保持架完全位于轴承轴向包络内，兜孔长于滚子，且两端至少各保留 `0.1 mm`
连续端环。无法同时满足时，Intake 返回 `clarification`、结构化错误码和可选参数修改，
必须经用户确认后重建；Builder 和求解修复均不得暗中更改用户几何。

Form Assembly 显式设置 `createpairs=false`，只允许 Builder 声明的
`cp_all_rollers_inner` 和 `cp_all_rollers_outer`。Builder 在 B 阶段保存 checkpoint 前运行
`bearing.geometry-built-hard-gate@1.0.0`，强制内外圈各一个域、保持架一个连通域、每个分割
滚子两个域、仅有两个声明 pair，且任何 `dcnt*` 系统接触节点都不得绑定实体或 pair。任一项失败必须在 C
求解前停止。由于 Builder 几何语义改变，Builder 版本升为 `1.1.0`，旧 B/C checkpoint
不与新版本兼容。旧 `BearingSpec@1.0` 可确定性迁移到 1.1 默认轴向策略，迁移来源写入
provenance；这不使旧 COMSOL checkpoint 恢复相容性。

2026-09-05 的全新 COMSOL 6.2 A/B 几何矩阵覆盖 8/10/12/16 滚子和多组宽度/间隙，
四例均通过上述硬门；紧凑证据见
[p0-bearing-geometry-builder-20260905.json](evidence/p0-bearing-geometry-builder-20260905.json)。该证据只证明 A/B
结构与网格构建，不声明 C 收敛或 D 物理通过。

延续路径显式区分两种 profile。`engineering_preview` 使用一个原生求解器序列和按目标载荷
缩放的稀疏点（启动点、1%、10%、100%），相对容差最多放宽到 `1e-2`，默认总预算
`5400 s`；其目标是得到本次真实目标步应力，而不是证明逐滚子力平衡。`strict_verified`
保留更密的方向感知延续、最多两个继承块和用户指定的严格容差。profile、实际容差和延续点
必须写入运行结果；预览失败后才允许回退严格路径，二者证据不得混写。

## 4. Auditor

当前 P0 状态（2026-10-29）：**complete，按用户修订的单方向工程预览标准验收**。
至少一个受支持方向完成真实目标径向载荷、A/B/C/D、既有个案审计及图/MPH 证据即可关闭；
Builder 1.2 的 -X/1 N 已满足。其余方向/尺寸回归不再阻断检索、记忆和 DAG 集成，
但不得声称它们均已验证；严格物理门和 VerifiedCase 晋升规则保持不变。
见 [ADR 0015](adr/0015-single-direction-p0-acceptance.md) 与
[单方向关闭索引](evidence/p0-single-direction-acceptance-20261029.json)。

以下为验收范围修订前的逐轮历史；其中的矩阵阻断/未完成表述不代表当前 P0 状态。

2026-10-29 的 P0 进度恢复加固增加事务/进度检查点语义。每个成功载荷点通过
`bearing.progress-trust@1.0.0` 校验实际 geometry/material/pair/载荷表达式指纹、
`solid.mises/1[Pa]`、`solid.disp/1[m]` 及对应 dataset/solution 后，才可作为下一
修复候选起点；恢复 C 时保留网格。进度不代表 engineering_preview 或 strict_verified。
小尺寸目标步和四方向矩阵仍待真实验收，P0 保持未完成。见
[ADR 0013](adr/0013-trusted-progress-and-repair-transactions.md)。
首轮新鲜诊断已证明候选 2 从候选 1 的 0.002 N 可信进度恢复并达到 0.004 N；
0.003 N 仍有非收敛，诊断按上限取消，未执行目标步 D。紧凑记录见
[p0-contact-progress-20261029.json](evidence/p0-contact-progress-20261029.json)。
随后全新小尺寸 +Y/0.2 N 在 1 次真实自动修复后完成 A–D 和工程预览门，约 629.29 s、
31 solves；最大应力 `424973.1103 Pa`、最大位移 `1.59147e-5 m`，数值/原生图共用
`v2_target_solution / solution 1`，solved MPH 与原生图哈希已核对。严格 Physics 未通过，
不晋升 VerifiedCase。P0 尚待中等规格四方向矩阵。
中等规格 +X/1 N 已完成本次 A–D 工程预览，约 1379.31 s、29 solves、1 次自动修复；
应力 `68763.2973 Pa`、位移 `3.40912e-8 m`，同解原生图与 MPH 哈希已复核。
同规格 -X/+Y/-Y 仍待验收，不能据 +X 结果扩大四方向已验证范围。

同规格 -X 已完成目标 1 N 数值求解，但 D 拒绝：位移约 `0.0113362 m`、
应力约 `528.50 Pa`。只读重载该解证实引导弹簧项为 `-0.999998899 N`，
外圈反力与逐滚子接触面应力传力积分均为零。接触选择虽非空，Builder 的
滚道 Box 位于 +X 轴，实际遗漏负 X 半侧：外滚道 destination 的 x 范围仅为
约 `[0, 0.0385] m`。显式初始化诊断也未消除此失效。
这是 Builder 接触面覆盖缺陷，不能由非收敛策略修改 pair 或降低审计阈值处理。
下一步修正完整滚道选择、补周向覆盖验收，并重新执行受影响的真实案例。
只读传力检查复用了已保存解，不是新的目标步求解；证据见上述 P0 JSON 索引。

Builder 1.2.0 已增加镜像 Box 并集，补全内外滚道及外圈支承；
built hard gate 1.1.0 新增完整圆柱侧面积和包围盒检查。版本升级隔离旧 checkpoint，
真实目标矩阵尚待重跑。见 [ADR 0014](adr/0014-complete-cylindrical-boundary-coverage.md)。

Builder 1.2 的新鲜 -X/1 N 已在 1 次自动修复后通过工程预览 D，29 solves、
约 2115.69 s；应力 `75192.6021 Pa`、位移 `4.98169e-8 m`。
同解原生图与 MPH 哈希已核验；只读对照的外圈 X 反力为 `0.999993680 N`，
内圈引导 X 项为 `-3.10913e-7 N`。不升级为 strict_verified；小尺寸及其余三个方向
仍须按 Builder 1.2 重新验收，P0 未完成。

隔离诊断可显式设置 `BearingWorkflowRequest.initialize_contact=true`
（回归脚本 `--initialize-contact`），默认关闭。它仅允许全新确定性重建，
拒绝 resume/参数修改，并要求调用者提供注册 Solver Strategy 的固定版本能力绑定。
初始化求解计入资源预算；不改变目标载荷和验收规则，也不把物理审计失败转换为
非收敛修复。旧 Builder 的 -X 诊断证明仅启用初始化仍不能弥补缺失接触面。

五类 Auditor 独立注册：

- Geometry：滚道/滚子/游隙闭合、环厚、周向不重叠、保持架轴向包络、兜孔空隙和端环连通性；
- Selection：所有载荷、支承、滚道、聚合滚子和逐滚子选择非空；
- Contact：两组全局 pair 的命名 source/destination 和实体非空；
- Physics：目标步、实际载荷、反力、外接触合力、稳定项、载荷区方向、有限应力/位移、原生图
  和 solved MPH。数值应力必须显式使用 `solid.mises/1[Pa]`，位移必须使用
  `solid.disp/1[m]`；报告保存 expression、unit、dataset、solution number 和 source。原生图必须绑定
  同一 dataset/solution/base expression，且其记录的 numerical maximum 与数值结果一致。
- Engineering Preview：目标步、`solid.mises/1[Pa]` 有限正值、版本化近似应力
  范围和相同 dataset/solution 的原生应力图。默认范围为 `1e3..1e9 Pa`，也可传入
  期望应力与相对容差。严格 Physics 失败在预览中保留为 warning。

严格物理阈值是版本化合同，修复路径不能暗中降低。预览通过始终为
`promotion_eligible=false`；COMSOL API 成功、solve 成功、preview 成功和 strict audit 成功
保持分离。见 [ADR 0011](adr/0011-layered-engineering-preview-and-strict-physical-acceptance.md)。

## 5. Skill、权限和证据

`bearing.cylindrical-roller.skill` 只描述规格解析、最小路由、A–D 顺序、失败停止和晋升门槛；它
不授予 COMSOL 权限。执行权限来自 MCP/manifest/Action/Policy 的交集。

真实 gate：

```bash
.venv/bin/python scripts/run_v2_bearing_gate.py --cores 1 --timeout-seconds 1200
```

每次运行创建唯一模型和证据目录，保存 configured/solved MPH、原生 PNG、严格摘要、checkpoint、
SHA-256 和 V2 四类审计结果。失败运行同样保留结构化证据，且不会晋升 verified memory。

2026-08-23 的重跑使用 `dset7` / solution 1 / `radial_load=1 N`，得到最大等效应力
`89433.33087249525 Pa` 和最大位移 `3.0172418316622154e-7 m`；原生图绑定同一解。
2026-08-22 报告中 `6.2959e-6 Pa` 的通用数值评估与原生图矛盾，已被标记为无效应力
证据，不再支持 M7 物理结论。
