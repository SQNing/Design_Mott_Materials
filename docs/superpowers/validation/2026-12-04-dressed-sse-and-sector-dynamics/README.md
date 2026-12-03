# Phase 3：虚电荷修正算符 SSE 估计器与跨 sector 动力学通道

日期：2026-12-04  
运行主机：`studio2`（Python 3.14.6）

## 改动摘要

1. **SSE 实对角双站点修正算符估计器**：
   - [sse_driver.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/sse_driver.py)：展开 `physical_local_terms` 校验并编译实对角 `bond_corrections`（含四阶矩溢出预检）；非对角或复数修正仍明确拒绝。
   - [sse_qmc.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/sse_qmc.py) 与 [sse_multilevel.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/sse_multilevel.py)：在二能级与多能级世界线切片上实现增量更新，支持含 `bond_corrections` 的静态磁矩、Kubo 磁化率、序参量与双点关联测量；无 `bond_corrections` 时保持零额外开销快速路径。
2. **跨 sector Lanczos 动力学通道**：
   - [dynamical_response.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/dynamical_response.py)：新增 `sector_dynamical_response`，在不分配 $d^N$ 完整向量的前提下将完整（含双站点虚电荷修正）傅里叶算符 $O(\mathbf{q})$ 稀疏作用于源扇区基态，按目标守恒荷自动分桶或按 `target_charge_sectors` 显式过滤，分别在各目标扇区运行全重正交化 Lanczos 并合并谱密度与求和规则。
   - [product_sectors.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/product_sectors.py)：在 `prepare_product_ed` / `solve_product_ed` 中接通 `dynamics` 入口，输出结构与 `retained_ed.py` 一致。
- 新增 [test_phase3_dressed_sse_and_sector_dynamics.py](../../../../translation-invariant-spin-model-simplifier/scripts/quantum/tests/test_phase3_dressed_sse_and_sector_dynamics.py)。

## 验证结果（studio2）

- 新增专项测试 `test_phase3_dressed_sse_and_sector_dynamics.py`：**4 passed, 0 failed**（二能级 XXZ 与三能级自旋-1 带 `bond_corrections` SSE 对照精确热迹一致；非对角修正被拒绝；含修正算符的 $S^z$ 同扇区与 $S^x$ 跨扇区 $S_z=0 \to \pm 1$ 动力学对照全空间 ED 谱密度误差 $<10^{-11}$，单通道过滤求和误差 $<10^{-11}$）。
- 相关回归（`test_sse_qmc.py`、`test_multilevel_sse.py`、`test_dynamical_response.py`、`test_dressed_response.py` 非 MPS、`test_cross_sector_properties.py`）：**104 passed, 0 failed**。
