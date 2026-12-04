# Phase 5–8 验收总览（2026-12-04）

承接 Antigravity 会话 `d6346c45`（Step 0 → Phase 8），所有数值计算均在
`studio2` 上通过 ssh 执行。以下为各阶段记录与状态。

| 阶段 | 状态 | 验收记录 |
| --- | --- | --- |
| Step 0 基线同步 | ✅ | `origin/main` 与本地一致（两仓库 `0/0`） |
| Phase 5 真实材料端到端 | ✅ | [2026-12-04-phase5-material-e2e](2026-12-04-phase5-material-e2e/README.md) |
| Phase 6 任务 1 有限温 Lehmann + 详细平衡 | ✅ | [2026-12-04-phase6-finite-t-response](2026-12-04-phase6-finite-t-response/README.md) |
| Phase 6 任务 2 纯化 MPS 实时动力学 | ✅（双倍哈密顿量演化；q=1/2 C(t) 距离 1e-4） | 同上 |
| Phase 7 受挫 J1–J2 VMC + 低温 MPS/SSE | ✅（W^II/TDVP 与 GCNN 未开展） | [2026-12-04-phase7-vmc-frustrated](2026-12-04-phase7-vmc-frustrated/README.md) |
| Phase 8 dft2model 物理边界 | ✅（高阶仅误差量级估计） | 提交 `aa33ccb`、`f369b5d` |
| 独立核验（task-419） | ✅ 测试 4+6 通过；SSE vs 精确 ED 在 3 个温度均 ≤1σ | [2026-12-04-independent-verification](2026-12-04-independent-verification/README.md) |
| Phase 10 二维/长程演化 | ✅ gate 后端 2×8/4×8 留档；TDVP 契约（开链可用、周期失败） | [2026-12-04-phase10-2d-evolution](2026-12-04-phase10-2d-evolution/README.md) |
| Phase 11 真实材料 INS | ✅ SrMnO3 order0/2 的 χ(T) 与 S_perp 对比（slab 截断已注明） | [2026-12-04-phase11-real-material-ins](2026-12-04-phase11-real-material-ins/README.md) |
| Phase 12 GPU 触发 VMC | ✅ 设备探测/上报 + `require_gpu` 拒绝路径（本机无 GPU；触发条件已文档化） | [2026-12-04-phase12-gpu-trigger](2026-12-04-phase12-gpu-trigger/README.md) |
| Phase 13 DSQSS QMC | ✅ DSQSS v2.0.4+MPI 部署、真实晶格编码适配层（自旋刚度/动量结构因子可用）、链/2D 交叉核验 ≤2σ、SrMnO3 3D 用 L·ρ_s 交点（L=4/6/8）定 T_N=4.5±0.05 meV | [2026-12-04-phase13-dsqss](2026-12-04-phase13-dsqss/README.md) |
| Agent kit（跨仓库编排） | ✅ `mott-agent-kit`（AGENTS.md + doctor.py + 6 skills），doctor 在本机/studio2 独立实测通过 | [2026-12-04-mott-agent-kit](2026-12-04-mott-agent-kit/README.md) |
| Phase 14 3D INS (SAC) | ✅ SAC+MaxEnt 反演器、对精确 Lehmann 谱矩 3%、DSQSS S(k,τ) 0.5σ、SrMnO3 3D S(K,τ)+SAC 演示 | [2026-12-04-phase14-sac-ins](2026-12-04-phase14-sac-ins/README.md) |

## 主要交付物

- **dft2model**：observable_order=0/2 导出与交接校验、简并保留流形修复、
  非对称键支持、强耦合适用性预警与四阶余项估计、SrMnO3 一键 e2e 脚本
  （`examples/srmno3_mott/run_e2e.py`）。
- **spinforge**：`scripts/e2e/`（契约降低、链式驱动、ED 谱权重）、
  `quantum/finite_temperature_response.py`（有限温 Lehmann + 极点表）、
  `quantum/run_thermal_mps_dynamics.jl` + `finite_temperature_mps_response.py`
  （纯化实时响应）、`mlp_modphase` VMC 试探态、Julia 快速路径
  （`SPINFORGE_JULIA_CMD` 原样使用）。
- **基础设施**：NetKet 3.23/JAX 0.10.2 专用 venv 与 QGT 128 分块整除约束、
  ITensor 环境、studio2 远端快照目录。

## 已知遗留（不阻塞，记录在案）

1. ~~Phase 6 任务 2 有限 q 谱形~~：已修复（ancilla 反向演化 + 正确步长 +
   相位处理），见 Phase 6 记录。
2. Phase 7：`W^II`/TDVP 长程门升级与 NetKet GCNN 试探态未开展；
   4×4 VMC 收敛需更长预算。
3. Phase 8：四阶部分为量级估计，显式双二次/环交换项未实现。
