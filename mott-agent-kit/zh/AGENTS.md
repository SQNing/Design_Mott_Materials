# Mott / 强关联材料计算 Agent 套件

> 语言：[English](../AGENTS.md) | **简体中文**

本目录是 `dft2model` + `spinforge` 双仓库之上的**跨仓库 Agent 编排层**：给出物理铁律、五阶段门禁流程、环境体检脚本与 6 个模块化技能，让 Agent 从原始 Wannier90 文件一路走到可复现的热力学与非弹性中子散射（INS）光谱结论，而不是黑盒瞎猜。

- **`dft2model`**：Wannier90 紧束缚数据 → 局域多轨道簇问题 → 二阶 Schrieffer–Wolff 下折叠 → `canonical-hamiltonian/v1` 有效模型（含 `local-observables/v1` 磁矩算符）。
- **`spinforge`**：标准模型求解器层（对称/电荷分块 ED 与跨扇区 Lanczos、TPQ、Python SSE、ITensor DMRG 与纯化 MPS（gate / 预热 TDVP）、NetKet VMC、C++/MPI DSQSS 方向环 SSE、协方差白化 SAC/MaxEnt）与端到端验证脚本。

## 1. 五阶段流程（逐阶段门禁）

```text
S0 环境检查      ../scripts/doctor.py --json → 缺后端直接报 blocker，不猜
S1 Wannier 导入  wannier90_{hr.dat,win,wout} → intake_spec.json
S2 下折叠        intake_spec.json → effective_model.json（canonical-hamiltonian/v1）
S3 求解器路由    模型属性 + doctor 报告 → solver_id + 显式限制声明
S4 物理计算      热力学（04）或 INS 光谱（05），每个结论带误差棒与尺寸
S5 交叉核验报告  独立方法/尺寸对照（≤ 2σ）→ 可复现验证报告
```

每个阶段由对应 skill 负责。**上一阶段的 fail-closed 门禁未通过时，禁止进入下一阶段。**

## 2. 物理铁律（Fail-Closed）

1. **契约优先**：求解器只接受通过校验的 `canonical-hamiltonian/v1` 模型（计算磁响应时需配 `local-observables/v1` 磁矩算符）；拒绝畸形输入，不要自行猜测键参数。
2. **局域 Mott 绝缘体前提**：Schrieffer–Wolff 展开要求低能多重态孤立，且电荷隙远大于 `|t|` 与 `|J_eff|`。若 `t/U`、`|J_eff|/gap_Mott` 或多重态能隙未通过 Skill 02 门禁，**必须停止**并报告“超出强耦合微扰适用范围”。
3. **单位与能量常数约定**：能量沿用模型输入单位（通常 `meV`）。两体键矩阵中的常数项（Schrieffer–Wolff `c` 项）属于自旋哈密顿量，必须保留在 `E/N` 中；纯标量 onsite 项（电荷能量参考）按 spinforge 契约丢弃。磁矩算符含 `g` 因子（`m = g·S`）时，`χ_moment = g² χ_spin`。报告必须明确写清单位与换算。
4. **周期团簇尺寸**：周期边界下任意有键方向必须满足 `L >= 3`（避免 `L = 2` 的双键环假象）；DSQSS 有限尺寸标度在每个有键周期方向默认从 `L >= 4` 起步。
5. **相变温度（`T_N`）判据**：**禁止**用均匀磁化率 `χ(q = 0, T)` 的峰位外推反铁磁 `T_N`（3D 下该峰在热力学极限收敛到 `~1.2–1.4 T_N`，而非 `T_N`）。必须使用自旋刚度交点 `L·ρ_s(L, T)`、Binder 累积量交点或交错结构因子标度，并按 `L_eff^{-1/ν}` 外推。
6. **QMC 符号问题边界**：DSQSS/DLA 仅适用于无阻挫的 Heisenberg/XXZ + 单离子各向异性 `D(S^z)²` + 纵向外场 `h S^z`。遇到阻挫几何、DMI、Kitaev 或横向外场时必须明确拒绝 DSQSS（不得静默丢弃项），改走 ED、MPS/DMRG 或 VMC。
7. **INS 极化因子**：分数倒格坐标 `q` 必须先用倒格基转为笛卡尔坐标再归一化 `q_hat`。一旦 `SU(2)` 破缺（外场/各向异性/DMI），`S_perp = Tr((I - q_hat q_hat^T) S)` 必须包含非对角交叉项 `S^{ab}`（`a != b`）。各向同性 Heisenberg 模型中 `Tr(S) = 3 S^{zz}`，而横向 INS 强度为 **`S_perp = 2 S^{zz}`**。
8. **SAC 纪律**：仅在最终 Sandvik 等温线采样（不得混入高温退火快照），使用多组独立 QMC 估计 `τ-τ` 协方差矩阵，输出必须带谱误差棒，定量检验以谱矩（总权重、`<ω>`）而非孤立峰位为准。
9. **独立交叉核验**：每个材料级数值结论必须与至少一个独立方法或小团簇精确解对照（如 ED/TPQ 锚点与 DSQSS 在 `2σ` 内一致）；无独立对照时只能标 `inconclusive`。
10. **适用范围**：本套件面向二阶微扰导出的局域强耦合自旋/多重态模型；巡游金属、重费米子与费米子 DMFT 不在当前范围内。

## 3. Agent 操作规则

- 开局第一步永远先跑 `python mott-agent-kit/scripts/doctor.py --json`，记录 `required_missing`；缺后端时给出具体环境变量或安装指引，不得静默降级替代。
- 一次推进一个阶段；大计算（MPS/DMRG/QMC）必须设超时并记录随机种子 `seed`。
- 数值失败先诊断原因（维度、内存、符号问题、收敛性），禁止通过放宽阈值硬凑通过。
- 所有产物写入独立运行目录，不覆盖用户原始输入；结论必须可复现（命令、git commit、主机、seed）。

## 4. 快速开始

在包含同级 `spinforge` 与 `dft2model` 仓库的父目录下运行（或设置 `DFT2MODEL_ROOT` 与 `SPINFORGE_SCRIPTS`）：

```bash
# 0) 探测本地后端
python spinforge/mott-agent-kit/scripts/doctor.py --json

# 1) dft2model 公开端到端示例（SrMnO3）
cd "${DFT2MODEL_ROOT:-dft2model}" && PYTHONPATH=src python examples/srmno3_mott/run_e2e.py

# 2) spinforge 求解器验证套件
cd "${SPINFORGE_SCRIPTS:-spinforge/translation-invariant-spin-model-simplifier/scripts}"
PYTHONPATH=. python -m pytest tests/ -q
```

## 5. 技能索引

| 技能 | 阶段 | 核心产物 |
| --- | --- | --- |
| [01-wannier-intake](skills/01-wannier-intake/SKILL.md) | S1 | `intake_spec.json` |
| [02-dft2model-downfolding](skills/02-dft2model-downfolding/SKILL.md) | S2 | `effective_model.json` + 强耦合诊断 |
| [03-solver-selection](skills/03-solver-selection/SKILL.md) | S3 | 求解器选择 + 显式限制声明 |
| [04-thermodynamics-tn](skills/04-thermodynamics-tn/SKILL.md) | S4a | `E(T)`、`C_v(T)`、`χ(T)`、`ρ_s(T)`、`T_N` |
| [05-spectroscopy-ins](skills/05-spectroscopy-ins/SKILL.md) | S4b | `S_perp(q, ω, T)` / SAC 谱 |
| [06-crosscheck-report](skills/06-crosscheck-report/SKILL.md) | S5 | 可复现交叉核验报告 |

## 6. 环境变量

| 变量 | 含义 |
| --- | --- |
| `DFT2MODEL_ROOT` | `dft2model` 仓库路径（默认自动探测同级 `../dft2model`） |
| `SPINFORGE_SCRIPTS` | `spinforge/.../scripts` 路径（默认按本套件相对路径自动探测） |
| `SPINFORGE_JULIA_CMD` | Julia 可执行文件或预编译包装脚本（ITensor MPS/DMRG） |
| `SPINFORGE_DMRG_PROJECT` | 含 `ITensors` / `ITensorMPS` 的 Julia 工程目录 |
| `SPINFORGE_NETKET_PYTHON` | NetKet/JAX 虚拟环境的 Python 路径 |
| `SPINFORGE_DSQSS_ROOT` | 已编译 DSQSS 根目录（含 `build/src/dla/dla` 与 `build/tool/dla_pre`） |
| `SPINFORGE_PYTHON` | 供 `dla_pre` 使用的 Python（需 `numpy`、`scipy`、`toml`） |
| `SPINFORGE_MPIRUN` | MPI 启动器覆盖路径（默认使用 `PATH` 中的 `mpirun`） |

## 7. 已知陷阱

- **pair 常数**：`dft2model` 的 pair 矩阵常含 Schrieffer–Wolff 常数偏移（如 SrMnO₃ 为 `-1.899 meV/键`），属于自旋哈密顿量，必须计入 `E/N`。
- **纯标量 onsite 偏移**：电荷能量参考（如 SrMnO₃ 为 `30720.714 meV/站点`）按 spinforge 契约丢弃，不要再加回自旋能量。
- **`g²` 磁化率因子**：模型磁矩为 `g·S`，DSQSS 测的是无量纲自旋 `m`，对比 `χ` 时需乘 `g²`。
- **`L = 2` 周期双键**：长度为 2 的周期方向每条键会被计两次，有限尺寸标度从 `L >= 4` 起步。
- **3D 有限温 MPS**：3D 下键维增长过快，无阻挫 3D 模型请走 DSQSS，MPS 专攻 1D 与准 2D。
- **SAC 欠定性**：`τ` 点稀疏或 `β` 较小时峰位不唯一，定量比较必须看谱矩与误差棒。
