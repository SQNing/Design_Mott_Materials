---
name: 05-spectroscopy-ins
description: 计算 T=0 与有限温 INS 结构因子 S_perp(q,ω,T)：精确 Lehmann、MPS 动力学、DSQSS S(q,τ)+SAC/MaxEnt；必须做倒格矢投影与 S^{ab} 交叉项。
---

# 05 — 谱学与 INS

**阶段**: S4b
**触发**: 需要自旋动力学结构因子、INS 强度或谱函数。

## 路线选择

| 情形 | 路线 |
| --- | --- |
| 小簇精确 | `quantum.finite_temperature_response`（单分量）或 `finite_temperature_tensor_response`（完整 `S^{ab}`） |
| 1D/2D 零温/有限温动力学 | MPS 动力学（`mps_dynamics.jl` / `dynamical_response`） |
| 3D 有限温 | DSQSS `S(q,τ)`（`sf.dat`）+ **SAC**（`quantum/sac.py`）或 MaxEnt |
| 经典/自旋波 | Sunny/LSWT（不在本 skill 强制范围） |

## 关键物理（必须检查）

1. **动量投影**：q 是分数倒格坐标，q̂ 必须用倒格基转换到笛卡尔再归一化
   （`scattering.reciprocal_basis` / `unit_wavevector(q, reciprocal_lattice)`）。
2. **横向投影**：`S_perp = Tr((1 − q̂q̂ᵀ) S^{ab})`。
   - 各向同性、无外场：交叉项在收缩中抵消，对角近似即可；
   - 破坏 SU(2)（外场/各向异性/DMI）：必须 `include_cross_terms=True`，
     否则系统性偏差（实测某破缺模型交叉项占总强度 ~63%）。
3. **q=0**：极化因子无定义 → 默认报错；仅在诊断时允许 `on_zero_q="mean"`。
4. **SAC 纪律**：只用最终退火温度的等温线采样；噪声模型带 τ-τ 协方差
   （多 seed 独立 QMC 估计）；报告谱的统计误差棒。
5. **欠定问题**：峰位只是参考；定量用谱矩（总权重、一阶矩）对比精确/独立数据。
6. **DSQSS 通道限制**：`sf.dat` 给纵向 `S^{zz}`（任意自旋，δ=3 因子见下）；
   `ck.dat` 横向 `G(k,τ)` 仅 S=1/2。各向同性 Heisenberg 下总强度 ≈ 3·S^{zz}。

## 工作流

1. 小簇精确对照（先做）：
   ```python
   from quantum.finite_temperature_response import (
       finite_temperature_response, finite_temperature_tensor_response)
   from quantum.scattering import finite_temperature_ins, contract_transverse_tensor
   payload = finite_temperature_ins(model, request, include_cross_terms=True)
   # payload["q_points"][i]["temperatures"][j]["s_perp"] / "cross_terms"
   ```
2. 3D 有限温（DSQSS + SAC）：
   ```bash
   SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \
     --model .../order0/effective_model.json --size 4 --temperature 4.3 --ntau 40
   ```
   输出：`S(K,τ)`、SAC/MaxEnt 谱、谱矩、`q` 扫描表。
3. 验证：`e2e/verify_sac.py`（对精确 Lehmann 谱矩）、
   `e2e/verify_sac_covariance.py`（协方差）、`e2e/verify_cross_ins.py`（交叉项）。
4. 报告 `S_perp(q,ω,T)`（CSV/JSON，用 `write_spectrum_table`/`write_ins_json`），
   注明通道、g 因子、broadening、SAC 参数。

## Fail-closed 条件

- 未做倒格矢投影（直接用分数坐标归一化）→ 拒绝非正交晶格结果；
- 破坏 SU(2) 时用对角近似 → 拒绝并重算交叉项；
- SAC 无误差棒/未用等温线/无独立对照 → 标 `inconclusive`；
- 3D 有限温强行用 MPS 且未说明限制 → 停止。

## 验收标准

- 精确簇：`S_perp ≥ 0`（broadening 尾部容差内）、对角=单分量响应；
- DSQSS+SAC：数据 χ² 合理、谱矩与独立路线一致、q/T 依赖物理自洽（如反铁磁
  区角随 T→T_N 软化、Γ 点近零能）；
- 交叉项：`S^{ab}=conj(S^{ba})`、收缩实且非负。

## 已知限制

- DMI/Kitaev 的 QMC 动力学受符号问题限制（不可用 DSQSS）；
- 3D 单 q/单 T 演示之外，批量 q-T 扫描算力开销大；
- SAC 在低 τ 分辨率下峰位不唯一。
