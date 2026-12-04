# Phase 7 条件项：W^II / TDVP 长程门升级（设计说明，未实施）

## 现状

有限温纯化 MPS 的虚时/实时步进由 `build_step_plan` + `evolve_step!`
实现（`quantum/run_thermal_mps.jl`）：

- 近邻/次近邻层走"扫描 + 交换层"的对称二阶积公式，逐步做 SVD 截断；
- 距离 ≥3 的键进入 `long` 层，用 `apply_long_gate!` 逐门施加（含站点移动）。

## 为什么需要 W^II/TDVP

对**二维条带**或长程相互作用模型，`long` 层的逐门施加会退化为
"每步 O(L) 次站点移动"，是本项目在 2×8 周期梯子上 >40 分钟未完成的直接原因；
同时单层 SVD 截断在长程纠缠下误差累积更快。

## 升级方案

1. **W^II（Wuppertal-II）型两点改进**：把长程键的指数写成两个近邻门的
   组合（或引入辅助位点/swap 网络），使长程层也能走连续扫描；
2. **TDVP 后端**：用 `ITensorTDVP.tdvp` 做单站点/双站点演化，无需逐步
   SVD，长程键通过 MPO 压缩（bond dimension 由截断控制），适合条带与
   长程耦合；
3. 统一的 `long_range_backend` 开关：`sweep`（现状）、`wii`、`tdvp`。

## 验收标准（若实施）

- 2×4/2×8 梯子在相同 χ 下与精确 ED/SSE 的 E/N 差 <1%；
- 单步对 `e^{-iHdt}` 的 overlap >0.999（与已有单步验证同标准）；
- 周期梯子单次运行 <10 分钟。

## 现状结论（2026-12-04 更新）

- **gate 后端已经可以支撑二维条带**：2×8 周期梯子 χ=64 用时 489 s、4×8 开边界
  条带 χ=16 用时 47 s（见 `validation/2026-12-04-phase10-2d-evolution`）。
- **TDVP 后端已接入并通过周期环校验**：初态为乘积态（键维 1）时 two-site TDVP
  存在切空间投影饥饿，先走 2 步 gate 撑开键维（`mps_tdvp_warmup=2`）后，周期
  N=8 环与 gate 的差从 3.2e-2 降到 **1.9e-5**；开边界近邻链 ~2e-6–9e-6；
  契约脚本 `scripts/e2e/verify_tdvp.py` 断言通过。
- W^II 特有的 long-layer 优化未单独实现；若需要突破周期条带的 long-gate
  成本，建议自实现 two-site TDVP sweep（而非依赖 ITensorMPS 的 `tdvp`）。
