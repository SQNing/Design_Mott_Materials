# Phase 1：有限温 MPS 共享 Swap 层与 O(1) 正交中心范数优化

日期：2026-12-04  
运行主机：`studio2`（Julia 1.12.5 / ITensorMPS，BLAS 4 线程，Julia 1 线程）

## 改动摘要

- [run_thermal_mps.jl](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/run_thermal_mps.jl)：
  1. **共享 Swap 层的对称二阶 Suzuki-Trotter 分解（`build_step_plan` / `evolve_step!`）**：将距离为 2 的次近邻门按 `mod(i-1, 4)` 分为两组互不相交的砖墙层（`nnn_a` / `nnn_b`），每组用一次共享单层相邻 swap 转为严格相邻门；当最中间层内各门互不相交时合并为单次 $\Delta\beta/2$ 演化，减少约 50% 的总 SVD 与约 75% 的次近邻站点移动。
  2. **轻量定向相邻 Swap（`swap_adjacent!`）与 O(1) 正交中心范数**：替代重型 `ITensorMPS.movesites`，交替左右扫描方向，直接用正交中心单张量计算范数与归一化，消除每门前后多余的全链 `norm(psi)^2` 和 `normalize!(psi)`。
  3. 完整保留原有截断损失、范数一致性、实/复算术路径与检查点语义契约。

## 回归测试（studio2）

- `test_thermal_mps.py`：14 passed
- `test_charge_mps.py`：18 passed
- `test_mps_runtime.py`：9 passed（含完成态恢复、篡改拒绝、真实进程 kill 中断恢复与检查点语义测试）
- 合计 **41 passed, 0 failed**。

## 优化前后受控对照（studio2，同参数同主机）

### 1. N=4 自旋-1 周期链（`maxdim=81`, `beta_step=0.05`, `cutoff=1e-13`，对照 81 维精确 Gibbs 热迹）

| $\beta$ | 物理量 | 旧实现误差 | 新实现误差 | 新旧状态 |
| ---: | --- | ---: | ---: | --- |
| 0.5 | $E/N$ | `4.832e-6` | `1.055e-5` | ok / ok |
| 0.5 | $C/N$ | `3.090e-6` | `2.306e-6` | ok / ok |
| 0.5 | $S/N$ | `7.402e-7` | `4.905e-7` | ok / ok |
| 1.0 | $E/N$ | `1.539e-7` | `7.556e-6` | ok / ok |
| 1.0 | $C/N$ | `9.746e-6` | `2.026e-5` | ok / ok |
| 1.0 | $S/N$ | `8.537e-6` | `9.173e-6` | ok / ok |

### 2. N=16 自旋-1 周期折叠链（`maxdim=64/128`, `beta_step=0.05`, `cutoff=1e-12`，实数 QN 路径）

| 指标 | 旧实现 | 新实现 | 变化 |
| --- | ---: | ---: | --- |
| 总区域耗时 | `103.028 s` | `59.743 s` | **1.72× 提速** |
| `site_moves` | `64.174 s` | `25.398 s` | **2.53× 提速（-60.4%）** |
| `factorization` | `26.319 s` | `19.488 s` | **1.35× 提速（-26.0%）** |
| $\beta=1.0$ 最大单次截断损失 | `2.050e-5` | `1.677e-5` | **-18.2%** |
| $\beta=1.0$ 三轮累计截断损失 | `[1.05e-3, 1.15e-3, 1.67e-4]` | `[6.82e-4, 5.81e-4, 1.32e-4]` | **-21% ~ -49%** |
