# Mott / 强关联材料计算 Agent 套件

本目录是 `dft2model` + `spinforge` 双仓库之上的**跨仓库 Agent 编排层**：
给出物理铁律、五阶段流程、fail-closed 门禁与技能索引，让外部 Agent 从
Wannier90 数据一路走到可复现的热力学 / 谱学结论，而不是黑盒调用。

- `dft2model`：Wannier90 → 局域多体问题 → Schrieffer–Wolff 下折叠 →
  `canonical-hamiltonian/v1` 有效模型（含 `local-observables/v1` 磁矩算符）。
- `spinforge`：有效模型的求解器层（ED/Lanczos、TPQ、Python SSE、MPS gate+TDVP、
  DMRG、NetKet VMC、C++/MPI DSQSS 基态与热力学、SAC 解析延拓）与验证脚本。

## 1. 生产流程（五阶段，逐阶段 gate）

```text
S0 环境检查      doctor.py（JSON）→ 缺后端则明确报 blocker，不猜
S1 Wannier 导入  wannier90_{hr.dat,win,wout} → intake_spec.json
S2 下折叠        intake_spec.json → effective_model.json（canonical-hamiltonian/v1）
S3 求解器选择    模型属性 + doctor → 明确的 solver_id / backend + 限制声明
S4 物理计算      热力学（04）或 INS（05）；每个数值结论带误差与尺寸
S5 交叉核验报告  独立方法/尺寸对照 ≤2σ（或相对误差）→ validation/ 存档
```

每个阶段只能由对应 skill 执行；**上一阶段 gate 未通过时禁止进入下一阶段**。

## 2. 铁律（fail-closed，任何一条不满足就停）

1. **契约优先**：求解器只接受 `canonical-hamiltonian/v1` 模型（配
   `local-observables/v1` 显式磁矩算符）；输入不是该契约时返回
   `unsupported/invalid_request`，不要自行推测键参数。
2. **局域磁绝缘体前提**：Schrieffer–Wolff 展开要求 Mott 隙远大于
   `|J_eff|` 与 `|t|`。若 `t/U`、`|J_eff|/charge_gap` 超阈值（见 skill 02），
   必须停下报告“超出微扰适用范围”，不得继续输出磁模型结论。
3. **单位约定**：模型能量用输入系数单位（通常 meV）；DSQSS 报告能量含
   pair 常数、**丢弃** onsite 纯标量（电荷参考）；磁矩算符带 g 因子时
   `χ_moment = g² χ_spin`。报告必须写明单位与换算。
4. **周期团簇尺寸**：周期边界下键方向的晶格尺寸必须 ≥3（避免 L=2 的双键
   假象）；DSQSS 原胞编码下 `supercell_shape` 在每个有键方向 ≥4 为默认。
5. **T_N 判据**：禁止用均匀磁化率 χ(q=0) 峰位外推 T_N（它收敛到 ~1.2–1.4 T_N）；
   必须用自旋刚度 `L·ρ_s(T)` 交点、Binder 累积量或交错结构因子标度，并做
   有限尺寸外推（1/ν）。
6. **QMC 限制**：DSQSS/DLA 是符号自由方向环算法——只支持无阻挫几何的
   Heisenberg/XXZ + 单离子各向异性 `D(S^z)^2` + 纵向场 `h S^z`；
   DMI/Kitaev/阻挫/巡游体系必须明确拒绝或换引擎，不能静默丢弃各向异性项。
7. **INS 投影**：q̂ 必须先由倒格基把分数倒格坐标转成笛卡尔再归一化；
   破坏 SU(2)（外场/各向异性）时 `S_perp` 必须包含非对角交叉项 `S^{ab}`，
   只取对角通道会系统性偏差。
8. **SAC 纪律**：解析延拓只用最终退火温度的等温线（Sandvik）采样，噪声模型
   应带 τ-τ 协方差，输出必须给误差棒；欠定时以谱矩（总权重、一阶矩）而非
   峰位作定量判据。
9. **交叉核验**：每个材料级数值结论至少与一个独立方法/尺寸对照（ED、TPQ、
   Python SSE、MPS）；无对照时只能标 `inconclusive`。
10. **范围**：**不做 DMFT/TRIQS**（用户决定）；费米子/Hubbard 体系若将来扩展
    只考虑 ALF 类格点 DQMC。当前套件只面向由 II 型微扰展开得到的局域磁模型。

## 3. Agent 行为规则

- 开始任何计算前先跑 `python scripts/doctor.py --json`，把 `required_missing`
  写进报告；后端不可用时给出具体环境变量/安装建议，而不是降级静默替代。
- 一次只推进一个 stage；大计算（MPS/DMRG/QMC）用后台任务 + 超时，记录 seed。
- 数值失败先诊断（维度、内存、sign、收敛），不要靠放宽阈值重试。
- 不覆盖用户已有文件；所有产物写到独立工作目录或 `docs/superpowers/validation/`。
- 每个 stage 的产物与命令必须可复现：命令、版本、git commit、机器、seed。
- 物理结论必须带：单位、误差（统计/系统）、有限尺寸说明、适用范围。
- 与既有文档冲突时以本文件与 skill 的 fail-closed 要求为准。

## 4. 快速开始

（命令默认在两个仓库的父目录下执行，例如 `/path/to/soft/{spinforge,dft2model}`。）

```bash
# 0) 环境探测
python mott-agent-kit/scripts/doctor.py --json

# 1) dft2model 端到端示例（公开 Wannier90 数据，SrMnO3）
cd dft2model && python examples/srmno3_mott/run_e2e.py

# 2) spinforge 验证套件（ED/SSE 一致性、DSQSS、SAC、TDVP、交叉项）
cd spinforge/translation-invariant-spin-model-simplifier/scripts
PYTHONPATH=. python -m pytest tests/ -q
```

## 5. 技能索引

| skill | 阶段 | 产物 |
| --- | --- | --- |
| [01-wannier-intake](skills/01-wannier-intake/SKILL.md) | S1 | `intake_spec.json` |
| [02-dft2model-downfolding](skills/02-dft2model-downfolding/SKILL.md) | S2 | `effective_model.json` + diagnostics |
| [03-solver-selection](skills/03-solver-selection/SKILL.md) | S3 | solver/backend 选择 + 限制清单 |
| [04-thermodynamics-tn](skills/04-thermodynamics-tn/SKILL.md) | S4a | `E(T), C_v(T), χ(T), T_N` |
| [05-spectroscopy-ins](skills/05-spectroscopy-ins/SKILL.md) | S4b | `S_perp(q,ω,T)` / SAC 谱 |
| [06-crosscheck-report](skills/06-crosscheck-report/SKILL.md) | S5 | validation README + 交叉核验表 |

## 6. 常用环境变量

| 变量 | 含义 |
| --- | --- |
| `SPINFORGE_SCRIPTS` | spinforge scripts 目录（默认按本 kit 相对路径） |
| `SPINFORGE_JULIA_CMD` | Julia 启动命令（ITensor/MPS/DMRG） |
| `SPINFORGE_DMRG_PROJECT` | Julia 工程（ITensors/ITensorMPS） |
| `SPINFORGE_NETKET_PYTHON` | NetKet venv 的 python |
| `SPINFORGE_DSQSS_ROOT` | 已编译 DSQSS 树（`build/src/dla/dla`） |
| `SPINFORGE_PYTHON` | `dla_pre` 使用的 python（需 numpy/scipy/toml） |
| `SPINFORGE_MPIRUN` | MPI 启动器（默认 `mpirun`） |
| `DFT2MODEL_ROOT` | dft2model 仓库根 |

## 7. 已知陷阱（来自 Phase 1–14 实测）

- **pair 常数**：dft2model 的 pair_matrix 常含 Schrieffer–Wolff 常数项
  （SrMnO3 为 −1.899 meV/键），它属于自旋哈密顿量，必须计入能量。
- **onsite 纯标量**：SrMnO3 为 30720.714 meV/站点（电荷参考），spinforge
  契约会丢弃并记录；不要再加回能量。
- **g² 因子**：模型磁矩算符是 `g·S`，DSQSS 测的是自旋 `m`，χ 比较时乘 `g²`。
- **L=2 双键**：周期方向只有 2 个胞时每条键会被计两次（2-site ring 约定），
  标度研究从 L≥4 开始。
- **MPS 3D 有限温**：受键维/时长限制，3D 用 DSQSS；MPS 适用 1D/2D。
- **SAC 欠定**：τ 点少、β 小时峰位不唯一，必须用谱矩与误差棒判断。
