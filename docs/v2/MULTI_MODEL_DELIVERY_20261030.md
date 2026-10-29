# 首批多模型交付

基线提交 `2b167b6`，通用入口切片 `f8b6f12`。保留已有 medium-10-pos-y 基线，
本轮按 medium-10-neg-x、small-8-pos-y、baseline-12-candidate 顺序运行。
用户已于 2026-10-30 明确确认 baseline-12-candidate 的目录完整规格，包含 +X/
10.099982438539563 N 载荷；不将默认输入冒充此前已验证模型。

```bash
.venv/bin/python scripts/run_v2_agent_delivery.py \
  --cases medium-10-neg-x small-8-pos-y \
  --memory-store reports/v2_agent_delivery_20261030/memory.json \
  --output-root reports/v2_agent_batch_20261030

# 上一批完成并释放共享库锁后串行执行
.venv/bin/python scripts/run_v2_agent_delivery.py \
  --case baseline-12-candidate --confirm-case baseline-12-candidate \
  --memory-store reports/v2_agent_delivery_20261030/memory.json \
  --output-root reports/v2_agent_batch_20261030
```

每例默认 4 cores、总预算 5400 s，复用既有逐点超时与有界修复。
Driver、两节点 DAG、审计与记忆治理合同保持不变。
batch_summary.json 增量保存逐例状态、目标结果、artifact 引用/哈希、关联检查和错误；
每例 agent_delivery.json 与持久会话保存完整事件，运行 manifest 保留检索、路由、
DAG、A–D、修复、审计和候选记忆反馈。失败也保留独立证据，不使用历史产物替代。

## 验证

入口测试覆盖案例拒绝、严格串行、失败继续、候选确认、异常持久化和共享库进程锁。
真实运行前完整非 COMSOL 测试 480 passed；补充有限数值、终止门和既有审计精度测试后
483 passed；补充显式初始化规格不变测试后 484 passed。修改范围 Ruff 与 diff 格式检查通过。

## 本次真实运行

首批批次 `65507bbb831e43e79beab3ab1bfc42d9`：medium-10-neg-x 工程预览通过，
最大应力 75192.60202147723 Pa、最大位移 4.981694847485431e-8 m，总耗时
2165.3818061249913 s；初次 NON_CONVERGENCE 经既有策略有限修复，29 个交付产物哈希
及最终版本的链路/有限数值检查均通过。

small-8-pos-y 工程预览通过：目标 0.2 N，最大应力 19181.3451261763 Pa、最大位移
3.7136583676480884e-8 m，总耗时 635.8589180829586 s。初次 NON_CONVERGENCE 经既有
策略有限修复。该数值属于当前 Builder 1.2，不继承也不替换旧 Builder 1.1 的数值记录。
前两例的 batch_summary.success=true；确认后的 baseline-12-candidate 已在独立批次串行启动。
其首轮在 0.10099982438539563 N 点触发 900 s TIMEOUT，worker termination_confirmed=true，
最后可信点 0.0001 N。首轮总耗时 959.2617090839776 s，FailureCase 已写入。
保留批次 `5ea2ff7ba4c34ac492b50367caaeb4ec` 全部失败证据，不重分类为 NON_CONVERGENCE。
接续通过入口显式启用既有接触初始化，保持确认的 BearingSpec 不变，重跑预算 4300 s；
两次合计预算低于 5400 s。不修改 Driver、DAG、注册策略或审计门槛。

显式初始化运行批次 `049fc7b36ab1497795d6cd4e6466eafb` 已通过：目标
10.099982438539563 N，最大应力 798626.2316380824 Pa、最大位移 6.334956354930731e-7 m，
耗时 228.32094104099087 s。与首轮合计 1187.5826501249685 s。目录已将本规格的执行默认设为
已复验的显式初始化，物理规格保持原值，仍要求记录人工确认。

三例最终检查与 70 个产物哈希全部通过。每例都可找到真实检索、采用、路由、两节点 DAG、
A–D、目标结果和记忆反馈。初次失败和本次成功分别保留。首批三组不同几何已交付，
不将同几何的载荷方向变化计为另一组几何。

### 交付文件

为查看内部滚子，另提供不改动求解结果的 [保持架透明展示副本](TRANSPARENT_VIEWS_20261030.md)。
下表仍指向原始验收文件。

| 案例 | 目标 N | 最大应力 Pa | 最大位移 m | 本次产物 |
|---|---:|---:|---:|---|
| medium-10-neg-x | 1 | 75192.6020 | 4.98169e-8 | [MPH](../../reports/v2_agent_batch_20261030/65507bbb831e43e79beab3ab1bfc42d9/medium-10-neg-x/8873016daf7647828fd70e2cd6f1b65b/eb053afc36e04a12b5804b266c1e5795.repair1.93344ce0/m8-bearing-e9d1a111bbb4/solved.mph) · [原生图](../../reports/v2_agent_batch_20261030/65507bbb831e43e79beab3ab1bfc42d9/medium-10-neg-x/8873016daf7647828fd70e2cd6f1b65b/eb053afc36e04a12b5804b266c1e5795/strict_audit/engineering_preview_target_1p0N_native_volume.png) |
| small-8-pos-y | 0.2 | 19181.3451 | 3.71366e-8 | [MPH](../../reports/v2_agent_batch_20261030/65507bbb831e43e79beab3ab1bfc42d9/small-8-pos-y/1fd1c5e88fb74e13a609540ce65b99b2/eb54bf38674447efb4a0ec46c0724031.repair1.773ea6c9/m8-bearing-6bd937eb6bf5/solved.mph) · [原生图](../../reports/v2_agent_batch_20261030/65507bbb831e43e79beab3ab1bfc42d9/small-8-pos-y/1fd1c5e88fb74e13a609540ce65b99b2/eb54bf38674447efb4a0ec46c0724031/strict_audit/engineering_preview_target_0p2N_native_volume.png) |
| baseline-12-candidate | 10.0999824385 | 798626.2316 | 6.33496e-7 | [MPH](../../reports/v2_agent_batch_20261030/049fc7b36ab1497795d6cd4e6466eafb/baseline-12-candidate/2662cb3b53664e5a898ae989ab6390cc/1805ecc714fd4834823e10798d5395ae/m8-bearing-f844af6e8427/solved.mph) · [原生图](../../reports/v2_agent_batch_20261030/049fc7b36ab1497795d6cd4e6466eafb/baseline-12-candidate/2662cb3b53664e5a898ae989ab6390cc/1805ecc714fd4834823e10798d5395ae/strict_audit/engineering_preview_target_10p099982438539563N_native_volume.png) |

收尾真实查询已找到三条新结果和首轮 FailureCase，共 6 条命中、0 拒绝；所有命中不可执行。
本轮没有晋升 VerifiedCase。既有 medium-10-pos-y 基线独立保留。
完整引用见 [案例索引](model_cases.json)，逐例汇总位于对应批次的 batch_summary.json。
工程预览通过不等于 strict_verified，预览记忆保持不可执行的 candidate Observation。

worker 退出时出现既有 MPh/JPype/Jetty 清理警告。父进程完成且启动下一批前已核对无残留
COMSOL worker；警告不作为求解成功依据，产物哈希与审计另行验证。本轮不改动该清理实现。
