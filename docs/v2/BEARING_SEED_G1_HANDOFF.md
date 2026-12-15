# G1 需求覆盖与能力缺口交接报告

## 任务卡与分支

2026-12-15 · `codex/bearing-seed-context` · G1 实现提交 `5c81284`。
执行依据为 [开发手册 G1](BEARING_SEED_DEVELOPMENT.md#g1--需求覆盖与能力缺口)、
[设计架构](BEARING_SEED_ARCHITECTURE.md) 和 [ADR 0019](adr/0019-bearing-requirement-coverage.md)。

## 本次范围、未动范围及依据

V2 Driver 在 Intake 后、检索前核对显式物理约束及来源、当前规格、已注册能力和执行验收等级。
完整零游隙规格进入已有重建路径。已有相容规格的 7 N → 9 N 用例走参数路由。缺关键几何、
径向游隙与滚道几何冲突、测量定义不明、请求严格但选用预览、缺少受信任物理能力等用例在执行前返回可定位原因。
正径向游隙即使几何相容，也需相应接触间隙能力。切换球轴承在读取旧 B 检查点之前停止。
阻断用例的 Planner 和 COMSOL Runtime 调用均为 0。仅参考热流校核的用例允许进入原有路由。

变更限于 V2 自然语言入口、领域覆盖合同、调用计数及测试和文档。
物理阈值、Builder、Solver、修复策略、记忆晋升、Kernel、旧 Web 及发布模板沿用既有版本。
发布索引相对 G0 基线 `f8f358f` 的文件差异为空，SHA-256 为
`52467a3ba91b59aec41b5129365f7f9e28d03bf1f540f9a20903c7c04f3971cc`。

## 首次失败的命令、现象与修复原因

~~~bash
.venv/bin/python -m pytest tests/test_v2_requirement_coverage.py -xq
~~~

原 Driver 已能就欠缺关键尺寸返回澄清，但首个失败用例的证据缺少 `call_counts`，
触发 `KeyError`。后续反例以故意漏提取的 `ready` 提案复现需要在本地识别的物理条件。
修复将覆盖及 Registry 检查放在检索前，生成可读的阻断证据并记录本轮 Planner 与 Runtime 调用。

## 改动文件、合同与版本变化

- [requirements.py](../../comsol_agent/v2/domains/bearing/requirements.py) 定义
  `bearing-requirement-coverage/1`。输入原文跨度按字符索引记录，保留原始单位、规范数值与单位、
  目标字段、来源、能力、状态和原因。
- [intake.py](../../comsol_agent/v2/domains/bearing/intake.py) 的 Prompt 升级为
  `bearing.requirement.intake@1.2.0`，提案 schema 为 `bearing-requirement-draft@1.2`，
  增加模型对未映射条件的原文回报。旧 Intake 录制需按新 Prompt 摘要重新录制。
- [bearing.py](../../comsol_agent/v2/web/bearing.py) 记录能力结果、规格覆盖与 Planner 调用；
  [workflow.py](../../comsol_agent/v2/domains/bearing/workflow.py) 记录主工作流进入 Runtime 的次数。
  已持久化的 `BearingSpec@1.1`、checkpoint 和 Planner 合同按原版本读取。
- [G1 测试](../../tests/test_v2_requirement_coverage.py) 使用生产 Driver 验证正反例。
  [Gateway](../../tests/test_v2_model_gateway.py) 和 [G0 Driver 测试](../../tests/test_v2_seed_context.py)
  的 fake 提案已配上可核对的完整原文。

## 离线测试、Ruff、链接与 diff 检查

- 开发前 G0 的种子及 Driver 测试 17 项通过，`examples.bearing_seeds.verify` 对 ring、roller、
  thermal 均返回 `OK (reference only)`。开发后复验同样通过。库查询 `--search assembly`
  返回空列表，`--context roller` 返回本地上下文。走过发布报告的本地哈希、
  历史求解两档网格、复读结果和物理检查重算。
- G1 18 项通过。含 G0、检索、Gateway、计划执行在内的相关集合 71 项通过。
  Core、旧轴承领域和旧 Web 专项共 230 项通过。完整离线套件 519 项通过，
  有 1 条现有 Starlette TestClient 弃用警告。
- 修改范围 Ruff、文档内相对链接和相关标题锚点、工作树与暂存区 diff 检查通过。
  全仓 Ruff 另报告 3134 项修改范围之外的问题，涉及既有代码与本地脚本。

## 模型来源、请求摘要和真实 usage

本次生产 Driver 重验使用 `fake / fake-v1`，输入为完整 12 滚子圆柱滚子轴承规格，
零游隙、+X/7 N，附滚子接触和内圈内压参考。Intake 和 Planner 各报告 10 个输入 token、
10 个输出 token，均为 fake 固定计数。真实模型和真实 usage 未运行，本卡的验收采用本地模型响应。

| 请求 | Prompt SHA-256 |
| --- | --- |
| Intake 1.2.0 | `9120875a9c2c87f58e35a726714ce775c98cb4e12247fecc3e256e6a93160548` |
| Planner 1.2.0 | `879558405e3fa0428a4770fc166079e8c41cea91c21b499e5f6c64f491c6efe9` |

## 实际检索 ID、引用 ID、路由与变更范围

本地真实证据检索返回 `component-ring_f48e1156502f44bba9effb7025fa58c7` 和
`component-roller_138ba286f2304b4088c95733276c52d0`，fake Planner 引用后者，
整机引用为空。路由为 `deterministic_rebuild`，只规划新建零游隙规格，
Planner 1 次，Runtime 0 次。另有 7 N → 9 N 的计划用例，部件检索按既有策略跳过，
进入 `parameter_override`，无代码生成调用。

## 真实求解的 run ID、输入、目标步、审计等级、证据路径及 SHA-256

未运行。G1 在求解前约束需求输入和权限，复用已有模型执行路径。
本轮无新鲜求解 run ID、目标步、物理审计证据或求解产物 SHA-256。
G0 复验使用原发布包已有的历史证据。

## 未验证门、失败原因、回退点、剩余风险

外部模型的真实语言覆盖以及新鲜 COMSOL A–D 未运行。现有历史报告不计入本轮求解结果。
本地词项对自由措辞、隐含要求和复杂否定的覆盖有边界。识别到未映射物理量或模型回报未映射条件时澄清。
正径向游隙的传力和几何接触能力仍待 S04/S15 相应工作。
若需禁用 G1 入口，应先停用该自然语言执行入口，保留结构化规格读取及本轮证据，
以 G0 实现 `f8f358f` 作为代码回退点。避免恢复可绕过需求检查的自然语言实算。

## 下一张可独立执行的卡与启动命令

按 [G2](BEARING_SEED_DEVELOPMENT.md#g2--分段合同与只读代码上下文) 新建独立目标，
先建立只读分段合同及失败测试，然后运行回归基线。

~~~text
/goal 完成 docs/v2/BEARING_SEED_DEVELOPMENT.md 的 G2 分段合同与只读代码上下文。先读 AGENTS.md、设计和手册，只检查受控的选择与接触分段、依赖和基线摘要。完成相关失败用例与全量离线验收。
~~~

~~~bash
.venv/bin/python -m pytest tests/test_v2_code_tools.py -q
~~~
