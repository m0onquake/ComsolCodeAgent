# 轴承部件基准库 v1.0.0

2026-12-15 在本机 COMSOL 6.2.0.290、MPh 1.3.1、Python 3.14.4 下生成。每个基准都从空模型开始，用 Python 调用 COMSOL Java API。材料、尺寸和工况为教学与回归验证选定，未使用厂商实测数据或旧 GPT 模型。这里的物理验证涵盖解析解、一致性与守恒检查。未做实物试验，也未验证整套轴承性能。

## 实测结果

单击算例名打开细网格已解 MPH，单击记录打开两档网格和两次读数。网格变化列给出指定监测量中最大的 `|粗/细 − 1|`，两档网格用于敏感性筛查，不能给出渐近误差阶。

| 算例 | 网格单元数，粗 → 细 | 细网格实测 | 解析参考 | 相对误差 | 最大网格变化 | 记录 |
|---|---:|---:|---:|---:|---:|---|
| [滚子接触](../../reports/bearing_seeds/roller_138ba286f2304b4088c95733276c52d0/fine/solved.mph) | 3,646 → 4,005 | 峰压 871.730 MPa | 875.379 MPa | 0.417% | 0.380% | [审计](../../reports/bearing_seeds/roller_138ba286f2304b4088c95733276c52d0/audit.json) |
| [内圈受压](../../reports/bearing_seeds/ring_f48e1156502f44bba9effb7025fa58c7/fine/solved.mph) | 6,226 → 37,973 | 内壁环向应力 68.6412 MPa | 68.6322 MPa | 0.0131% | 0.0286% | [审计](../../reports/bearing_seeds/ring_f48e1156502f44bba9effb7025fa58c7/audit.json) |
| [外圈导热](../../reports/bearing_seeds/thermal_e795b5cedc514ef6989ecb755e3895c7/fine/solved.mph) | 54,413 → 346,265 | 外壁热流 1558.380 W | 1558.428 W | 0.00308% | 0.00975% | [审计](../../reports/bearing_seeds/thermal_e795b5cedc514ef6989ecb755e3895c7/audit.json) |

在 COMSOL 中用副本打开 `fine/solved.mph`，查看结果下的应力或温度图组，以及派生值。力学云图显示 von Mises 应力，表里的接触压力和环向应力由独立的派生值计算。PNG 仅供预览，导出日志有图形纹理警告，所有数值均从解读取。请保留证据文件原样，保存改动时另存新文件。

## 调用与复现

本分支的部署与开发步骤见 [G0–G8 手册](../../docs/v2/BEARING_SEED_DEVELOPMENT.md)。Git 不含大型证据。
有原始 ZIP 时运行 `.venv/bin/python -m examples.bearing_seeds.verify --restore-from reports/bearing_seeds/bearing_seed_pack_v1.zip`，仅恢复缺失证据。已部署时用 `.venv/bin/python -m examples.bearing_seeds.verify` 复查。

运行目录为本仓库根目录。分发包须保留 `examples/`、`tests/`、`reports/` 相对路径，使用带有本项目 V2 模块的检出目录。复算需要 macOS 或 Linux、Python 3.11+、MPh、JPype、Pillow、COMSOL 6.2 和相应固体力学或传热许可。本次仅在 macOS 测过。查库和离线测试无须启动 COMSOL。

```bash
.venv/bin/python -m pytest tests/test_bearing_seeds.py -q
.venv/bin/python -m examples.bearing_seeds.library --search roller
.venv/bin/python -m examples.bearing_seeds.library --context ring
.venv/bin/python -m examples.bearing_seeds.library --context thermal
```

[知识库](seed_memory.json) 使用 V2 的 `episodic / observation / candidate`。通过 [library.py](library.py) 可供研发显式读取。V2 Driver 已接通[独立只读部件检索](../../docs/v2/BEARING_SEED_ARCHITECTURE.md)，仅向规划器提供经过筛选的摘要。Kernel 不变。检索限定 `component.<case>`、COMSOL 6.2 和 Agent API 2.0，验证本地引用哈希。没有匹配证据时返回空列表。代码片段只从当前仓库 [models.py](models.py) 的指定函数提取，供规划与代码生成参考。不得从记忆执行代码或将其自动提升为 verified。

### 给下一个 Agent 的操作步骤

1. 先识别问题与工况。仅在二维滚子局部接触、均匀内压厚环、定温径向导热分别请求 `roller`、`ring`、`thermal`。其他拓扑只能借鉴验证思路，不能把单个部件替换为整机交付。
2. 在本地研发或离线检查中调用 `from examples.bearing_seeds.library import context`，再取 `context("roller")` 等。先核对 `summary` 中的适用范围、`parameters` 和单位，按开发手册 G2–G4 设计筛选 `call`、`snippet`、`checks`、`mesh`。生产规划器不直接接收整段代码。保留 `id` 和 `evidence` 以便追溯。片段依赖 `helpers` 所列的本地函数和调用环境，不能单独运行。
3. 参数变更先用副本做参数补丁。若尺寸或拓扑变化影响选择集，重建并验证边界数量、位置与物理方向。重算独立参考值后再运行目标工况。基准 [audit.py](audit.py) 故意固定原始输入，不能直接拿旧阈值和参考值证明新工况成立。
4. 新模型须重新求解、重开文件并验证。知识库里 `passed=true` 的范围仅为这一个固定基准。整机若要晋升，另走 [V2 测试与验收](../../docs/v2/TEST_AND_ACCEPTANCE.md) 和严格审计。

### 从零复算

```bash
.venv/bin/python -m examples.bearing_seeds.run roller
.venv/bin/python -m examples.bearing_seeds.run ring
.venv/bin/python -m examples.bearing_seeds.run thermal
```

[run.py](run.py) 采用独立模型名、互斥文件锁和两个进程阶段。一次只启动一个命令。两档网格合计求解阶段超时 420 秒，独立重开阶段超时 150 秒。每次输出新的 `reports/bearing_seeds/<case>_<uuid>/`。保留根目录 `audit.json`、运行版本和日志，`coarse/` 与 `fine/` 内各有求解前模型、解后模型、场图、测量和复读数据。失败时检查 `stage`、`failure`、日志及可用的 `diagnostic.mph`，禁止以部分结果覆盖基准。

验收要求两档均有非空 `sol1`、`dset1` 指向该解、单个稳态读数、参数一致、相对容差设置为 1e-5、细网格单元数增加。独立进程重开已解 MPH 副本，复读值相对容差 1e-7、绝对容差 1e-12，所有物理检查和网格检查都要通过。重开只读已有解，未重复求解。运行记录中的 Git 值是创建时的仓库基线，未提交的实际求解源文件以 SHA-256 标识。

若复算后需要生成新库，把三个命令打印的目录分别填入下面的路径变量。选择一个尚不存在的数据库文件，保留原始库。只导入可信本地运行，哈希仅用于发现内容变更。

```bash
.venv/bin/python -m examples.bearing_seeds.library --db reports/bearing_seeds/replay.json --publish "$ROLLER_DIR" "$RING_DIR" "$THERMAL_DIR"
.venv/bin/python -m examples.bearing_seeds.library --db reports/bearing_seeds/replay.json --search roller
```

## 验收依据与边界

### roller · 局部滚子与平面滚道

二维平面应变，钢材 E = 210 GPa，ν = 0.30。半径 5 mm 的下半滚子取右半域，弹性平面半宽 12 mm、深 8 mm。直径切面下压 3 µm，左侧对称，底面固定。装配保留独立边界，圆弧为源、平面为目标，无摩擦增广拉格朗日接触。接触点尺寸上限从 2 µm 减到 1 µm。

- 按单位轴向长度计，整宽线载荷 W = −2 × 驱动面反力 = 104319.245 N/m。独立积分接触压力得到 104319.986 N/m。位移相对误差上限 0.001%，支承反力 0.2%，接触力 0.5%。
- 两钢体的等效模量 E* = E / [2(1−ν²)]。Hertz 半宽 a = √[4WR/(πE*)]，峰压 p₀ = 2W/(πa)。由实际 `solid.Tn` 计算等效半宽 2√[∫x²p dx / ∫p dx] = 76.678 µm，参考 75.866 µm。峰压和等效半宽各允许 5%，接触力、压力峰值、压力二阶矩的网格变化各允许 2%。
- Hertz 参考以有限元反力作为输入，只检验对应载荷下的局部压力分布。此算例没有独立验证位移到载荷的整体刚度，无法给出球接触、滚子端部、整圈载荷分配或疲劳寿命。

### ring · 已知配合压力下的内圈

内外半径 a = 20 mm、b = 27 mm，宽 18 mm，钢材同上。3D 八分之一对称、开口端，内壁承受向外的 20 MPa 均匀面力，外壁自由。未建轴，不能反推真实过盈量。

- 对内外壁分别计算面积、平均环向应力与平均径向位移。令 A = pa²/(b²−a²)，则 σθ = A(1+b²/r²)，σr = A(1−b²/r²)，uᵣ = r(σθ−νσr)/E。细网格内壁位移 7.10783 µm。两个切面各自的反力参考为 −pa × 9 mm = −3600 N。
- 面积、应力、位移和反力相对误差限分别为 0.1%、0.5%、0.2%、0.2%。两壁应力和位移网格变化均须 ≤ 0.2%。本例与下一个算例全局网格上限均从 1.8 mm 减至 1 mm。

### thermal · 外圈径向导热

3D 全环内外半径 35、40 mm，宽 18 mm，常导热系数 46 W/(m·K)。内壁 353.15 K、外壁 313.15 K，端面隔热，无热源。此模型没有摩擦发热或对流，不能预测轴承运行温升。

- 稳态导热量 Q = 2πLk(Tᵢ−Tₒ)/ln(b/a)。用外法向积分热通量，两壁分别为 −1558.388 W 和 +1558.380 W，净差 −0.00793 W。
- 面积、温度和有符号热流相对误差限分别为 0.1%、0.0001%、0.5%。两壁净差绝对值除以 Q 须 ≤ 0.1%，各壁热流网格变化 ≤ 0.2%。

## 未入库的整圈实验

`assembly` 是研发工作区的独立实验。8 个滚子、零名义游隙、内孔沿 +Y 移动 10 µm、外圈固定。增广拉格朗日达到分离式迭代上限，改用罚函数后达到折叠迭代上限，增加滚子径向初值和切向弹簧后仍未收敛。最后一次运行编号为 `assembly_13ddb8c9426047898530141464b7aa5c`。未确认根因。发布包排除该实验模块和失败模型，`--search assembly` 应返回空列表。

下一次开发先单独验证双滚道夹持单滚子的初始间隙、接触法向和刚体模态，再试整圈分步加载。检查各参数步真实达到目标位移后，按 [audit.py](audit.py) 核对反力、每颗滚子内外载荷、承载区、稳定弹簧贡献与网格变化。不得用放宽阈值或只保留低载荷步来通过验收。

## 公式与建模参考

接触问题参见 [COMSOL 圆柱滚子接触示例](https://doc.comsol.com/6.3/doc/com.comsol.help.models.sme.cylinder_roller_contact/cylinder_roller_contact.html)，本库几何和载荷自定，实际运行版本为 6.2。厚壁环与径向导热可对照 [Lamé 圆筒解](https://theses.univ-orleans.fr/public/2017ORLE2046_va.pdf#page=72) 和 [稳态圆筒导热](https://acikders.ankara.edu.tr/pluginfile.php/206353/mod_resource/content/0/ENE%20305-335-Chapter%203.pdf#page=6)。
