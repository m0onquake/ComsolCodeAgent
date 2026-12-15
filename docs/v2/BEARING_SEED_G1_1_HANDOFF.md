# G1.1 交接 · 需求覆盖与显式容差

2026-12-15，分支 `codex/bearing-seed-context`，基线 `ee82a54`。
执行依据为 [开发手册](BEARING_SEED_DEVELOPMENT.md)、[ADR 0020](adr/0020-bearing-explicit-tolerance.md) 和 [验收标准](TEST_AND_ACCEPTANCE.md)。

## 修改与回归边界

- [Intake](../../comsol_agent/v2/domains/bearing/intake.py) 使用 Prompt 1.3.0。首次真实 Flash 请求的 `single-row cylindrical roller bearing` 被旧别名表拒绝，现已覆盖。仅限单列圆柱滚子，保留对球轴承等拓扑的阻断。
- [覆盖门](../../comsol_agent/v2/domains/bearing/requirements.py) 按原文跨度核对模型报告的未映射条件。已经解释的单列、参考方法、验收及交付项可放行。未知残余仍需澄清。轴向量不进入径向比对。首轮新增转速负例正确阻断但有重复提示，已补齐单位和连接词处理后复验。
- [延续](../../comsol_agent/v2/domains/bearing/continuation.py) 与 [接触修复](../../comsol_agent/v2/domains/bearing/contact_strategy.py) 均按规格容差执行。旧版在预览时将 0.001 改成 0.01。现在只有预览缺省且无继承值时才用 0.01。
- [运行时采集](../../comsol_agent/v2/domains/bearing/runtime_audit.py) 在目标求解后读取 `sol1/s1.stol`。[审计器](../../comsol_agent/v2/domains/bearing/auditors.py) 拒绝缺少或不匹配的容差证据。版本和回滚见 ADR 0020。
- Kernel、物理阈值、旧 Web、Builder 及种子数据不变。自然语言词项仍有边界。域外条件若模型漏报且本地也未识别，仍可能遗漏。

## 复验原文

> 建立一个三维单列圆柱滚子轴承，8 个滚子。内径 30 mm、外径 65 mm、轴承宽度 15 mm，滚子直径 6 mm、滚子长度 13 mm、节圆半径 25 mm。内滚道外半径 22 mm、外滚道内半径 28 mm。保持架内半径 22.2 mm、保持架外半径 27.8 mm、兜孔径向间隙 0.2 mm、保持架与套圈每端轴向间隙 0.25 mm、兜孔与滚子每端轴向间隙 0.2 mm。总径向游隙按径向总游隙 0 mm，初始相位 11.25 度。沿 +Y 方向施加径向载荷 0.2 N。主体网格尺寸 4 mm，接触区网格尺寸 2 mm，求解相对容差 0.001。参考滚子局部接触校核方法。按工程预览验收，交付目标载荷步的应力、位移、COMSOL 原生应力图和含解 MPH。

使用生产 `V2SessionManager` 和 `BearingV2Driver`，验收模式为 `engineering_preview`。真实 DeepSeek `deepseek-flash` 负责提取与规划，注册的确定性 Builder 负责建模。引用的 `component-roller_138ba286f2304b4088c95733276c52d0` 仅作为接触方法参考。整机引用数组为空。没有由 LLM 重写整机代码。

| 独立真实 plan_only 输入 | 预期及实测 | Intake / Planner 总 token 各计 |
|---|---|---|
| 完整原文 | 通过，0.001，确定性重建 | 3257 / 4079 |
| 原文改用 0.01，补充“不要求严格验证，只参考热流校核，不需要求解温度场。” | 通过，0.01，确定性重建 | 3230 / 4388 |
| 上次热固耦合、温度场和 20 N 轴向载荷负例 | 仅三项缺能力，未报径向冲突 | 3084 / 0 |
| 原文加“转速 3000 r/min，同时交付疲劳寿命和摩擦力矩。” | 仅三项缺能力，各报告一次 | 3695 / 0 |

两项阻断均为 `intake_unsupported`，未检索，Planner 和 Runtime 调用数均为零。负例会话状态为失败，符合预期。
完整原文另走一次 live，Intake 3763、Planner 4158，共 7921 token。求解启动后只调整了 `requirements.py` 的对账逻辑，未修改求解与审计代码。最后一版再次真实规划，原文、去除来源元数据的规格、路由和引用与该 live 相同。规格 SHA-256 为 `2fe2f933c6727c0eb3e5b457ff7f9f89fe4c068219091890578030e7017d2ff1`，按 Python `json.dumps(spec, sort_keys=True)` 编码。没有为这次文本对账改动重复整轮求解。

## COMSOL 6.2 实算与独立复读

本次 live 耗时 1130.43 s，使用 4 核、5400 s 总预算和 900 s 单点超时。首次通过 A/B 及 0.0001、0.002 N 后，跳到 0.02 N 时达到最大分离式迭代次数，耗时 441.30 s。自动修复恢复兼容检查点，将加载细分为 0.003 至 0.020 N 每次增加 0.001 N，再依次取 0.025、0.03、0.05、0.07、0.1、0.15、0.2 N。25 个修复点全部成功。全部 27 个成功载荷点的设置及读回均为 0.001。首次失败仍保留在日志中。

| 检查 | 结果 |
|---|---|
| 交付与复读 | `engineering_preview_accepted`，交付 12/12，另起 COMSOL 进程复读校验副本 9/9，清单 29 项哈希均匹配 |
| 目标解 | `v2_target_solution`，`sol1`，解编号 1，+Y 方向，参数 `radial_load` 为 0.2 N |
| 容差 | 目标步求解后和独立复读的 `sol1/s1.stol` 都为 0.001 |
| 体最大 von Mises 应力 | 19181.017561323344 Pa，复读一致 |
| 体最大位移模 | 3.713898836368609e-8 m，复读一致 |
| 原生图 | `solid.mises` 与数值同一数据集和解编号。原图自动色标未覆盖数值峰值，峰值取自 `MaxVolume`。另在副本导出透明外圈及保持架视图，上限取上述峰值，导出前后数值一致 |
| 严格审计 | `strict_balance_postprocessing_skipped=true`，`strict_passed=false`，`promotion_eligible=false`。未验证支承反力与接触传力平衡，不可作为严格验证模板 |

原始交付 `solved.mph` 的 SHA-256 为 `884dfc756fb8404f96696aa0e4352a44051ac812f60151a16874be01496d0d6d`。
会话 `780700a9925e48a89c6219161246f4b7`，追踪 `822128931d3940fa929c088e68a15754`。
本机证据位于 `reports/g1_1_live_20261215_ejFNpq/`，含 `positive/summary.json`、`positive/mph_reopened.json`、`comparison.json`、求解时源文件哈希和补丁、各轮规划记录及交付包。大文件和运行日志不随代码提交。

## 回归与接手

- [覆盖门测试](../../tests/test_v2_requirement_coverage.py) 40 项。另有 18 组本地回放符合预期，其中 2 组回放历史 Pro 提案，16 组控制变量；这些回放使用模拟 Planner。
- `.venv/bin/python -m pytest -q` 通过 543 项，1 条 Starlette 警告。变更 Python 文件的 Ruff 检查通过。全仓 `ruff check comsol_agent tests scripts` 仍有 3134 项既有问题，未在此卡清理。三个部件种子复验均为 `OK (reference only)`。
- 下一张卡按 [G2](BEARING_SEED_DEVELOPMENT.md#g2--分段合同与只读代码上下文) 建立只读分段上下文。若要提升本模型物理置信度，另做严格平衡和网格敏感性实算。本次单工况成功不能推导其他载荷或规格的收敛率。
