---
name: 05-spectroscopy-ins
description: 计算 T=0 与有限温自旋动力学结构因子及 INS 截面 S_perp(q, ω, T)：支持精确 Lehmann、纯化 MPS 实时动力学（含复数 DMI）以及 DSQSS S(q, τ) + 协方差白化 SAC/MaxEnt；强制倒格矢极化投影与非对角 S^{ab} 交叉项。
---

# 05 — 谱学与非弹性中子散射（INS）

**阶段**：S4b
**触发**：需要自旋动力学结构因子、INS 散射强度 `S_perp(q, ω, T)` 或谱函数。

## 路线选择

| 场景 | 路线 |
| --- | --- |
| 小团簇精确解 | `quantum.finite_temperature_response`（对角）或 `finite_temperature_tensor_response`（完整 `S^{ab}` 张量） |
| 1D / 准 2D 零温与有限温实时动力学（含复数 DMI） | `quantum.dynamical_response`（`T = 0`：`mps_dynamics.jl`）与 `quantum.finite_temperature_mps_response.mps_finite_temperature_response`（有限温：`run_thermal_mps_dynamics.jl`） |
| 3D 有限温谱（无符号问题） | DSQSS `S^{zz}(q, τ)`（`sf.dat`）+ **SAC**（`quantum/sac.py`，Sandvik 等温线 + `τ-τ` 协方差），辅以 MaxEnt 对照 |
| 经典 / 线性自旋波极限 | Sunny / LSWT（可选，不在核心门禁内） |

## 关键物理核查

1. **倒格矢动量转换**：输入 `q` 为分数倒格坐标（r.l.u.），必须先经 `scattering.reciprocal_basis` / `unit_wavevector(q, reciprocal_lattice)` 转为笛卡尔坐标再归一化 `q_hat`——对六角、单斜、正交等非立方晶格尤为关键。
2. **横向 INS 投影**：
   `S_perp(q, ω) = sum_{a,b} (δ_{ab} - q_hat_a q_hat_b) S^{ab}(q, ω)`。
   - 各向同性无外场模型：`S^{xx} = S^{yy} = S^{zz}` 且非对角抵消，总迹 `Tr(S) = 3 S^{zz}`，而**横向 INS 强度为 `S_perp = 2 S^{zz}`**。
   - 破坏 `SU(2)`（外场、各向异性、DMI）：**必须**设 `include_cross_terms=True`，遗漏 `S^{ab}`（`a != b`）会导致严重系统误差。
3. **`q = 0` 处理**：极化因子在 `q = 0` 无定义，默认报错；仅诊断时允许 `on_zero_q="mean"`。
4. **SAC 纪律**：在最终 Sandvik 等温线上采样（`sac_solve`），用多组独立 QMC 估计 `τ-τ` 协方差（`estimate_covariance`），输出谱误差棒。
5. **逆问题欠定性**：SAC 峰位仅供参考，定量比较必须使用谱矩（总权重与 `<ω>`）及 `χ²/pt`。
6. **DSQSS 通道说明**：`sf.dat` 给出任意自旋 `S` 的纵向 `S^{zz}(k, τ)`；`ck.dat` 的横向 `G(k, τ)` 仅支持 `S = 1/2`。

## 工作流

1. **小团簇精确基准**（可行时优先跑）：
   ```python
   from quantum.finite_temperature_response import (
       finite_temperature_response, finite_temperature_tensor_response)
   from quantum.scattering import finite_temperature_ins

   payload = finite_temperature_ins(model, request, include_cross_terms=True)
   # payload["q_points"][i]["temperatures"][j]["s_perp"] 与 ["cross_terms"]
   ```
   必要时同时对比 `observable_order = 0` 与 `2` 的虚电荷修饰效应。
2. **3D 有限温谱（DSQSS + SAC）**：
   ```bash
   cd "${SPINFORGE_SCRIPTS:-spinforge/translation-invariant-spin-model-simplifier/scripts}"
   SPINFORGE_DSQSS_ROOT=/path/to/dsqss PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \
     --model /path/to/order0/effective_model.json --size 4 --temperature 4.3 --ntau 40
   ```
3. **内置端到端验证脚本**：
   - `e2e/verify_sac.py`（SAC 对精确 Lehmann 谱矩）
   - `e2e/verify_sac_covariance.py`（协方差白化 SAC + 误差棒）
   - `e2e/verify_cross_ins.py`（非对角 `S^{ab}` 张量收缩）
   - `e2e/verify_finite_t_mps.py`（有限温纯化 MPS 实时响应，含复数 DMI）
4. 用 `write_spectrum_table`（CSV）与 `write_ins_json`（JSON）导出 `S_perp(q, ω, T)`，注明通道、`g` 因子、展宽与 SAC 参数。

## Fail-Closed 条件

- 非正交晶格直接对分数坐标 `q` 归一化 → 拒绝。
- `SU(2)` 破缺体系仅用对角近似 → 拒绝并改用 `include_cross_terms=True` 重算。
- SAC 无等温线采样、无误差棒或无独立对照 → 标为 `inconclusive`。
- 未评估尺寸可行性就强跑 3D 有限温 MPS → 停止。

## 验收标准

- 精确团簇：`S_perp >= 0`（展宽尾部容差内）；对角张量项与单分量响应一致；`S^{ab} = conj(S^{ba})`。
- DSQSS + SAC：`χ²/pt` 合理、谱矩与独立路线吻合、动量与温度趋势物理自洽（如反铁磁区角向 `T_N` 软化、`Γ` 点近弹性）。
