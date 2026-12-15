# Bearing COMSOL Agent V2 · G2 交接

起始分支为 `codex/bearing-seed-context`，基线为 `7d20585`。起始暂存区和跟踪工作树无修改，
已有未跟踪的报告、脚本和图片保留。G2 交付六类分段、单一只读研究入口与真实资产分析。
Prompt、模板裁剪、局部提案、补丁、隔离执行和实算列入后续任务，见 [开发手册](BEARING_SEED_DEVELOPMENT.md)。
G1.1 的实时求解结果未用于本次静态能力验收。

## 合同与调用

`SegmentSpec` 1.0 描述分段职责、目标路径和符号、上游输入、输出、可研究的局部符号、
保护约束、验证器、来源和兼容版本。`SegmentSourceSnapshot` 保留冻结的合同、规格摘要、
拓扑签名和滚子数、源码及区域摘要、有效选择/接触对/耦合接口、上下游表及摘要、
注册摘要、诊断和未解析依赖。`ready` 表示可为后续上下文提供静态事实。
兼容性审阅规则见 [ADR 0021](adr/0021-bearing-segment-source-context.md)。

~~~python
from comsol_agent.v2.domains.bearing.models import BearingSpec
from comsol_agent.v2.domains.bearing.segments import SegmentContextReader
from comsol_agent.v2.tools.workspace import Workspace

spec = BearingSpec(roller_count=8)
reader = SegmentContextReader(Workspace("."))
snapshot = reader.analyze("selection_contact", spec)
issues = reader.check_current(snapshot, spec)
~~~

`check_current` 重新读取实际源码，返回失效原因。空诊断表示重读得到相同的可用快照。
`is_current` 提供同一检查的布尔接口。调用方只以 ID 选择分段。Workspace 和注册表由可信宿主持有。

~~~mermaid
flowchart LR
    S[BearingSpec] --> P[参数与单位]
    P --> G[几何与装配]
    G --> C[选择与接触]
    P --> B[材料与边界]
    C --> B
    C --> M[网格与研究]
    B --> M
    C --> R[后处理]
    M --> R
~~~

## 真实源码证据

~~~bash
.venv/bin/python -m comsol_agent.v2.domains.bearing.segments --rollers 8
~~~

本次输出 `ready=true`，无未解析的静态依赖。宿主目标为
[全周选择补全函数](../../comsol_agent/v2/domains/bearing/builder.py#L404)（404–440 行），同时保留
`_specialize_reviewed_selection_boxes`（330–401 行）的必要片段。AST 另定位
`deterministic_model_code`（79–294 行），仅返回其来源元数据。受信任的 `reviewed_asset_code`
解压并校验固定摘要。只返回已解码资产的选择与 pair（163–341 行）以及 Contact 特征（377–386 行）。
这些区间使用资产自身行号。有效接口另外反映 Builder 变换，包括去掉 pair 派生选择的冗余编辑。

- **上游**　20 个几何选择。内外环边界来自 `inner_ring` / `outer_ring` 的 `selresult`
  设置（资产 40、57 行）。保持架导出 2D 边界和 3D 域，滚子分区按规格展开
  `geom1_roller_partition_1_dom` 至 `geom1_roller_partition_8_dom` 和对应的 `_bnd`。
  实体位于 `comp1/geom1` 装配。Builder 禁用自动装配接触对。
- **当前分段**　67 个命名选择及 17 个耦合算子。`sel_roller_8_body` 是实体维度 3 的 Union，
  读取 `geom1_roller_partition_8_dom`。维度 2 的 `sel_inner_raceway_contact` 取
  `box_inner_raceway_circumference` 与 `geom1_inner_ring_bnd` 的交集。
  外滚道与外支承使用相同的全周策略，三处均从有效接口指出宿主补全规则的来源。
- **下游**　71 条接口消费记录，其中 contact 2、物理 13、网格 4、后处理 10、审计 42。
  网格的 `size_inner_raceway` 读取 `sel_inner_raceway_contact`（资产 414 行）。
  固定支承读取 `sel_outer_support_surface`（346 行），边界载荷读取
  `sel_inner_bore_load_surface`（350 行）。滚子探针读取 `maxop_roller_8`（463 行）。
  `BearingSelectionAuditor.audit`、`BearingContactAuditor.audit`、几何硬门和预览运行采集器
  均带各自的消费位置。
- **保护**　保留几何实体、滚子编号、选择标签及维度、全周覆盖、pair 方向和 `solid` 绑定。
  保留规格、载荷、显式求解容差、原始资产与所有验收阈值。实际实体 ID、数量、面积、接触间隙、
  法向和网格质量均待 COMSOL 确认。此静态快照未实测上述运行时语义。

| pair | source（滚子） | destination（滚道） | 特征绑定位置 |
|---|---|---|---|
| `cp_all_rollers_inner` | `sel_all_roller_inner_contacts`（335 行） | `sel_inner_raceway_contact`（336 行） | `solid/contact_all_rollers_inner`（380 行） |
| `cp_all_rollers_outer` | `sel_all_roller_outer_contacts`（340 行） | `sel_outer_raceway_contact`（341 行） | `solid/contact_all_rollers_outer`（385 行） |

| 快照项 | 实际值 |
|---|---|
| 规格 / Builder / 审阅规则 | `1.1 / 1.2.0 / selection-contact-source-review/1.0` |
| 原始资产 SHA-256 | `3f8e0d241a4e078f365c90497e6dc3db9be0e78be909b036bfafee684b572062` |
| 目标函数 SHA-256 | `eb99b276c04f7d4ca3ad8be6bed4693016404ddd5195c68930226d0449d00b9c` |
| 规格 SHA-256 | `298a2fe6cea3ec72d137018782eb5307e522addb5b504a089261499af41ff53e` |
| 上游 SHA-256 | `d7731cb55f69e8ae5dd2d0c08e52ac7de8bbe596eb936b7bd47d6ab6eadcb485` |
| 消费者 SHA-256 | `ab0a8b304b698d60c20989b206d6c779106c239fac728361933857f070951647` |
| 注册 SHA-256 | `634c9c90341904a1d27f2c45d40d4156a0744dda8d45efe983dfa6d902abc2d1` |

## 验收矩阵

引入实现前执行 `.venv/bin/python -m pytest tests/test_v2_bearing_segments.py -q`。
首轮收集以退出码 2 结束，原因是 `ModuleNotFoundError`，当时尚无 `segments` 服务。

| ID | 结果与观测 |
|---|---|
| P01 | 通过。六分段主图及输入边验证。 |
| P02 | 通过。目标符号和起止行可定位。 |
| P03 | 通过。几何导出、网格、审计和探针引用带来源。 |
| P04 | 通过。域维度 3，接触面维度 2，两对方向与绑定符合源代码。 |
| P05 | 通过。重复分析等值，重新读源验证。 |
| P06 | 通过。真实资产 8 和 12 滚子分析。 |
| P07 | 通过。末个滚子存在，越界滚子无导出。 |
| P08 | 通过。无无关宿主类或打包载荷。未授权请求零读取。 |
| N01 | 通过。缺少上游时报 `missing_dependency`。 |
| N02 | 通过。重复分段和提供者分别报错。 |
| N03 | 通过。反向引入网格依赖触发循环。 |
| N04 | 通过。重命名目标时报 `target_symbol_missing`。 |
| N05 | 通过。审计消费者引用变化阻止复用。 |
| N06 | 通过。相同目标的工作区字节变化后拒绝旧快照。 |
| N07 | 通过。几何导出引用或资产字节的改动阻断。 |
| N08 | 通过。仅改变规格容差也使快照失效。 |
| N09 | 通过。合同版本漂移和兼容版本不匹配均被识别。 |
| N10 | 通过。注册路径穿越在读取前被拒绝。 |
| N11 | 通过。目标符号链接越界报 `symlink_rejected`。 |
| N12 | 通过。未注册文件、未注册 ID 和未开放的已注册分段均零读取。 |
| N13 | 通过。未审阅的动态滚子范围变化触发 `source_review_mismatch`。 |
| N14 | 通过。坏语法报 `invalid_python`，无片段。 |
| N15 | 通过。含写入指令的 Python 和注释仅作 AST 解析，标记文件未创建。 |
| S01 | 通过。正常和失败时，受控文件逐字节相同，Patch 路径设失败哨兵。 |
| S02 | 通过。Gateway 与建模代码生成入口设失败哨兵。 |
| S03 | 通过。Runtime 启动、执行和 Builder 执行入口设失败哨兵。 |
| S04 | 通过。既有参数覆盖集成测试设置分段调用哨兵，仍只构建一次并复用检查点。 |
| S05 | 通过。压缩资产与索引字节相同，发布的三项证据重新校验。 |
| S06 | 通过。需求覆盖、显式容差保护和完整离线回归通过。 |

## 离线验证及运行边界

| 命令或检查 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_v2_bearing_segments.py -q` | 24 通过 |
| `.venv/bin/python -m pytest tests/test_v2_code_tools.py -q` | 14 通过 |
| 任务卡指定的需求覆盖、领域、种子上下文、种子、检索、Gateway、计划执行、扩展八个测试文件 | 182 通过 |
| `.venv/bin/python -m pytest -q` | 567 通过，1 条 Starlette 测试客户端弃用警告 |
| `.venv/bin/python -m examples.bearing_seeds.verify` | ring、roller、thermal 三项通过，只读参考 |
| `.venv/bin/ruff check`（本次五个 Python 文件） | 通过 |
| 文档相对链接、Markdown 围栏与 diff 空白检查 | 通过 |

真实外部模型调用、COMSOL 启动和求解、目标建模源码写入均为 0。真实运行门按任务范围未运行。
新增入口的读操作经 Workspace，资产读取经校验解压。正反例给 Gateway、Builder、
Runtime 和 Patch 路径安置失败哨兵，比较读前读后字节。Git 核查原 Builder、审计、求解策略、
资产和模板均无差异。既有测试的模型/Runtime 替身及模板历史证据只用于各自的离线检查。

## 回退与 G3 接续

回退时停用 `SegmentContextReader` 调用方，或在保留用户改动的前提下 revert 此独立 G2 提交。
旧快照不随源码修改自动修复。审阅钉住相关文件全文，注释改动也需重新审阅并更新兼容规则；
新轴承族或改动后的资产必须补充可信导出定义。Workspace 读取针对可信工作区。
后续消费不能把某一时刻读到的快照当成对并发编辑的锁。

G3 可直接复用 `analyze`、`check_current`、`regions` 和已定位的接口。
从 `ready=true` 的单分段快照开始，按上下文预算选择必要片段。有效接口使用结构化字段，
资产片段注明原始层；动态定义失效时停止构建 Prompt。按 [G3 任务卡](BEARING_SEED_DEVELOPMENT.md#g3--分阶段参考与-prompt)
用 fake Gateway 确认实收内容与范围。
