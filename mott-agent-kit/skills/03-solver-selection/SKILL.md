---
name: 03-solver-selection
description: 依据模型维度、阻挫、自旋大小、目标物理量与 doctor.py 报告选择求解器（ED/TPQ/SSE/MPS-DMRG/VMC/DSQSS/Sunny），并显式声明限制；不可用后端 fail-closed。
---

# 03 — 求解器选择

**阶段**: S3（路由 + 能力声明）
**触发**: 已有 `effective_model.json`，需要选择后端做基态/热力学/动力学。

## 决策树（先看模型，再看环境）

| 条件 | 首选 | 备选 |
| --- | --- | --- |
| 维度 ≤ 12–16 站点、需要精确谱/低 T | **ED / Lanczos**（`quantum.retained_ed`） | TPQ（`thermal_driver` exact/tpq） |
| 1D 长链（含 DMI/长程） | **DMRG**（ITensor） | MPS gate+TDVP 热力学 |
| 2D 条带/小块、含 DMI、需有限温热力学 | **MPS gate（default）/ TDVP（opt-in）** | Python SSE |
| 2D/3D 无阻挫 Heisenberg/XXZ + `D(Sz)²` + `h Sz`、大尺寸 QMC | **DSQSS/DLA（MPI）** | Python SSE（小尺寸） |
| 2D/3D 阻挫基态（有 GPU） | **NetKet VMC**（`require_gpu=true` 时 fail-closed） | ED/DMRG 小簇 |
| 经典极限/大 S | **Sunny**（Julia，环境门控） | — |

拒绝清单（必须显式说明，不能静默降级）：

- **DMFT/TRIQS**：不做（用户决定）；
- **DSQSS 收到 DMI/Kitaev/阻挫几何**：符号问题，拒绝；
- **DMI 项 + 纯 QMC 结论**：只允许 ED/MPS/VMC 路线；
- 巡游电子/重费米子：当前套件不支持（未来只考虑 ALF 类 DQMC）。

## 工作流

1. 读 `doctor.py --json`，确认候选后端 `status`：
   ```bash
   python mott-agent-kit/scripts/doctor.py --json
   ```
2. 用 spinforge 的能力接口验证模型-后端匹配（不要自己猜）：
   ```python
   from research.adapters import capability_for
   capability_for(model, "quantum_thermodynamics", {"backend": "dsqss", ...})
   ```
3. 声明限制：维度/尺寸上限、符号问题、T→0 的有限尺寸 gap、GPU 依赖。
4. 对 DSQSS 额外检查：模型 pair 项是各向同性 Heisenberg / XXZ；onsite 是
   `C + D(Sz)² + h Sz`；周期团簇每个键方向尺寸 ≥4；`SPINFORGE_DSQSS_ROOT` 可用。
5. 记录所选 `solver_id`（如 `quantum-dsqss-dla`）与理由。

## Fail-closed 条件

- `capability_for` 返回 `unsupported` / `backend-not-connected` → 报告 blocker，
  不得改用未声明后端。
- 请求与后端能力冲突（如 DMI → DSQSS）→ 停止。
- `require_gpu=true` 且宿主无 GPU → `gpu-unavailable`，停止（VMC 驱动已实现）。

## 验收标准

- 报告含：solver id、硬件、理由、限制、失败模式；
- 同一结论至少有第二个后端/尺寸可用于 S5 交叉核验。

## 已知限制

- MPS 3D 有限温受限（Phase 10 记录）；3D 用 DSQSS；
- DSQSS 的 `ck.dat` 横向 G(k,τ) 仅 S=1/2；纵向 S^{zz} 任意自旋。
