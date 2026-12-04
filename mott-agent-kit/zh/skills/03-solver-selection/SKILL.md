---
name: 03-solver-selection
description: 依据模型维度、阻挫、自旋大小、目标物理量与 doctor.py 报告选择合适的量子求解器（ED/TPQ、Python SSE、ITensor DMRG/MPS、NetKet VMC、C++/MPI DSQSS 或 Sunny），并显式声明限制；不支持时 fail-closed。
---

# 03 — 求解器选择

**阶段**：S3（路由 + 能力声明）
**触发**：已有校验通过的 `effective_model.json`，需要选定基态、热力学或动力学求解后端。

## 决策矩阵（先看模型物理，再看硬件）

| 场景 / 目标 | 首选求解器 | 备选 / 交叉核验 |
| --- | --- | --- |
| 小团簇（≤ 12–16 站点，精确谱 / 低温） | **分块 ED / Lanczos**（`quantum.retained_ed`） | Exact / TPQ（`quantum.thermal_driver`） |
| 1D 长链（含 DMI / 长程键） | **DMRG**（ITensor） | 纯化 MPS（gate + 预热 TDVP） |
| 准 2D 梯子/条带、复数 DMI、有限温热力学 | **纯化 MPS**（默认 `gate`，可选 `tdvp`） | Python SSE（仅无符号问题） |
| 大尺寸 2D/3D 无阻挫 Heisenberg/XXZ + `D(S^z)²` + `h S^z` | **DSQSS/DLA（MPI）**（`quantum.dsqss_driver`） | Python SSE（小尺寸）/ TPQ |
| 2D/3D 阻挫基态（GPU 主机） | **NetKet VMC**（`require_gpu=True` 在 CPU 上 fail-closed） | 小团簇 ED / DMRG |
| 经典极限 / 大自旋 `S` | **Sunny**（Julia，环境门控） | — |

明确拒绝清单（禁止静默降级）：
- **阻挫几何、DMI、Kitaev 或横向外场 → DSQSS**：存在符号问题或不支持项，明确拒绝并改走 ED、MPS/DMRG 或 VMC。
- **巡游电子 / 费米子 DMFT**：不在本套件适用范围内。

## 工作流

1. 运行 `python mott-agent-kit/scripts/doctor.py --json` 确认哪些后端为 `ok`。
2. 调用 `spinforge` 能力注册表校验模型与后端匹配（不要靠猜）：
   ```python
   from research.adapters import capability_for
   capability_for(model, "quantum_thermodynamics", {"backend": "dsqss", ...})
   ```
3. 显式声明限制：最大团簇尺寸、符号问题边界、`T → 0` 有限尺寸能隙、GPU 依赖。
4. 选用 DSQSS 时额外核对：
   - pair 项为各向同性 Heisenberg 或 XXZ（残余在容差内）；
   - onsite 项为 `C + D(S^z)² + h S^z`；
   - 周期团簇每个有键方向 `L >= 4`；
   - `SPINFORGE_DSQSS_ROOT` 与 MPI 可用。
5. 记录选定的 `solver_id`（如 `quantum-dsqss-dla`）与理由。

## Fail-Closed 条件

- `capability_for` 返回 `unsupported` 或 `backend-not-connected` → 报告具体 blocker，不得静默改用未声明后端。
- 模型项与后端假设冲突（如 DMI 送入 DSQSS）→ 停止。
- `require_gpu=True` 但宿主无 GPU → 返回 `gpu-unavailable` 并停止。

## 验收标准

- 选择记录包含 `solver_id`、目标硬件、理由、限制与失效模式。
- 至少规划第二个独立求解器或小团簇精确解用于 S5 交叉核验。
