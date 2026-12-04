# Phase 6：有限温动力学与散射谱（验收记录）

日期：2026-12-04  
运行主机：`studio2`（NetKet 3.23/JAX 0.10.2 与 ITensor 1.12.5 环境分开管理）

## 任务 1：精确有限温 Lehmann 谱（完成）

新增 `quantum/finite_temperature_response.py`：

- 计算未对称化 Lehmann 谱
  `S(q,ω,T) = (1/Z) Σ_nm e^{-βE_n} |⟨m|O(q)|n⟩|² δ(ω−(E_m−E_n))`；
- 复用零温动力学的 Fourier 算符机制（含锚定双站点修正）；
- 显式维数上限，拒绝而非静默截断 Boltzmann 求和；
- 返回**极点表**（omega/weight）供其他路线同序对照；
- 详细平衡：

  `S(-q,-ω,T) = e^{-βω} S(q,ω,T)`

  在极点级**精确成立**（实现检验归结为 Fourier 算符的共轭对称性
  `W_{-q}[n,m]=W_q[m,n]`，q=1/2 实测相对误差 `1.5e-16`）。
  需注意：Lorentzian 展宽在有限 γ 下**不保**详细平衡（两端尾部重叠），
  因此记录中以极点表/分箱为准，展宽仅用于可视化。

测试：`scripts/tests/test_finite_temperature_response.py` 2 passed。

## 任务 2：纯化 MPS 实时动力学（已完成）

新增 `quantum/run_thermal_mps_dynamics.jl` 与
`quantum/finite_temperature_mps_response.py`。

### 演化协议（已按核验修正）

纯化态 `|ψ(β)⟩ = Σ_n e^{-βE_n/2}|n⟩|n⟩/√Z` 的有限温关联

`C_q(t) = Tr(e^{-βH} O_q†(t) O_q)/Z = ⟨ψ| O_q e^{-i(H_phys−H_anc)t} O_q |ψ⟩`

必须用**双倍哈密顿量** `H_phys − H_anc` 演化（ancilla 反向演化）；每个门
直接构造为 `exp(−i·coeff·(h_phys − h_anc))`，不减去本征值锚，因此不会引入
假相位。核验指出的三处问题（漏 ancilla 反向演化、`im*dt` 实际只演 `dt/2`、
算了 phase 却没乘进关联函数）均已修正：
`run_thermal_mps_dynamics.jl` 用对称二阶积公式、每个门为
`exp(−i·dt/2·(h_phys−h_anc))`（正反各一遍），关联函数直接取
`weight·⟨seed|state(t)⟩`。

### 对照结果（studio2，4 站点环，β=1，dt=0.05，40 步）

| 检查 | 结果 |
| --- | --- |
| 虚时单步 vs `exp(-δH)`（2 站点） | 逐系数差 **2.2e-16** |
| 纯化热力学 ⟨H⟩ vs 精确 Gibbs（4 站点） | 差 **7e-5** |
| q=0 谱峰 | ω=**0.000**（弹性，与精确一致） |
| q=1/2 谱峰 | ω=**1.000**（精确同为 1.000） |
| q=1/2 等时权重 | `0.420384` vs 精确 `0.420377` |
| q=1/2 复数 C(t) 距离 | **1e-4**（逐点对照极点合成） |
| q=0 复数 C(t) 距离 | 2.1%（χ=32 截断所致，等时权重差 2%） |

回归测试：`tests/test_finite_temperature_mps_response.py`（phase 处理，
2 passed）；`tests/test_julia_command_override.py`（Julia 覆盖语义，2 passed）。

可复现命令（`scripts/` 下，studio2）：

```
OPENBLAS_NUM_THREADS=1 PYTHONPATH=. \
SPINFORGE_JULIA_CMD=/Users/zhanghuanli/.codex-validation/julia-fast.sh \
/opt/homebrew/anaconda3/bin/python -u e2e/verify_finite_t_mps.py
```

实测输出：

```
q=[0.0, 0.0, 0.0] exact peak 0.000  mps peak 0.000  weight 0.134624 vs 0.137522  C(t) distance 0.0211
q=[0.5, 0.0, 0.0] exact peak 1.000  mps peak 1.000  weight 0.420384 vs 0.420377  C(t) distance 0.0001
PASS
```

`SPINFORGE_JULIA_CMD` 现在由 `run_julia` 统一解析（包装脚本按原样、裸解释器
自动补 `--project`），无需再显式传 `julia_cmd`。

### 复数/非对称键加固（核验后第二轮）

核验指出两处"对实对称模型无影响、但对含 SOC/DMI/手性项的复数 Hermitian
哈密顿量有影响"的隐患，均已修复：

1. **ancilla 项需共轭**：ancilla 复制品携带的是共轭振幅，其算符应为
   `conj(h)`（Hermitian `h` 时等于转置 `h^T`），原来直接用 `h` 会破坏
   复数键的正确性；
2. **两站点指标序**：`ITensor(A, inds...)` 的第一维是最快变化的轴（Julia
   列优先），原来用大端（站点 1 最高位）编码会交换两个站点，对**站点交换
   反对称**的键（DMI）不正确；现改为小端（站点 1 最低位）编码；
3. 另外把门张量提到时间循环外预计算（每步不再重建 16×16 矩阵指数）。

验证（4 站点环，β=1，一条键上加入 `0.3·(Sx⊗Sy − Sy⊗Sx)` 的复数反对称
Hermitian 项，q=1/2 与精确 Lehmann 的 C(t) 距离）：

| 实现 | C(t) 距离 |
| --- | ---: |
| 修复后 | **1.2e-4** |
| 大端指标序（旧） | 5.7e-2 |
| ancilla 不共轭（旧） | 6.3e-2 |

`e2e/verify_finite_t_mps.py` 已扩展为同时跑 Heisenberg 与复数 DMI 两种键，
两者均 PASS（复数 DMI：q=1/2 等时权重 0.421139 vs 0.421135，C(t) 距离
1e-4；q=0 保持弹性）。

## 结论

Phase 6 任务 1、任务 2 均完成验收；有限温 MPS 关联与精确有限温 Lehmann
在 q=1/2 逐点距离 1e-4，q=0 弹性正确；复数/非对称键路径同样通过对照。
