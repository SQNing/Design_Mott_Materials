# Phase 14：3D 有限温 INS —— DSQSS S(k,τ) + 随机解析延拓（SAC / MaxEnt）

日期：2026-12-04  
主机：`studio2`；代码：`scripts/quantum/sac.py`、`scripts/e2e/verify_sac.py`、
`scripts/e2e/srmno3_3d_ins_sac.py`

## 目标与路线

Phase 11 的 MPS 动力学算不动 3D 有限温谱。Phase 13 升级后的 DSQSS 驱动能输出
**任意自旋**（`sf.dat`）的 `S^{zz}(k,τ)`，本 Phase 用随机解析延拓把虚时数据
反演到实频：`S^{zz}(k,τ) = ∫ dω A(k,ω) [e^{-τω}+e^{-(β-τ)ω}]/(1-e^{-βω})`，
`A(k,ω) ≥ 0`。

两种反演器（独立交叉核验）：

- `sac_solve`：delta 函数表示 + NNLS 权重 + 模拟退火 Metropolis 采样（经典 SAC）；
  **只取最终退火温度（Sandvik 等温线）**：退火结束后在 `theta_end` 平衡
  `n_thermalize` 步，再连续采样 `n_samples` 步取平均，不把中间退火温度混入；
  支持 `covariance=` 传入完整 τ-τ 协方差矩阵（χ² = rᵀC⁻¹r，参数用白化后的
  NNLS 求解）。
- `maxent_solve`：Bryan 最大熵（`χ²/2 − αS`，α 递减至 χ² 达到噪声水平），
  同样支持协方差。

τ-τ 协方差由**多次独立 DSQSS 运行**估计（`estimate_covariance`：样本协方差
+ 向对角矩阵收缩以保证正定）。等温线采样的所有直方图同时给出**谱的统计
误差**：`amplitude_stderr` = 样本直方图的标准误（SEM），输出中也随
`amplitude` 一起返回。

## 单元测试

`scripts/tests/test_sac.py`（**7 passed**）：核函数 τ→β−τ 对称性、delta 谱
前向变换、**双峰恢复**（β=10、ntau=40：峰位 0.5/2.97 vs 真值 0.5/3.0）、
坏输入拒绝、协方差接口与 `estimate_covariance` 正定性/对称性。

## 端到端核验 `e2e/verify_sac.py`（studio2 实跑，PASS）

体系：8 站点周期 Heisenberg 链，T=0.5（β=2），q=π。

1. **精确 Lehmann 对照**：由 `quantum.finite_temperature_response` 的极点
   构造精确 `G(τ)`（ntau=40），SAC 反演：
   - 精确谱矩 weight 0.3902，`<ω>` = 1.169 meV；
   - SAC 反演 weight 0.3789，`<ω>` = 1.204 meV；χ²/点 0.00。
2. **DSQSS 数据对照**：DSQSS `S(k=π,τ)` 与同模型精确 `G(τ)`（按 τ=0 定标）
   **最大偏差 0.5σ**（定标因子 1.0076 ⇒ DSQSS 的 1/N 归一化与我们的
   `O(q)=Σ_j e^{-2πiq·r_j}` 约定一致）；SAC 反演 weight 0.4117，`<ω>` = 1.099 meV。

判据说明：逆问题欠定，峰位只是参考；严格判据用**谱矩**（总权重与一阶矩）与
χ²。该体系上 SAC 的 `<ω>` 误差 ~3%，DSQSS 与精确数据 0.5σ。

## 协方差核验 `e2e/verify_sac_covariance.py`（studio2 实跑，PASS）

对 8 站点链 T=0.5、k=π，跑 **8 次独立 DSQSS**（不同 seed，ntau=20）估 τ-τ
协方差 C（样本协方差向对角收缩），用 C/8 作为均值的协方差：

| 反演方式 | 总权重 | `<ω>` [meV] | χ²/点 |
| --- | ---: | ---: | ---: |
| 对角误差 | 0.4003 | 1.164 | 0.00 |
| **完整协方差** | 0.3992 | **1.168** | 0.01 |
| 精确参考 | 0.3902 | 1.169 | — |

两种噪声模型都给出与精确谱矩 <3% 的一致结果；协方差修正使 χ² 判据自洽
（对角误差会低估相关涨落）。

## 3D SrMnO3 演示 `e2e/srmno3_3d_ins_sac.py`

order0 模型（S=3/2，J=0.844034 meV），4×4×4 周期团簇（64 sites），
T=4.3 meV（≈T_N），K=(1/2,1/2,1/2)，ntau=40，DSQSS nset=10/每条 300 sweeps：

- 静结构因子 `S^{zz}(K,τ=0) = 23.33 ± 0.53`（AF 关联强）；
- SAC：总权重 3.08，`<ω>` = 1.62 meV，峰 0.52 / 1.41 meV，χ²/点 0.00；
- MaxEnt：χ²/点 0.79，但谱过宽（`<ω>` = 7.24 meV），在该欠定问题上不如 SAC，
  仅作一致性对照。

**解释与边界**：
- 通道为纵向 `S^{zz}`；各向同性 Heisenberg 下与总磁响应差一个自旋旋转因子；
- DSQSS 的 `ck.dat`（横场 G(k,τ)）仅支持 S=1/2，故 3D SrMnO3 走 `sf.dat`
  的 `S^{zz}` 路线，这是 Phase 14 的关键可行性点；
- T≈T_N 时磁振子软化/展宽显著，峰位（0.5–1.4 meV）远低于 T=0 线性自旋波
  估计 `2JS√6 ≈ 6.2 meV`，属预期；定量对比需更低 T 与更大格子；
- 单个 q、单个温度为首个可复现演示；批量 q/T 扫描是后续工作；
- 通道限制：`sf.dat` 提供纵向 `S^{zz}`（任意自旋），横向 `G(k,τ)` 的 DSQSS 输出
  仅支持 S=1/2；
- 精确 ED 路线的 INS 现已支持**非对角交叉项**：`finite_temperature_tensor_response`
  返回完整 `S^{ab}`，`finite_temperature_ins(include_cross_terms=True)` 用
  `S_perp = Tr((1−q̂q̂ᵀ) S^{ab})` 精确收缩（`e2e/verify_cross_ins.py` 在破缺 SU(2)
  的模型上给出交叉项贡献 0.6655/总 1.0610）；对无外场的各向同性模型交叉项抵消，
  SAC 路线的纵向 `S^{zz}` 与之一致。

## 复现

```bash
cd scripts
SPINFORGE_DSQSS_ROOT=/Users/zhanghuanli/.codex-validation/phase13-dsqss \
PYTHONPATH=. /opt/homebrew/anaconda3/bin/python e2e/verify_sac.py
SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \
    --model .../order0/effective_model.json --size 4 --temperature 4.3
```

## 全 q 扫描（同一批 QMC 数据，L=4，ntau=40）

`DSQSS` 的 k 网格 `ksteps=[2,2,2]` 一次性给出 8 个 q 点（q=k/L ∈ {0,0.5}³），
对每个 q 分别做 SAC 反演。下表为 `S^{zz}(q,τ=0)` 与 SAC 谱矩：

| q (r.l.u.) | T=4.3 meV S(q,0) | ⟨ω⟩ [meV] | T=8.0 meV S(q,0) | ⟨ω⟩ [meV] |
| --- | ---: | ---: | ---: | ---: |
| (0,0,0) | 0.356 | 0.32 | 0.656 | 0.57 |
| (0,0,0.5) | 0.583 | 6.45 | 0.905 | 3.87 |
| (0,0.5,0) | 0.594 | 5.40 | 0.896 | 3.77 |
| (0,0.5,0.5) | 1.140 | 7.04 | 1.466 | 5.88 |
| (0.5,0,0) | 0.588 | 6.15 | 0.902 | 3.67 |
| (0.5,0,0.5) | 1.142 | 5.45 | 1.501 | 4.03 |
| (0.5,0.5,0) | 1.119 | 6.07 | 1.508 | 3.97 |
| (0.5,0.5,0.5) | **23.327** | **1.62** | 4.032 | 4.09 |

物理上自洽的检验：

- 反铁磁区角 K=(1/2,1/2,1/2) 的静结构因子在 T=4.3（≈T_N）比 T=8（顺磁）
  大 **5.8 倍**，谱矩从 4.09 meV **软化**到 1.62 meV——顺磁振子向 T_N 软化；
- 其余 q 点 S(q,0) 小、谱集中在 4–8 meV，符合短程 AF 关联的连续谱；
- Γ 点仅有近零能权重（总磁化守恒），⟨ω⟩≈0.3 meV。

（每个 q 的峰表由 SAC 直方图平滑得到，噪声下会给出多个小峰，定量比较以
谱矩为准；单温度/单格子的结果用于打通流程，不是收敛的动力学结论。）

**复现**：

```bash
SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \
    --model .../order0/effective_model.json --size 4 --temperature 4.3 \
    --ntau 40 --out /tmp/srmno3_ins_qscan_T4.3.json
```
