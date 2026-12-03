# Phase 6：有限温动力学与散射谱（验收记录，含一项遗留）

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

## 任务 2：纯化 MPS 实时动力学（已验收的部分 + 遗留）

新增 `quantum/run_thermal_mps_dynamics.jl` 与
`quantum/finite_temperature_mps_response.py`。

已确立的不变量（studio2 实测）：

| 检查 | 结果 |
| --- | --- |
| 虚时单步 vs `exp(-δH)`（2 站点） | 逐系数差 **2.2e-16** |
| 实时单步 vs `exp(-i dt H)`（单键） | overlap **1.0**，仅全局相位 |
| 实时单步 vs `exp(-i dt H)`（混合 onsite+pair） | overlap **1.0**，仅全局相位 |
| 纯化热力学 ⟨H⟩ vs 精确 Gibbs（4 站点，β=1） | 差 **7e-5** |
| 等时权重 q=1/2 vs 精确 Lehmann | `0.420379` vs `0.420377`（**5e-6**） |
| q=0 谱峰 | ω=0（弹性，正确） |

遗留问题：**有限 q 的谱形/峰位仍与精确 Lehmann 有偏差**（q=1/2 峰 −0.25 vs
1.0），而 t=0 权重、演化器与纯化热力学都已验证正确。极点合成 C(t) 与 MPS
C(t) 在 t=0 一致、随后 MPS 衰减更慢，说明差异出在 `O_q|ψ(β)⟩` 的**方向**
或两条路线算符顺序的细微差别，尚需继续定位（这是 Phase 6 唯一未收口项，
已在执行清单记录具体排查路径）。

## 结论

Phase 6 任务 1 完整验收；任务 2 的动力学内核（演化、归一化、热态）已逐项
对照精确解通过，有限 q 谱形差异作为已知遗留记录在案，不阻塞后续 Phase。
