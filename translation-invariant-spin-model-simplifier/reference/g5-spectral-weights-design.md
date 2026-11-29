# G5 谱权重：设计

## 范围

给自旋波后端（LSWT / GSWT）产出 `observables.dynamic.spectral_weights`，即
`S^{αα}(q, ω)` 的折叠谱权重。本文只定契约与算法，不写数值实现。

非目标：本征矢连续跟踪（`eigenvector_continuous_tracking`）不在本文；它依赖这里的
模式编号约定，等 G5a 落地后再单独定。

## 契约

写在 `observables.dynamic.spectral_weights`，形状：

```json
{
  "status": "ok",
  "definition": "S^{alpha alpha}(q, omega) = sum_n |<n|S_q^alpha|0>|^2 delta(omega - omega_n)",
  "polarization": "z",
  "broadening": {"kind": "none"},
  "normalization": "per_mode_weight",
  "q_points": [
    {"q": [0.0, 0.0, 0.0],
     "bands": [
       {"omega": 0.0, "weight": 0.0},
       {"omega": 12.5, "weight": 0.375}
     ]}
  ],
  "sum_rule": {"kind": "static_structure_factor", "values": [0.0, 0.75]}
}
```

约束：

- `bands` 与同一后端的 `dispersion[i]["bands"]` 一一对应，同序；`omega` 必须相等
  （相等指 `|Δ| <= 1e-10 * max(1, |omega|)`），否则视为后端 bug。
- `weight` 是实数且非负；`sum_rule.values[i]` 是该 q 上所有 `weight` 之和，
  即独立的静态结构因子 `S^{αα}(q)`。这一条是自检，不是装饰。
- `broadening` 先只允许 `{"kind": "none"}`；实现展宽时新增
  `{"kind": "lorentzian", "gamma": <meV>}`，且必须把 `broadening` 写进 provenance 摘要。
- `status` 取值 `ok` / `deferred` / `unsupported`，语义与 observables/v1 其他块一致。
  `deferred` 时必须带 `reason`。

## 算法

对每个 q：

1. 组装动力学矩阵 `D(q)`（现有 `_dynamical_matrix_from_blocks`），本征分解保留本征矢。
2. 玻色子基下用 paraunitary 归一化：`v_n† σ v_n = ±1`，`σ = diag(+1, -1)`（粒子-空穴）。
   只保留 `+1` 支。
3. 观测算符 `S_q^α` 在该基下的表示记为 `O_α(q)`。权重
   `w_n(q) = |v_n† σ O_α(q) v_0|²`，`v_0` 是零模（Goldstone）或指定的基态模。
4. `sum_n w_n(q)` 必须等于独立算出的 `S^{αα}(q)`（静态结构因子），容差 1e-8。
   对不满足的 q 点报 `status="unsupported"` 并给出该 q，而不是静默截断。

## 难点：局域标架与相位修饰

`python_glswt_solver.py` 在局域标架里工作，动力学矩阵带 `quadratic_phase_dressing`。
`O_α(q)` 必须用**同一套**相位修饰，否则权重与色散不属于同一个规范，求和规则必然不成立。

因此实现顺序固定为：先把 `S_q^α` 的算符矩阵用现有修饰函数作用一遍，再用求和规则
反查是否一致。求和规则是这一步唯一的判据，不能靠"看起来合理"。

## 分阶段

- **G5a（最小可用）**：LSWT、单一极化、无展宽、单个 q 路径。
  - 铁磁链（已落地，`scripts/lswt/spectral_weights.py`）：`S_q^x` 在极化基态上只生成一个
    磁子并耗尽权重，`S^{xx}(q,ω) = S·δ(ω−ω_q)`，`ω_q = 2|J|S(1−cos q)`。这是唯一无自由
    参数的闭式情形，所以先做它来打通「产出→校验→求和规则」这条链。
  - 反铁磁链（未做）：**验收不能用 `S^{zz}`**。共线 AFM 的纵向通道在 LSWT 阶没有单磁子
    极点（有序矩在领头阶饱和，`S^{zz}` 只剩弹性峰与两磁子连续谱），把 `S^{zz}(q=π)` 当成
    权重目标是错的。正确的验收是横向通道：两子格 Bogoliubov 后
    `ω_q = 2 z J S sqrt(1 − γ_q²)`（`γ_q = (1/z) Σ_δ e^{iq·δ}`），且固定 q 上
    `Σ_n w_n(q)` 等于同一条 LSWT 基态独立算出的等时结构因子 `S^{xx}(q)`。
    注意 q 要按**磁胞**布里渊区取，化学 BZ 的 π 是磁 BZ 的 Γ。
- **G5b**：GSWT + folded spectrum（磁胞折叠）。验收：FeI2 四点胞上，折叠前后总权重守恒。
- **G5c**：本征矢连续跟踪，解决模式交叉处的编号跳变。验收：跨交叉点权重连续。

## 与现有代码的关系

- `linear_spin_wave_driver.py` 目前只取 `eigvalsh`，需改成 `eigh` 并保留本征矢；
  `exact_diagonalization_branch` 同样（那里还多一个"按能量排序"的约定要写清）。
- `python_glswt_solver.py` 用 `np.linalg.eigvals`，需改成 `eig` 保留本征矢；
  `_positive_branches` 的选取顺序即 `bands` 顺序，权重必须沿用同一顺序。
- `research/contracts.py` 的 `DEFERRED_OBSERVABLE_FEATURES` 在 G5a 落地后去掉
  `spectral_weights`，`eigenvector_continuous_tracking` 留到 G5c。
