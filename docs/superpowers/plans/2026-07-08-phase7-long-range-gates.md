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

## 现状结论

本阶段未实施（需要 ITensorTDVP 新依赖与较大重构），已在 Phase 7 validation
与执行清单中记录为条件项。
