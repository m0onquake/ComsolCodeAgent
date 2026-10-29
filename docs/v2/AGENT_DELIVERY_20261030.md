# 最小 Agent 框架真实交付记录

本轮从 `4d3073f` 的 archiV2 工作区继续，保留原有 Web、README、PPT 和报告修改。

生产入口为 `scripts/run_v2_agent_delivery.py`，经 V2SessionManager → BearingV2Driver →
真实 NL Intake/HybridRetriever/Registry Route Resolver → Kernel delivery DAG →
既有 A–D Runtime/Repair/Auditor → MemoryGovernance feedback。

复现命令：

```bash
.venv/bin/python scripts/run_v2_agent_delivery.py --case medium-10-pos-y \
  --memory-store reports/v2_agent_delivery_20261030/memory.json
```

默认串行 4 cores，总预算 5400 s，逐点超时 900 s。脚本选 medium-10-pos-y，
新建 session/model/run，从自然语言解析完整规格并核对目录参数。

## 本次结果

第一条完整新运行 session `908762cefdd04c2faa477e6042923165`，
trace/runtime run `d9c85f9c665a422dab71291964e8777d`，工程预览通过。
10 滚子、45/90/20 mm、+Y/1 N；目标最大应力 106447.94879830007 Pa，
最大位移 2.198445724471108e-8 m，dataset `v2_target_solution`，solution 1。
COMSOL 原生图和 solved MPH 来自本次目标步；预览 Observation 进入 candidate，
promotion_eligible=false。完整事件、哈希和产物位于
`reports/v2_agent_delivery_20261030/<session>/agent_delivery.json`。

随后串行复验真实记忆命中，发现 Planner 缺引用时在 COMSOL 前拒绝。
已用输出 schema 的实际引用 ID enum/minItems 修复，规划失败也写入 FailureCase。
最终复验 session `c6b474ebf90341d592165e60935d1c5c`、trace
`bdf7e995e0884f9aa330d7cd0b097b6c` 工程预览通过：应力 106447.94890979628 Pa，
位移 2.198445728432468e-8 m；真实检索命中并采用 1 条 Observation，新 Observation 写入
candidate。后续真实查询已找到新记录，所有命中均不可执行。9 个交付文件 SHA-256 已重算通过。
最终 manifest 保存完整 intake、DAG、采用反馈、代码哈希、Git 与扩展版本。
最新引用与哈希见 [案例索引](model_cases.json)。

严格平衡后处理在 preview 模式下明确跳过，严格 Auditor 保留失败/缺失状态。
本次没有获得 strict_verified，不晋升 VerifiedCase。worker 退出时存在 MPh atexit
重复断连警告，父进程正常结束，交付文件完整；此警告没有作为求解证据。

## 验证与后续边界

完整非 COMSOL 套件 475 passed；修改范围 Ruff 与 diff 格式检查通过。
覆盖空库、引用损坏、候选不可执行、写入失败、规划失败反馈、DAG 静态失败停止。
新鲜真实运行证明实际执行静态门和 A–D 两个 DAG 节点；进一步细分 A/B、C、D 节点、
第二轴承族、新拓扑生成和全方向覆盖仍为后续工作。
