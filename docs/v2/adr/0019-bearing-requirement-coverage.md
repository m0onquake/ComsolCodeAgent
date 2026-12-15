# ADR 0019　轴承需求覆盖门

- 状态为 Accepted，日期为 2026-12-15。
- 依据为 [开发手册 G1](../BEARING_SEED_DEVELOPMENT.md#g1--需求覆盖与能力缺口)、
  [ADR 0008](0008-controlled-model-gateway-and-llm-planning.md) 和
  [ADR 0018](0018-component-references.md)。

V2 Intake 保留模型提案。本地按已识别的词项、数值和单位对照当前原文、提案和继承值。
显式值必须可定位。能力缺口、未覆盖物理量和验收模式冲突在检索与规划之前阻断。
参考例子的提示不授予物理能力。正径向游隙需要可信的实际接触间隙能力，当前停在 Intake。
直径游隙必须先明确测量定义。几何冲突报告输入和派生量。
已存在的 BearingSpec 和 checkpoint 合同继续按原版本读取。

新增 `bearing-requirement-coverage/1` 证据，保留原文、消息索引与字符跨度、
原始单位、规范值、来源、目标字段、能力与判定。Intake Prompt 升级到 1.2.0，
提案 schema 升级到 1.2，仍使用原字段并增加未映射条件的原文回报。
独立本地解析用于防止已知高风险语义被遗漏。自然语言词项有覆盖边界，
未知条件在能识别出数量或模型回报时触发澄清。模板、Planner 及物理审计合同沿用原版本。

以生产 Driver 的 fake 模型与调用监测覆盖正反例，另复验 G0 发布证据。
