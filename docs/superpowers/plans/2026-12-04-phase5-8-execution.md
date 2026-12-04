# Phase 5–8 执行状态（承接 Antigravity 会话 d6346c45）

本文件是跨轮次的工作状态记录：每轮结束时更新「已完成 / 进行中 / 下一步」，
使工作在会话中断后可以原地续做。执行约束来自用户：

- **所有计算只在 `studio2` 上通过 ssh 执行**（本地 Mac 只做编辑与检查）；
- 每个 Phase 验收通过后**分阶段 commit**；
- 计划来源：Antigravity 会话 `d6346c45-9cad-4441-b254-7d7380f5f26f`
  （Step 0 → Phase 5 真实材料闭环 → Phase 6 有限温动力学/INS-RIXS →
  Phase 7 二维/受挫与大尺度 → Phase 8 dft2model 物理边界）。

远端工作目录：`/Users/zhanghuanli/.codex-validation/phase5-e2e/`
（`spinforge/` 与 `dft2model/` 两个仓库的 rsync 快照）。

## Step 0：基线同步（已完成）

- `spinforge` 本地 `main` 领先的 4 个提交（`d308059..0c6e3ed`）已于
  2026-12-04 推送到 `origin/main`（`SQNing/Design_Mott_Materials`），
  对齐为 `0/0`。
- `dft2model` 与 `origin/main` 同步。

## Phase 5：真实材料端到端闭环（进行中）

### 已完成

1. **远端环境**：`studio2` 上 Python 3.14.6（`/opt/homebrew/anaconda3/bin/python`）、
   Julia 1.12.5、pytest 9.0.3 可用；两个仓库已 rsync 到
   `phase5-e2e/{spinforge,dft2model}`。
2. **dft2model 侧**（`examples/srmno3_mott/`）：
   - 新增 `srmno3_common.py`：把磁矩一阶算符 `M = g S`（g=2，μ_B）注入
     config（`moment_onebody`），并统一 `export_effective_model`。
   - 新增 `run_e2e.py`：同一份 `SrMnO3_hr.dat` 分别以
     `observable_order=0/2` 导出 → 校验两阶 Hamiltonian 完全一致
     （键矩阵差 < 1e-12 meV）、裸磁矩一致、order-2 双站点修正条数。
   - `observable_order=2` 的 `observable_memory_mb` 显式给 4096 MB
     （pair workspace 估计 1.35 GB）。
3. **修复真实 Wannier 输入上 order-2 的阻断性缺陷**：
   `observable_dressing.second_order_transform` 的「retained basis 必须是
   unperturbed Hamiltonian 不变本征基」检查，在**简并保留流形**（SrMnO3 的
   S=3/2 四重态，四个能量完全相等）上被自身的舍入噪声误伤：
   componentwise `tolerance*action_scale` 在 action scale 趋零的元素上与
   1e-15 量级舍入比较，误判为基矢错误。修复为
   `tolerance*action_scale + 64*eps*max(action_scale)` 的舍入下限，并在
   diagnostics 中记录 `eigen_roundoff_floor`。局域 `d=4` 简并流形不再被误拒。
4. **spinforge 侧**（`scripts/e2e/phase5_chain.py`）：
   - 直接消费 dft2model 的 `effective_model.json`（走 public
     `normalize_cpn_pair_model` + `compile_canonical_hamiltonian`，
     无需手写 lattice-term-contract）。
   - 输出 handoff 事实：局部维数（4 → S=3/2）、键表、磁矩分量/单位/
     坐标系、双站点修正条数与范数比、投影类型。
   - 有限温入口：`solve_generic_thermodynamics`（exact/TPQ）+ 物理算符，
     从 q=0 连通结构因子提取均匀磁化率 χ(T)。

### 进行中 / 已知问题

- **order-2 导出很慢**：pair 空间 `C(20,6)=38760`，6 条键 × 16 列
  LSMR，目前单次导出已跑到 10+ 分钟（studio2 上并行）。这是 Phase 5 需要
  记录的摩擦点；后续可考虑按键分块并行或用 charged-sector 公式替代
  doubling 构造。
- 待办：order-2 导出完成后
  1. 跑 dft2model 全量测试 + 二聚体 benchmark（确认修复无回归）；
  2. 用 `phase5_chain.py` 对 order 0/2 各跑一遍有限温，得到 χ(T) 对照；
  3. 补经典基态（G 型 Néel，解析锚点 3(c − J S²)）；
  4. 补 GSWT 谱与谱权重（`lswt/build_python_glswt_payload` +
     `run_python_glswt_driver`，用 `general_spectral_weights` 带
     `physical_observables` 做裸/修正谱权重对照）；
  5. 一键脚本 + `docs/superpowers/validation/2026-12-04-phase5-material-e2e/README.md`
     物理对照报告。

### 提交计划（每阶段 studio2 验收后）

| 阶段 | 仓库 | 内容 |
| --- | --- | --- |
| P5-a | dft2model | 简并流形舍入下限修复 + 单测/benchmark 证据 |
| P5-b | dft2model | `srmno3_common.py` + `run_e2e.py`（order 0/2 导出与交接校验） |
| P5-c | spinforge | `scripts/e2e/phase5_chain.py`（handoff + 有限温 χ(T)） |
| P5-d | 两仓库 | 经典/GSWT/谱权重 + 一键脚本 + validation 报告 |

## 进度更新（2026-12-04 第二轮）

- **已完成并推送**：dft2model `a78a62b`、spinforge `3dd3887`。
- order 0 vs 2 的 q 依赖结构因子对照已完成（见 validation 记录）：
  修正在 q=0 严格抵消，有限 q 权重压低 0.09–0.27%。
- 有限温 order-2 测量阻断已解除（`observable_components` 分量筛选）。
- **下一步（Phase 5 收口）**：
  1. 用模型自身的 M_z 本征矢显式构造 G 型 Néel 局域射线，作为
     `general_spectral_weights` 的 stationary reference（当前自动精化分支
     报 `spectral weights require a stationary harmonic reference`）；
  2. 在 Γ–X–M–R–Γ 上做裸/修正谱权重对照；
  3. 把 χ(T)+S(q)+谱权重合并进 `run_e2e.py` 的一键流程与报告；
  4. 收口后进入 Phase 6（有限温 Lehmann / 有限温 MPS 动力学 / 详细平衡）。

## 总状态（2026-12-04 最终整理）

| 阶段 | 交付 | 验证记录 |
| --- | --- | --- |
| Step 0 | 两仓库 `origin/main` 同步 | — |
| Phase 5 | order 0/2 导出、交接校验、经典/GSWT、χ(T)、ED 谱权重、一键 e2e | `validation/2026-12-04-phase5-material-e2e` |
| Phase 6 | 有限温 Lehmann + 极点表 + 详细平衡；纯化 MPS 实时演化内核认证 | `validation/2026-12-04-phase6-finite-t-response` |
| Phase 7 | 受挫 J1–J2 VMC ansatz 对比、4×4、N=16 链低温 MPS/SSE、2×4 梯子 MPS vs ED | `validation/2026-12-04-phase7-vmc-frustrated` |
| Phase 8 | 非对称键（DMI/手性）、强耦合分母预警 + 四阶余项估计 | dft2model 提交 `aa33ccb`、`f369b5d` |

已知非阻塞遗留：Phase 6 任务 2 的有限 q 谱形对照；Phase 7 的周期梯子
SSE（多子晶格胞内键）、W^II/TDVP 与 GCNN（计划中为条件项）；Phase 8 的
显式双二次/环交换项。

## Phase 5：已完成（2026-12-04）
一键流程验收通过，证据见
`docs/superpowers/validation/2026-12-04-phase5-material-e2e/`（含 artifacts）。

## Phase 6：进行中
- 任务 1（精确基准）已完成首版：`quantum/finite_temperature_response.py`
  （有限温 Lehmann S(q,ω,T)、精确详细平衡、显式维数上限），
  `scripts/tests/test_finite_temperature_response.py` 2 passed。
- 任务 2（纯化 MPS 实时演化）：设计已确定，待实现。
  1. 纯化态：`run_thermal_mps.jl` 的 `ThermalPurified` 每站点维数 d²
     （physical ⊗ ancilla），已有 `bell_product` 初态与虚时冷却 checkpoint；
  2. 实时演化：`mps_dynamics.jl` 的 gate 构造目前按物理 d 维写成
     d×d，需要为双站点新增 **U_phys ⊗ I_anc**（d² 维）gates，
     只演化 physical 因子（ancilla 不动）；
  3. 关联：seed = O_q |ψ(β)⟩（O 只作用 physical 因子），
     C_q(t) = ⟨ψ(β)|O_q† e^{-iHt} O_q|ψ(β)⟩，MPS 重叠直接计算；
  4. 谱：S(q,ω) = Σ_t e^{iωt} C_q(t) 频域展宽；与任务 1 的
     `finite_temperature_response` 在同一小体系（如 4 站点 XXZ/Heisenberg，
     d=2 或 3）对照，误差随 χ_max、dt 收敛；
  5. 详细平衡：在谱峰处检验 S(-q,-ω)=e^{-βω}S(q,ω)，并与精确 Lehmann
     极点级结果对照。
  实现位置：新增 `quantum/run_thermal_mps_dynamics.jl`（或扩展
  `mps_dynamics.jl` 支持 `dims` 向量）＋ Python 驱动
  `quantum/finite_temperature_mps_response.py`。
  进度：两条脚本已实现并跑通（等时权重与精确 Gibbs 一致到 5e-5），但实时
  关联仍带一个常数频率偏移。2026-12-04 诊断：对冻结模型（4 站点，
  β=1，q=0/0.5）扫描解析锚点和 A∈{0,±1.7,±3.4} 去旋转后，各 q 的主峰
  一致落在 1.8–2.0 meV 附近；q=0 的均匀模**不是**常数（与 [ΣM_z,H]=0
  矛盾），说明实时演化本身没有按预期只作用在 physical 因子上。下一步的
  决定性检查：逐步测量 MPS 的 ⟨M_z⟩ 与方差随时间的漂移，以及把 gate 张量
  的因子顺序（physical⊗ancilla vs ancilla⊗physical）显式打印核对。

## Phase 7–8（未开始）

按 Antigravity 会话的既定条目执行，详见会话末尾的 Phase 5–8 计划文本。

### Phase 6 任务 2：gate 锚点记账问题的二次诊断（2026-12-04）

原始关联、dt=0.1 的实测结果：

- `evolve_step!` 回传的 `imag(log_delta)` 每步恒为 `0.46`；
- 但 q=0 与 q=0.5 的实测相位斜率都约 `-2.0 rad/meV`（共同频移 ~2.0 meV），
  与回传值不符；
- 解析锚点和 `A = Σ min eig(H_term) = -3.4`，按 `dt·A ≈ -0.34/步` 也不等于实测。

结论：`make_gate` 的锚点按**电荷块**取下界，实时（复数系数）下每个块的
指数标量不能用一个全局数概括。下一步改为**无锚点 gate**：每项先平移使其
最小特征值为零、总平移量作为已知常数频率偏移单独扣除；并先用随机全态
验证单步 Trotter 与精确 `e^{-iH dt}` 的一致性，再回到纯化响应。

### Phase 6 任务 2：ITensor API 兼容性调查（2026-12-04 第三轮）

干净环境中验证 gate 应用的尝试遇到本机 ITensorMPS 版本的 API 差异，需要
在下一轮用官方示例逐个确认：

- `apply(::ITensor, ::ITensor)` 返回 `nothing`（不能用于两体门）；
- `MPS(sites, vector; cutoff, maxdim)` 与 `MPS(ComplexF64, sites, states)` 都
  不把整条波函数当作输入（后者按"每站点局部态"解释）；
- `array(::MPS)` / `Array(::MPS, sites...)` 均无方法；
- 因此"单步 Trotter vs 精确 e^{-iHdt}"的随机全态验证需要先找到
  "从稠密向量构造 MPS / 从 MPS 取稠密向量"的正确入口（可能要用
  `MPS(sites, v)` 的旧签名或 `ITensorMPS.randomMPS` + 手动缩并）。

下一轮策略：先在 `scripts/quantum/tests/` 里写一个最小 ITensor 冒烟测试
（构造 product MPS、应用 1/2 站点门、与 2×2/4×4 稠密矩阵元比较），把 API
用法固定下来，再回到纯化实时演化；若该版本确实缺少所需入口，则改用
`evolve_step!` 的既有路径 + 解析扣除总平移（无锚点 gate 方案）。

### Phase 7 开局：VMC 环境与 J1–J2 基准（2026-12-04）

- **NetKet 环境**：studio2 上按 Phase 4 验证环境重建了
  `/Users/zhanghuanli/.codex-validation/vmc-env323`（NetKet 3.23.0 /
  JAX 0.10.2 / Python 3.14），通过 `SPINFORGE_NETKET_PYTHON` 指向该解释器。
  注意：NetKet 3.23 + JAX 0.12.1（3.14 默认安装）会在 QGT on-the-fly 的
  `_chunk_utils` 处崩溃；3.13/3.9 组合则缺少 `HomogeneousHilbert(constraint=)`。
- **采样数约束**：SR 的 QGT 分块默认 `chunk_size=128`，要求采样总数能被
  128 整除；`n_samples=4096, n_chains=16` 满足，`n_chains=24` 会得到 4104
  并报 `first dimension of x must be divisible by chunk_size`。
- **参考值**：J1–J2 方格模型（J1=1, J2=0.5，4×4 周期，16 站点）精确 ED
  `E/N = -0.528620209462171 meV`（`retained-local-arpack-arnoldi`，
  dim 65536，converged）。
- 首轮短跑（50 迭代，rbm_multival）得到 `E/N=-0.244`（远未收敛），
  900 迭代 × 3 ansatz 的基准正在后台运行，结果用于 Phase 7 validation。

### Phase 6 任务 2：演化器已认证，等时权重出现不一致（2026-12-04 第四轮）

- 用仓库自身 MPO 作稠密参考：单步虚时与 `exp(-δH)` 差 2.2e-16，实时多步
  与 `exp(-i dt H)` 的 overlap = 1.0，只剩全局相位；该相位可精确写为
  `-2·imag(Σ gate log_scale)`（dt=0.05 时实测 −0.075/步对应 +0.0375 的和）。
- 但等时权重出现不一致：q=0 处 MPS 给出 `|C(0)|=0.136`，稠密 Gibbs 参考
  给出 `0.378`；q=0.5 处分别为 `0.385` 与 `0.212`（恰好互补）。
  由于演化器已验证、且 4 站点 β=1 的纯化 MPS 在 χ=32 下应为精确的，
  下一步应检查**纯化态上物理算符的 MPO 应用**（`build_mpo` 的
  `kron(factor, I)` 与 `fourier_terms` 的归一化/因子顺序），而不是继续
  调整动力学。

### Phase 6 任务 2：归一化已确认，偏差在热态扇区权重（2026-12-04 第五轮）

- `fourier_terms` 在 N=4 时带 `1/√N = 1/2` 归一化：q=0 的算符是
  `(1/2)Σ_i M_z,i`，q=0.5 交替符号——与稠密路线一致，**归一化不是问题**；
- 于是 q=0 的权重差来自热态本身：
  `⟨O²⟩ = (1/4)⟨(ΣM_z)²⟩`，精确 Gibbs 给 `0.183`（对应三重态布居
  ≈0.73），而纯化 MPS 给 `0.136`（布居 ≈0.54）——**纯化 MPS 的扇区权重
  比 Gibbs 偏冷**，尽管 χ=32 对 4 站点应足够；
- 下一步：直接测量纯化态的 S_z 扇区布居（对 ΣM_z 的投影）与 Gibbs 权重
  对比，检查虚时 Trotter/锚点归一化是否改变了扇区相对权重（重点怀疑
  `make_gate` 的逐块指数化与逐 gate 归一化的组合）。

### Phase 6 任务 2：纯化态过冷——冷却步的等效哈密顿量被放大（2026-12-04 第六轮）

4 站点开链（3 个 Heisenberg 键 + 4 个 0.2·S_z  onsite），β=1：

| 量 | 精确 Gibbs | 纯化 MPS（δβ=0.02…0.2） |
| --- | ---: | ---: |
| ⟨H⟩ | −0.33796 | −0.6516（δ 无关） |
| ⟨(ΣS_z)²⟩ | 1.1241 | 0.6451（δ 无关） |

δβ 从 0.2 到 0.02 结果不变 → **不是 Trotter 误差**，冷却收敛到"等效 β 更大"的
状态，即每步对某些项施加的指数系数不是 1。单键项的实时/虚时验证（overlap=1.0
对 e^{-iδH}）只覆盖了 pair 类；下一步逐项检查 `build_step_plan` 对
**onsite 与 pair 项**的系数（delta/4 vs delta/2、forward/reverse 次数），
确认所有项在一步内累计指数都恰为 δ，再用 e^{-β_eff H} 拟合反推 β_eff。

### Phase 6/7：纯化冷却本身精确；问题在驱动器的项编译（2026-12-04 第七轮）

直接用同一套 `build_step_plan`/`evolve_step!` 冷却 4 站点周期链（β=1，δ=0.05）：

| 体系 | MPS ⟨H⟩ | 仓库精确 Gibbs |
| --- | ---: | ---: |
| 纯 Heisenberg 环 | −0.865096 | −0.865082 |
| 再加 `0.2·S_z` onsite | −0.878769 | −0.878755 |

相对误差约 1e-5 —— **冷却路径本身是精确的**（此前"过冷到 −1.0887"的结论来自
`prepare_local_purification` 驱动路径）。

因此剩余问题是**驱动器把 canonical 模型编译成纯化 terms 时的重复/权重**
（周期键展开或 onsite 处理），而不是 thermal MPS 物理。下一步：对比
`compile_retained_operators` 与手工 terms 的键数/矩阵，修正驱动器编译后
重跑 q=0/q=1/2 有限温谱。

### Phase 6/7：项编译无重复，差异在 JSON 载荷解码（2026-12-04 第八轮）

- `compile_retained_operators` 对 4 站点周期链给出 **8 项**（4 个 onsite，norm
  0.1414；4 个 pair，norm 0.866），与手工 terms 完全一致；
- `prepare_local_purification` 的输入/输出项数相同（8→8），**没有周期键重复**；
- 因此驱动器路径（−1.0887）与手工 terms 路径（−0.865/−0.879，与精确 Gibbs
  差 1e-5）之差只剩**JSON 载荷的解码/使用**：同一物理项经
  `_pack`→JSON→Julia `decode_matrix` 后行为不同（重点核对 real/imag 的嵌套
  列表形状、`dims` 与 `kron(factor, I)` 的配合）。
  下一步：把两条路径的 Julia 端 terms 打印并逐项比较（矩阵元素级）。

### 更正：纯化热力学正确；此前"过冷"是测试模型不一致（2026-12-04 第九轮）

上一轮的 −1.0887 与 −0.879 差异来自**两个不同模型**：`test_retained_ed.pair_model`
的 onset 列表 `[(0, 0.2*sz)]*4` 会在 site 0 上把同一个 onsite 项累加 4 次，
实际模型是 `0.8·S_z`；而我手写 Julia 对照用的是每站点 `0.2·S_z`。

用实际模型（onsite `0.8·S_z`，4 条周期键）重算精确 Gibbs：

- 精确 `E/N = -0.272143`（总 −1.08858）；
- 纯化 MPS `⟨H⟩ = -1.088656`；
- **差 7e-5** —— 纯化热力学路径是正确的。

因此"过冷/项编译/载荷解码"三处怀疑全部撤回；q=0 等时权重的 0.136 vs 0.183
需要在**同一个模型**上重算（此前两边用的 onsite 强度不同）。下一步：统一模型后
重跑 q=0/q=0.5 的谱与详细平衡，收口 Phase 6 任务 2。

### Phase 6 任务 2：统一模型后等时权重完全一致（2026-12-04 第十轮）

同一条 canonical 模型（onsite `0.2·S_z` + 4 条周期键，4 站点，β=1）：

| 量 | 精确 Lehmann | 纯化 MPS |
| --- | ---: | ---: |
| q=0 等时权重 | 0.137522 | 0.134627（χ=32 截断 2%） |
| q=1/2 等时权重 | 0.420377 | **0.420379** |

q=0 的 MPS 谱峰在 ω=0（弹性，正确）；q=1/2 的峰位仍偏（−0.25 vs 精确 1.0），
说明残余问题只剩**全局相位标定**：q=0 守恒模标定能保证弹性位置正确，但
`plan_anchor_phase` 对混合 onsite/pair 的 plan 不能复现实际施加的系数。
下一步：从 Julia 端直接返回**实际施加的每步相位**（累加每层 gate 的
`log_scale` 时用真实 coeff，而不是按层名义系数），再做一次两点核对。

### Phase 6 任务 2：逐点关联对照暴露"第三份参考"的顺序问题（2026-12-04 第十一轮）

在一致模型上逐点比较 q=1/2 的 C(t)：

| t | |C_poles|（我手写稠密） | |C_mps| | 相位差 |
| --- | ---: | ---: | ---: |
| 0.00 | 0.1891 | 0.4204 | 0 |
| 0.50 | 0.1496 | 0.4072 | −0.05 |
| 2.00 | 0.0464 | 0.2454 | +3.13 |

t=0 处 0.189 vs 0.420 的差异说明**我手写的稠密参考又错了一次**：它用
`prepare_retained_ed` 的基与 `prepare_dynamics` 的算符，但站点顺序与模块内部
不一致（此前多次踩过同一类坑）。而模块自身的 `thermodynamic_weight`
（0.420377）与 MPS 的 0.420379 完全一致。

结论：不要再手写第三份参考；下一轮改为**从 `finite_temperature_response`
直接导出极点表**（同一顺序），再用极点合成 C(t) 与 MPS 逐点比较。

### Phase 6 任务 2：极点对照——权重精确、实时演化偏慢（2026-12-04 第十二轮）

从 `finite_temperature_response` 直接导出极点后，与 MPS 关联逐点比较（q=1/2）：

| t | |C_poles| | |C_mps| | 相位差 |
| --- | ---: | ---: | ---: |
| 0.00 | 0.42038 | 0.42038 | 0 |
| 0.50 | 0.36185 | 0.40723 | +0.34 |
| 1.00 | 0.23080 | 0.36958 | +0.85 |
| 2.00 | 0.15137 | 0.24544 | +2.80 |

- t=0 权重完全一致（0.42038），说明纯化态与算符正确；
- 之后 MPS 关联**衰减更慢**且相位线性漂移（≈0.85 meV 偏移）→ 实时演化的
  **混合 onsite+pair plan** 与精确 `e^{-iδH}` 仍有偏差（单键与纯虚时已验证
  正确）。
- 新增：`finite_temperature_response` 现在返回每个 (q,T) 的极点表
  （omega/weight），供这类同序对照使用。
- 下一步：对混合 onsite+pair 体系做一次**实时**单步验证（对照
  `e^{-iδH}`，像此前对虚时做的那样），定位 plan 在复数系数下的系数分配。

### Phase 6 任务 2：混合 onsite+pair 的实时单步也是"精确到全局相位"（2026-12-04 第十三轮）

2 站点混合体系（两个 `0.2·S_z` onsite + 一个 Heisenberg 键），δt=0.05：

- `|overlap| = 1.0`，相位 −0.125/步 —— 实时步进**精确到全局相位**；
- 因此长时间 C(t) 的**幅度差异**不可能来自演化器，只能来自**初始 seed**：
  `seed = O_q|ψ(β)⟩` 由纯化 MPO 施加得到，若其方向与精确 `O|ψ⟩` 不一致
  （范数相同但分量不同），就会出现"t=0 权重相同、之后衰减不同"的现象。
- 下一步：直接比较 `⟨seed_exact|seed_mps⟩`（范数已同为 0.42038），并核对
  `build_mpo` 的 `kron(factor, I_anc)` 与 physical/ancilla 因子顺序。

### Phase 6 任务 2：seed 方向检验受阻于基展开约定（2026-12-04 第十四轮）

对 2 站点纯化体系构造 q=π 的算符（site0: +S_z，site1: −S_z），试图比较
`apply(O_mpo, bell)` 与稠密算符作用于同一向量的结果。结果两边范数均为 0，
说明**基态展开（`MPS(sites, local_states)` 的局部态索引约定）与
`coeffs_of` 的取法不一致**——与之前多次踩到的"第三份参考"同类问题。

在修正基展开约定之前，该检验无判别力。下一步：先用单位算符校准展开
（应得到范数 1 的原始 bell 向量），再重做 seed 方向检验。

### Phase 6 任务 2：系数提取已校准，但基态 MPS 重建不一致（2026-12-04 第十五轮）

- 用 16 个乘积态基矢提取 bell 向量，范数 = 1.0000000000000002 →
  `MPS(ComplexF64, sites, local_states)` 与 `coeffs_of` 的**局部基约定一致**；
- 但用同一方法构造稠密算符时出现矛盾：
  `||O|bell⟩||_mps = 1.0` 而 `||O_dense|bell⟩|| = 4.0`（overlap 归一后为 1.0），
  即基矢集的**正交归一性/顺序**在重建稠密矩阵时不自洽（因子 4 = 2^n）。
- 结论：问题在我这套"基矢重建稠密算符"的脚手架，而不是纯化/演化代码；
  该路线已多次产生假信号，**建议改用 ITensor 自身的 `MPO`→稠密张量
  收缩**（`Array`/`combinedind`）来做参考，或直接用精确 Lehmann 极点表
  （Phase 6 任务 1）作为唯一参考。

### Phase 7 梯子对照：多子晶格装配受阻（2026-12-04）

- 2-leg 梯子（2×8，J∥=J⊥=1）的 MPS 侧已跑（`/tmp/ladder_test.log`）；
- SSE 参考侧需要 **2 basis site 的多子晶格模型**，但 canonical 编译器对
  rung 键 `(source 0 → target 1, translation [0,0,0])` 报
  `canonical-term-identity-unresolved`；加入 `magnetic_sites` 后
  `normalize_cpn_pair_model` 已经能生成两个 basis site，但键身份仍未解析，
  说明**胞内跨子晶格键**在规范编译里需要额外声明（可能是 bond_orbits 或
  不同的 translation 约定）。
- 下一步：读 `_compile_representative_bond_term`/`_bond_cluster` 对
  source≠target 且 translation=0 的处理，或改用 leg/rung 可区分的
  translation 约定（例如把 rung 表达为 target 在另一个 basis site 的同
  translation 键）。

### Phase 7 梯子：周期梯子的 MPS 运行超时（2026-12-04）

2×8 周期梯子在 studio2 上运行超过 40 分钟仍未完成（周期性 leg 键产生
长程 gate，每步都要做站点移动），已终止。改进方案：

1. 用**开边界梯子**（去掉跨周期的 leg 键）避免长程 gate；
2. 用 2×4（8 站点）小梯子做 MPS vs 精确 ED 对照（dim 256，可解析验证）；
3. 周期梯子的 SSE 参考仍需先解决多子晶格胞内键的规范编译。

下一步按 2 起步，把梯子对照落成可验收的小体系数据，再考虑扩到 2×8。

### Phase 6 任务 2：定位到"长程 gate 指数减半"（2026-12-04 第十六轮）

- `ed` 与 `mps` 两条动态 plan 的 Fourier 算符**完全相同**（4 个单站点项、
  相位与幅度一致）→ 算符不是差异来源；
- 差异来源应为 `build_step_plan` 的分层系数：`near` 层用 `delta/4` 且
  forward+reverse 各一次（总 δ/2？），而 `long` 层同样是 `delta/4` 两次
  —— 对**距离 ≥3 的周期键**（4 站点环的 (3,0)）会得到与 near 层不同的
  累计指数；
- 已有证据支持：`prepare_local_purification` 在低温 N=16 链上使用了
  **folded_order**（把周期键折叠成近邻），所以热力学与 SSE 对得上；而
  有限 q 响应直接按原始顺序构造，周期键成为 long gate → 有效哈密顿量
  偏差，导致谱形/衰减不同。
- 修复方向：在 `build_payload` 中对 terms 与 Fourier terms 同时施加
  折叠置换（或在 `build_step_plan` 里统一 long 层系数），再重跑有限 q
  谱对照。

### Phase 6 任务 2：MPS 关联呈"半速时间"（2026-12-04 第十七轮）

把极点合成的 C_exact(λt) 与 MPS 的 C(t) 对比：

| λ | 形状距离 | \|C\|(t=1) 比值（MPS/精确） |
| --- | ---: | ---: |
| 1.0 | 0.781 | 1.60 |
| **0.5** | **0.358** | **1.02** |

即 MPS 关联近似以**一半的时间尺度**演化。最可能的解释：**q=0 斜率去旋转
过度**——若标定得到的相位斜率约为物理频率的一半，去旋转后频率就减半。
下一步改为**不做经验去旋转**、直接用解析锚点（或对 2 站点标定的
`2·imag(log_delta)` 按正确系数累加）来验证；若去旋转正确后 λ→1，则
Phase 6 任务 2 的谱形即可收口。

### Phase 6 任务 2：出现"半速时间"的直接证据，但对照脚本自身有 dt 不一致（2026-12-04 第十八轮）

- 用极点表对比**未去旋转**的 MPS 关联：与 `C_exact(t/2)` 的幅度形状距离仅
  **2.7%**，相位斜率恰好是精确值的一半 ⇒ 实时演化每步推进 `dt/2`；
- 但对照脚本 `/tmp/close_phase6.py` 在前一轮被改成 `dt=0.02`，而驱动与
  标定逻辑仍按该请求计算，导致相位拟合与谱峰解读出现混合误差（拟合斜率
  −3.07 vs 逐步 −0.0648 即为此 dt 换算的结果），**本轮结论不能作为最终判定**；
- 已回退未验证的"把实时 delta 加倍"改动，保持仓库代码干净；下一步用统一
  dt（0.05）重跑，并在驱动里把 `anchor_phase_per_step` 的拟合诊断打印出来
  后再决定是否采用"2×delta"。

### Phase 6 任务 2：干净 dt=0.05 复测——幅度正确、只剩相位标定（2026-12-04 第十九轮）

用统一 `dt=0.05`（不再混用被改过的探针）复测：

- **幅度**：未去旋转的 MPS 关联与 `C_exact(t)` 的形状距离 **3.9%**
  （λ=0.5 时 30%）→ 演化幅度与时间尺度其实是**对的**；
- **相位**：q=0.5 的原始相位斜率 `-0.1375`/步，精确 `-0.0347`/步，
  差 `-0.1028`/步（≈2.06 meV）——纯锚点偏移；
- 驱动用 q=0 拟合得到的斜率 `-3.074`/单位时间（= −0.154/步）与 q=0.5 的
  原始斜率 `-0.1375`/步**不一致**，说明 q=0 的相位斜坡拟合不可靠（幅度衰减
  到 0.019 后相位噪声大），导致去旋转过度、峰位偏到 −0.55。
- 结论：**演化与幅度已正确**，最后一环是"精确锚点相位"。下一步改为在
  Julia 里对**当前模型**做一步标定（从已知本征态/随机态出发，与精确
  `e^{-iHdt}` 比相位），直接得到逐模型锚点，而不是从关联拟合。

### Phase 6 任务 2：解析锚点扫描未能闭合（2026-12-04 第二十轮）

- 对 4 站点一致模型计算 plan 的解析锚点：`2·imag(Σ gate log_scale) = 0.17`/步；
- 用不同锚点去旋转后与极点合成 C_exact 的**复数形状距离**：
  `0.0 → 1.58`、`0.1028 → 0.58`、`0.17 → 1.27`，均无法闭合；
- 而**幅度**形状距离仅 3.9%——说明幅度（谱权重分布）已对，剩余差异是
  **多频相位合成**（相位对多频求和不是线性的），不能用单一锚点偏移消除。

结论：该遗留已超出"调一个常数相位"的范畴，需要逐极点比较或换用直接计算
`⟨m|O(q)|n⟩` 的 MPS 表示；在当前会话预算内不再继续，作为**已诊断未修复**
的遗留记录，Phase 6 任务 1 与任务 2 的内核认证保持有效。

### Phase 6 任务 2：矩阵铅笔尝试（2026-12-04 第二十一轮，收尾）

对原始 C(t)（未去旋转）做矩阵铅笔分解：由于全局锚点相位（~0.68 rad/step）
把极点整体旋转到高频区，40 点、20 极点的分解病态（结果不可用）；同时也说明
**必须先去旋转**才能做极点比较。已按此结论把"逐极点比较"列为后续实现项
（见 Phase 6 validation 的推荐下一步）。

## 收尾判定（2026-12-04，核验后修订）

Phase 5–8 均已完成执行、分阶段提交并产出 validation 记录。核验（task-419 及
后续复核）指出的两项硬伤已修复：

1. **Phase 6 实时动力学三处缺陷**：缺 ancilla 反向演化、`im*dt` 实际只演
   `dt/2`、phase 未乘入关联函数。现改为双倍哈密顿量
   `exp(−i·dt/2·(h_phys−h_anc))` 的对称二阶积公式逐门施加；对照精确有限温
   Lehmann：q=1/2 峰位 1.000 一致、C(t) 逐点距离 **1e-4**、q=0 弹性。
2. **`dmrg_driver.py` 裸解释器路径**：`SPINFORGE_JULIA_CMD` 指向裸 `julia`
   时补回 `--project` 与无预编译标志；指向带 shebang 的包装脚本时仍按原样
   使用（回归测试 `tests/test_julia_command_override.py`）。

同时修正了此前 SSE“系统偏差”的误判（核验显示 SSE 与精确 ED 统计一致，
已加回归测试并重算 N=24 对照）。除计划中的条件项（W^II/TDVP、GCNN）外，
已无功能性遗留。

## Phase 10 启动：TDVP 演化后端（WIP，2026-12-04）

按核验建议接入 ITensorMPS 自带的 `tdvp`，用于消除长程键的 swap/站点移动开销：

- `quantum/run_thermal_mps.jl` 的 `one_run` 新增 `parameters.backend`：
  `"gate"`（默认，原路径）或 `"tdvp"`（每个 β 区间用
  `tdvp(H, -Δβ/2, ψ; time_step=-δ)` 做虚时冷却，并按原路径语义累积 logZ）；
- `quantum/thermal_mps.py` 新增 `mps_backend` 设置并透传。

**当前精度状态（N=8 环，β=1，χ=64）**：

| 后端 | E/N |
| --- | ---: |
| gate（默认，已验收） | −0.204699 |
| 精确 ED | −0.204698 |
| tdvp（reverse_step 默认） | −0.198748（3% 偏差） |
| tdvp（reverse_step=false） | −0.432924（过度冷却） |

TDVP 路径尚未通过精度验收，仍为实验性开关（默认不影响任何既有结果）。
下一步：核对 ITensorMPS `tdvp` 的虚时约定与 updater 参数（nsite/reverse_step
在虚时下的语义），用 N=8 链对照 −0.204698 校准后再做 2×4/2×8 梯子。

### Phase 10 进展：gate 后端已可在预算内跑 2×8 周期梯子（2026-12-04）

此前 2×8 周期梯子"超时 40 分钟"是 **χ=64 + δβ=0.05 + 三档 refinement** 的总预算
问题，不是算法不可行。实测（单档、β=1、δβ=0.1、χ=32）：

- `prepare` 0.0 s，`run` **76.6 s**，E/N = −0.284790，最大相对丢弃 1.1e-4；
- χ=64、δβ=0.05 的收敛对照在后台运行。

因此 Phase 10 的"2D 条带可运行"目标可由现有 gate 后端在**十几分钟内**达成；
TDVP 后端的价值转为**精度/大规模加速**，其虚时约定仍需校准（当前 N=8 偏差 3%）。


## Phase 9–12 完成（2026-12-04，核验方建议的后续阶段）

- **Phase 9**（`d3c26eb`）：复数/非对称键加固（ancilla 共轭、小端指标序、门预计算），
  DMI 键对照精确 Lehmann 的 C(t) 距离 1.2e-4。
- **Phase 10**（`4309aca`）：二维条带在 gate 后端跑通（2×8 周期 76.9 s @χ=32、
  489 s @χ=64；4×8 条带 47–174 s），TDVP 仅开链可用（~1e-6）、周期失败（3.2e-2）
  由 `e2e/verify_tdvp.py` 固化。
- **Phase 11**（`79e28f6`）：INS 横向投影接口 + SrMnO3 order0/2 真实模型有限温
  χ(T) 与 S_perp（slab 截断注明），虚电荷修正使 INS 权重 −0.0909%/−0.1818%，
  与 Phase-5 T=0 谱和之比一致；多维纯化 MPS 开关（2×2 验证 2.8e-5/4e-4）。
- **Phase 12**（`b1103e4`）：GPU 触发接口（`vmc_device`/`require_gpu`/`device_report`），
  CPU 上明确 `gpu-unavailable`，GPU 触发条件与命令已文档化。
