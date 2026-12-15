# Agent 集成与模型交付开发手册

## 1. 当前工作方式

按 [ROADMAP.md](ROADMAP.md) 的实际集成切片开发，不再从头重做已有 Kernel、Builder 或 Runtime，
也不要求补齐被删除的历史报告才开始下一步。完整架构见
[BEARING_AGENT_ARCHITECTURE_V2.md](BEARING_AGENT_ARCHITECTURE_V2.md)，
当前案例见 [MODEL_CASES.md](MODEL_CASES.md)。

每个切片说明 outcome、范围、约束和本次验证方式。小提交顺序推进，
最终必须让同一个生产 Agent 串起需求、检索、路由、DAG、执行、审计和记忆反馈。

## 2. 启动检查

- 确认工作分支和 git 状态，标识已有用户修改并保持不变。
- 阅读 AGENTS.md、总体架构、相关子系统、当前路线及测试文档。
- 检查当前代码和已注册扩展，复用已有能力，不能只按旧聊天或历史 complete 标签判断。
- 核对案例目录引用的文件、版本与哈希；缺失案例可以重新生成，不伪造历史证据。
- 先做最小相关测试；影响求解时再执行必要的新鲜真实 COMSOL gate。
- 不创建无关新聊天，不向其他聊天发送消息；需要独立新聊天时由用户明确要求。

## 3. 部件模板与分段生成的开发入口

本分支从 [部件开发手册](BEARING_SEED_DEVELOPMENT.md) 的 G0 验收开始，下一个开发目标为 G1。
使用该手册第 3 节的起始指令。下方整机链路示例供维护现有实现时参考，无需重新实现已接通模块。

### 整机检索任务示例

~~~text
继续开发 Bearing Agent V2，按 AGENTS.md、ARCHITECTURE、BEARING_AGENT_ARCHITECTURE_V2、
MEMORY_AND_RAG、ROADMAP、TEST_AND_ACCEPTANCE 和 ADR 0016，将生产 Driver 的固定
_verified_context() 替换为真实 HybridRetriever。复用已有 Repository、ContextPack、
版本过滤和治理组件。查询来自本次规格/变化集/拓扑/版本/验收模式；记录命中、拒绝和采用。
无命中时保持确定性 Builder 可用，引用缺失不能自动 verified。
保持 Planner/Builder/Runtime/Repair/Auditor 兼容，不增加 Kernel 领域分支。
完成相关测试、完整非 COMSOL 回归、文档和独立提交，并明确它是框架集成的第一切片，
不把单独 Retriever 可用称为完整 Agent 已跑通。
~~~

## 4. 接续切片：最小闭环贯通

~~~text
在真实检索接入后，将 preview Observation、FailureCase 和经严格验证的候选写入接入
生产 Driver；接入 Registry Route Resolver 和最小 manifest DAG，复用现有工作流适配器。
从真实自然语言入口用 MODEL_CASES 中一个已支持规格创建新运行，完成需求、检索、路由、
DAG 节点、A–D、结果交付和记忆写入/失败状态的关联追踪。做兼容、空库、拒绝、取消和恢复测试。
用本次真实目标结果与审计证明链路，不以 mock、固定事件或独立求解脚本代替。
~~~

## 5. 框架可用后：首批不同模型

~~~text
通过同一完整 Agent 入口生成 MODEL_CASES/model_cases.json 的已有成功工况，再生成其他
几何配置。首批至少三组不同几何，方向变化单独计为工况；旧 Builder 记录在当前版本重验。
候选规格确认后才求解，每例使用唯一模型、隔离 artifact 和独立预算。
交付目标应力、位移、原生图、solved MPH、审计等级、检索/路由/记忆记录与复现入口。
单例失败保存结构化原因和有限修复结果，继续其他受支持案例，不用历史结果冒充本次成功。
~~~

## 6. 开发边界与检查

- 优先参数补丁、确定性 Builder、局部扩展，禁止参数小改触发整模型重写。
- 分类修复、有界重试、可信 progress、transaction rollback 和保护输入规则保持不变。
- preview 不能晋升 VerifiedCase；MemoryGovernance 和严格物理门保持有效。
- docs-only 修改不启动长 COMSOL；真实案例默认串行 4 cores，并设置单例/逐点预算。
- 任务切片完成才提交对应文件，不混入用户旧 Web、README、PPT、视频或大型仿真文件。
- 需要新轴承族或新拓扑时走注册插件与受控局部生成，不跳过静态门、权限和必要确认。
- 运行受阻时做独立可验证工作；报告真实未验证项，不靠加长超时或状态文字宣布完成。

完成前按 [TEST_AND_ACCEPTANCE.md](TEST_AND_ACCEPTANCE.md) 核对本次实际交付，
把当前实现缺口和下一个可执行切片写回路线图。
