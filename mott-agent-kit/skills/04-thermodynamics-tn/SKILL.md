---
name: 04-thermodynamics-tn
description: 计算 E(T)、C_v(T)、χ(T) 与 T_N；用 L·ρ_s 交点而非 χ 峰位定 T_N，并做有限尺寸外推；含 g² 与能量常数约定。
---

# 04 — 热力学与 T_N

**阶段**: S4a
**触发**: 需要有限温热力学、磁化率或 Néel 温度 T_N。

## 输入 / 输出

输入：`effective_model.json` + `supercell_shape` + 温度网格 + 求解器选择（03）。
输出：`{E(T), C_v(T), χ(T), ρ_s(T), T_N}` + 误差 + 有限尺寸说明。

## 工作流

1. **高温锚**：小簇上跑精确 ED/TPQ（`quantum.thermal_driver`），验证
   `T ≫ J` 的极限；用于校核 QMC 的常数项处理。
2. **大尺寸**：无阻挫 2D/3D 用 DSQSS：
   ```python
   from quantum.dsqss_driver import solve_dsqss
   result = solve_dsqss(model, {
       "supercell_shape": [L, L, L], "temperatures": temperatures,
       "processes": 8, "dsqss": {"nset": 10, "npre": 200, "ntherm": 300,
                                 "nmcs": 300, "seed": 7}})
   ```
   或经研究层：`run_calculation({... "capability": {"solver_id": "quantum-dsqss-dla"}})`。
3. **T_N 判据（必须）**：取 `L·ρ_s(T)`（DSQSS 的 `spin_stiffness`）在
   L=4,6,8,(10) 的交点；交点随 L 外推
   `T_cross = T_N + a·L_eff^{−1/ν}`（3D Heisenberg ν=0.711）。
   **禁止**用 χ(q=0) 峰位外推（峰在 ~1.2–1.4 T_N 且不收敛）。
4. 报告 `E/N`、`C_v`、`χ`（注明 `χ_moment = g² χ_spin`）、`ρ_s`、T_N ± 误差。
5. 用 `C_v` 峰、`S(q)` 峰做辅助判据（不单独作为 T_N）。

## 脚本与校验

```bash
cd spinforge/translation-invariant-spin-model-simplifier/scripts
# SrMnO3 3D：chi 曲线 + L*rho_s（输出 scaling.json）
SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_scaling.py \
  --model .../order0/effective_model.json --sizes 4 6 8 --outdir /tmp/scaling
# 已有验证记录：docs/superpowers/validation/2026-12-04-phase13-dsqss/
```

## Fail-closed 条件

- χ 峰位外推 T_N → 拒绝并改刚度判据；
- 周期方向 L=2（双键假象）→ 拒绝用于标度；
- 能量常数约定未写清（pair 常数、onsite 丢弃、g 因子）→ 报告不能发布；
- 无误差棒/无独立对照 → 标 `inconclusive`。

## 验收标准

- `L·ρ_s` 交点随 L 单调、外推稳定；E/N 与 TPQ/ED 在 2σ 内一致；
- 报告包含温度网格、seed、误差与有限尺寸说明。

## 已知限制

- DSQSS 只覆盖无阻挫 XXZ(+D,h)；DMI/阻挫体系改 ED/MPS/VMC 小簇；
- 有限尺寸外推误差 ~0.1 T_N 量级，更高精度需更大 L 与更长采样。
