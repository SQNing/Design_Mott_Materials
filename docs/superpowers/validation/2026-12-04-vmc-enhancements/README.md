# Phase 4：VMC 增强（一般守恒荷、空间对称性、开边界、新试探态与多初态优化）

日期：2026-12-04  
运行主机：`studio2`（NetKet 3.23.0 / JAX 0.10.2 / Python 3.11.16）

## 改动摘要

1. **开边界支持**：
   - [retained_operators.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/retained_operators.py)：`compile_retained_operators` 正式支持 `boundary in {"periodic", "open"}`，开边界跳过越界周期键。
   - [vmc_driver.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/vmc_driver.py)：接通 `boundary="open"` 并在结果中记录 `boundary`。
2. **一般整数守恒荷（`charge_sectors`）**：
   - [netket_sampling.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/netket_sampling.py)：新增 `GeneralChargeConstraint`（含官方 `@dispatch.dispatch` `random_state`）与保持细致平衡的双站点守恒荷重分布规则 `GeneralChargeExchangeRule`。
   - [vmc_driver.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/vmc_driver.py)：经 `product_sectors.charge_labels` + `certify_charges` 认证电荷守恒，并通过 DP 生成合法初始构型池供 Metropolis 链初始化。
3. **空间对称性投影（`symmetry_sector`）**：
   - [vmc_driver.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/vmc_driver.py) 与 [run_vmc_netket.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/run_vmc_netket.py)：认证纯站点置换生成元及 1D 特征标并构造群表，通过 `SymmetrizedAnsatz` 在 log-amplitude 空间对任意底层试探波函数做精确特征标投影。
4. **新试探波函数与多初态优化**：
   - 支持 `mlp`（复数多层感知机，可配 `mlp_hidden_dims`）与 `rbm_modphase`（模长/相位分离实参数 RBM，`holomorphic=False`）。
   - 支持 `vmc_restarts` 多初态独立优化，输出 `restarts` 明细与 `restart_energy_spread`，并择优返回收敛且能量最低的变分态。
- 新增 [test_phase4_vmc_enhancements.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/tests/test_phase4_vmc_enhancements.py)。

## 验证结果（studio2，真实 NetKet 3.23 / JAX 0.10.2）

- `test_phase4_vmc_enhancements.py`：5 passed（开边界对照精确开链 ED、三能级自旋-1 固定 $S_z=0$ 扇区 FullSum 与 Metropolis `GeneralChargeExchangeRule`、$D_4$ 空间对称性投影、`mlp`/`rbm_modphase`、`vmc_restarts=2` 及非法荷/特征标拒绝）。
- `test_retained_vmc.py`：15 passed。
- 合计 **20 passed, 0 failed**。
