# ADR 0013: 可信载荷进度与修复事务分离

- 状态：Accepted
- 日期：2026-10-29
- 范围：COMSOL Runtime、轴承 continuation extension、Repair executor

## 背景

原修复链的每个候选都从初始 Diagnosis 的 checkpoint 开始。候选中产生的较高载荷 C
checkpoint 虽已保存，却没有独立的最小可信门，也没有跨候选晋升语义。由此既可能重复
计算低载荷，也不能安全地把一次 `solve()` 返回当成可恢复的可信进度。

## 决策

- Checkpoint 增加 `checkpoint_kind` 与 `trust_evidence`。缺省为
  `transaction_checkpoint`；`progress_checkpoint` 必须位于 C，记录收敛、有限应力/位移、
  实际载荷点、受保护输入未变化以及 Builder/strategy 版本兼容证据。
- 类型化 Runtime 只检查通用可信门、版本、输入与 artifact 哈希。几何、材料、pair、载荷
  表达式的读取及目标解取数属于注册 continuation extension，不进入 Runtime/Kernel。
- continuation extension 在求解策略执行前采集受保护模型基线，在每点求解后复验。
  轴承实现复用显式 dataset/solution 与 SI 归一化的 MaxVolume 取数，任一缺失或非有限值拒绝
  晋升。可信进度只用于继续求解，不代表最终验收或 VerifiedCase。
- 每个候选绑定独立 transaction checkpoint；失败后确认该持久化事务检查点可用。
  Runtime 已关闭失败的 scratch 模型，下一候选通过 Runtime 实际加载最新可信 progress 文件。
  失败候选内只有已通过最小可信门且成功持久化的更高载荷进度可以被采用。
- Orchestrator 在 executor 选出 checkpoint 后，把返回的实际路径写入 execution limits，
  保持 `RepairAttempt.checkpoint`、limits 与 executor 的事务绑定一致，不放松门禁。
- 从 C 恢复时保持网格离散化，不执行预览网格粗化；参数覆盖修复使用当前规格的 C/B
  checkpoint，不再次应用上一轮用户参数覆盖。
- `bearing.contact-nonconvergence@1.1.0` 显式声明收敛解初值继承。下一点前复制
  `sol1` 数据到固定 `v2_progress_seed`，同时设置并读回 Study/Variables 初始化绑定，
  避免只依赖 `preusesol=yes` 而使 Variables 仍从零开始。seed 只复制已有解数据，
  不生成或篡改结果值；每点仍执行真实 solve 和独立可信校验。
- 候选失败后，在最后可信点与失败点间生成四个子步，再继续原目标延续序列。
  不以更粗的默认序列跳过已知失败区间；尝试、solve、核时与总耗时预算继续约束执行。
- Runtime 升至 `0.6.0`。旧 `0.5.0` B checkpoint 仍可在原有输入、模型、Builder、扩展快照、
  COMSOL/backend/schema 与哈希校验通过后恢复。没有最小可信证据的旧 C checkpoint 拒绝自动恢复，
  应从相容 B 重算；禁止凭历史收敛描述补写 trusted 标记。

## 验证与限制

- 合同与 fake runtime 覆盖跨候选更高进度续跑、失败回滚、NaN/Inf、错误载荷、保护门失败、
  旧 B 兼容及旧 C 拒绝。
- 新鲜真实 COMSOL 诊断独立保存 A/B/C/D、逐点可信门、checkpoint、耗时与复现命令。
  诊断载荷上限只触发取消，用户目标保持不变，不能计为目标步成功。
- 每个交付模型均需达到自身目标载荷并通过选定审计；框架与首批模型范围见
  [ADR 0016](0016-agent-framework-and-model-delivery-first.md)，不以历史矩阵补齐作为集成前置条件。
