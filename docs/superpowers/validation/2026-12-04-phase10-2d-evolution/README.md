# Phase 10：二维/长程演化的 gate 基准与 TDVP 契约（验收记录）

日期：2026-12-04  
主机：`studio2`（`julia-fast.sh` 预编译包装器）

## 结论

- **二维条带可由已验证的 gate 后端在预算内跑通**：2×8 周期梯子 χ=64、δβ=0.05
  用时 **489 s**（8.2 min），χ=32、δβ=0.1 用时 **76.9 s**；4×8 开边界条带
  χ=16、δβ=0.2 用时 **47.2 s**，χ=32 复测在跑。
- **ITensorMPS `tdvp` 后端**：开边界近邻纯化链与 gate 一致（N=3/4/6，
  |ΔE| ≈ 2e-6…9e-6）；周期环最初差 3.2e-2（β=0 的乘积初态键维 D=1，
  two-site TDVP 对跨链长程键的切空间投影饥饿）。**按核验建议加入 warm start
  （先走 2 步 gate 撑开键维，再切 TDVP，`mps_tdvp_warmup=2`）后，周期环
  N=8 与 gate 的差降到 1.9e-5**，契约脚本 `e2e/verify_tdvp.py` 现在对该项也
  断言通过（≤1e-3）。TDVP 仍为 opt-in 加速后端，默认仍是 gate。

## 基准（`scripts/e2e/bench_2d_strips.py`，β=1，J=1）

| 体系 | 站点 | 周期 | χ | δβ | 用时 | E/N | 最大相对丢弃 |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 2×8 梯子 | 16 | legs | 32 | 0.10 | 76.9 s | −0.284790 | 1.1e-4 |
| 2×8 梯子 | 16 | — | 32 | 0.10 | 41.9 s | −0.281229 | 6.2e-7 |
| 4×8 条带 | 32 | — | 16 | 0.20 | 47.2 s | −0.251418 | 6.9e-4 |
| 4×8 条带 | 32 | — | 32 | 0.10 | 174.1 s | −0.290217 | 3.1e-4 |
| 2×4 梯子（精确锚点） | 8 | — | 32 | 0.10 | 31.4 s | −0.259375 | 6.7e-7 |
| 2×8 梯子（另跑） | 16 | legs | 64 | 0.05 | 489 s | −0.298383 | 1.1e-4 |

精确锚点（Phase 7 已验收）：2×4 开边界梯子 MPS vs 稠密 ED **0.0037%**
（本轮复跑 −0.259375 vs 精确 −0.259366，相对差 3.5e-5）；N=8 周期环 gate
**−0.204699** vs 精确 ED **−0.204698**。

## TDVP 契约（`scripts/e2e/verify_tdvp.py`）

| 体系 | gate | tdvp | \|ΔE\| |
| --- | ---: | ---: | ---: |
| 开链 N=3 | −0.428231406 | −0.428230424 | 9.8e-7 |
| 开链 N=4 | −0.633021833 | −0.633021210 | 6.2e-7 |
| 开链 N=6 | −1.042314900 | −1.042314538 | 3.6e-7 |
| 周期环 N=8（warm start） | −1.637583316 | −1.637602650 | **1.9e-5** |

排查记录（N=8 周期环，未加 warm start 时）：`order=1`、`normalize=true`、
`updater_backend="applyexp"`、`reverse_step=false`（过度冷却到 −3.46）均不匹配；
`maxdim` 64/128/256 与 `dt` −0.05/−0.025/−0.0125 不收敛；ITensorMPS `applyexp`
直接作用于 MPO 会报 `zero(::Any)`。根因是初态键维 D=1 的切空间投影饥饿，
warm start 后问题消失。

## 复现命令（studio2，`scripts/`）

```
PYTHONPATH=. SPINFORGE_JULIA_CMD=.../julia-fast.sh \
  python e2e/verify_tdvp.py
PYTHONPATH=. SPINFORGE_JULIA_CMD=.../julia-fast.sh \
  python e2e/bench_2d_strips.py --cases 2x8p:32:0.1 2x8o:32:0.1 4x8:16:0.2 2x4o:32:0.1
```

## 遗留

- TDVP 的 warm start 参数（`mps_tdvp_warmup`，默认 2）可按体系调节；更长程/
  更高纠缠的体系建议扫描该参数并用 `e2e/verify_tdvp.py` 复核。
