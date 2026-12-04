---
name: 04-thermodynamics-tn
description: 计算有限温 E(T)、C_v(T)、χ(T)、自旋刚度 ρ_s(T) 与 Néel 温度 T_N；强制使用 L·ρ_s(L, T) 交点及有限尺寸外推定 T_N（禁止用均匀 χ 峰位），并写明 g² 与能量常数约定。
---

# 04 — 热力学与相变温度（`T_N`）

**阶段**：S4a
**触发**：需要计算有限温热力学、磁化率或反铁磁相变温度 `T_N`。

## 输入与输出

- **输入**：`effective_model.json`、`supercell_shape`、温度网格及 S3 选定的求解器。
- **输出**：`{E(T), C_v(T), χ(T), ρ_s(T), T_N}` 及统计/系统误差棒与有限尺寸标度说明。

## 工作流

1. **小团簇锚定**：先在 `2×2×2` 或 8 站点链上跑精确 ED / TPQ（`quantum.thermal_driver`），校验高温极限、pair 常数偏移与 `g²` 磁化率归一化。
2. **大尺寸 QMC**：无阻挫 2D/3D 模型用 DSQSS/DLA：
   ```python
   from quantum.dsqss_driver import solve_dsqss
   result = solve_dsqss(model, {
       "supercell_shape": [L, L, L],
       "temperatures": temperatures,
       "processes": 8,
       "dsqss": {"nset": 10, "npre": 200, "ntherm": 300, "nmcs": 300, "seed": 7},
   })
   ```
   或通过统一研究层调度：`run_calculation({... "capability": {"solver_id": "quantum-dsqss-dla"}})`。
3. **强制 `T_N` 判据**：
   - 在真晶格周期编码下计算 `L = 4, 6, 8, (10)` 的 `L·ρ_s(L, T)`（DSQSS 的 `spin_stiffness`）；
   - 求相邻尺寸交点 `T_cross(L1, L2)` 并按 `T_cross = T_N + a·L_eff^{-1/ν}`（3D Heisenberg `ν = 0.711`）外推；
   - **禁止**用均匀磁化率 `χ(q = 0, T)` 的峰位估计 `T_N`（热力学极限下它停在 `~1.2–1.4 T_N`）。
4. 报告 `E/N`、`C_v`、`χ`（注明 `χ_moment = g² χ_spin`）、`ρ_s` 与 `T_N ± 误差`。
5. `C_v(T)` 峰与交错结构因子 `S(Q)` 仅作辅助一致性检查，不单独作为 `T_N` 判据。

## 参考脚本

```bash
cd "${SPINFORGE_SCRIPTS:-spinforge/translation-invariant-spin-model-simplifier/scripts}"
SPINFORGE_DSQSS_ROOT=/path/to/dsqss PYTHONPATH=. python e2e/srmno3_3d_scaling.py \
  --model /path/to/order0/effective_model.json --sizes 4 6 8 --outdir /tmp/scaling
```

## Fail-Closed 条件

- 用均匀 `χ(q = 0)` 峰位外推 `T_N` → 拒绝并改用 `L·ρ_s` 交点。
- 把 `L = 2` 周期团簇纳入有限尺寸标度 → 拒绝（`L = 2` 双键假象）。
- 未写清单位、pair 常数、onsite 丢弃或 `g²` 约定 → 不得发布。
- 缺少误差棒或独立锚点 → 标为 `inconclusive`。

## 验收标准

- `L·ρ_s` 交点随 `L` 平滑收敛；小团簇 `E/N` 与 ED/TPQ 在 `2σ` 内一致。
- 报告记录温度网格、随机种子、MC sweeps、误差棒与有限尺寸不确定度。
