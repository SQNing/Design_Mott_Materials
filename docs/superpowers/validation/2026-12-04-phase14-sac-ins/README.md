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
- `maxent_solve`：Bryan 最大熵（`χ²/2 − αS`，α 递减至 χ² 达到噪声水平）。

## 单元测试

`scripts/tests/test_sac.py`（4 passed）：核函数 τ→β−τ 对称性、delta 谱前向
变换、**双峰恢复**（β=10、ntau=40：峰位 0.5/2.97 vs 真值 0.5/3.0）、坏输入拒绝。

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
- 单个 q、单个温度为首个可复现演示；批量 q/T 扫描是后续工作。

## 复现

```bash
cd scripts
SPINFORGE_DSQSS_ROOT=/Users/zhanghuanli/.codex-validation/phase13-dsqss \
PYTHONPATH=. /opt/homebrew/anaconda3/bin/python e2e/verify_sac.py
SPINFORGE_DSQSS_ROOT=... PYTHONPATH=. python e2e/srmno3_3d_ins_sac.py \
    --model .../order0/effective_model.json --size 4 --temperature 4.3
```
