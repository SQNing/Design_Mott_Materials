# Phase 2：有限温 exact / TPQ 公开入口对称性分块

日期：2026-12-04  
运行主机：`studio2`（Python 3.14.6）

## 改动摘要

- 新增 [thermal_sectors.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/thermal_sectors.py)，并在 [thermal_driver.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/thermal_driver.py) 中接通公开路由：
  - 支持 `charge_sectors`（固定总荷 canonical 系综）、`conserved_charges`（全 Gibbs 系综自动枚举全部可行总荷扇区）与 `symmetry_sector`（单 irrep 及含非阿贝尔群的完整 irrep 行分解）。
  - `exact` 路径在每个扇区独立精确对角化并数值稳定合并配分函数、能量、热容、熵、自由能、物理观测量与计算基概率/抽样。
  - `tpq` 路径对小块使用精确对角化、大块使用随机相位 Lanczos TPQ，通过跨扇区配分函数权重与全方差公式合并热力学量，并用留一法 Jackknife 给出跨扇区合并标准误差。
  - 保持 `quantum_method="auto"` + `charge_sectors`/`conserved_charges`（无 `symmetry_sector`）原有 MPS 路由不变。
- 新增 [test_thermal_sectors.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/tests/test_thermal_sectors.py)。

## 验证结果（studio2）

- 回归测试（`test_thermal_sectors.py`、`test_thermal_driver.py`、`test_thermal_trace.py`、`test_charge_mps.py` 非 live 路由）：**56 passed, 1 skipped, 0 failed**。
- 独立基准对照：**N=6 自旋-1 周期链（729 维）**，`Sz` + 非阿贝尔 $D_6$ 分解为 **84 个块、最大块 24 维**，在 $\beta \in \{0.5, 1.0, 2.0\}$ 上与未分块精确热迹的 $E, C, S, \ln Z$ 最大绝对误差为 **`6.217e-15`**。
