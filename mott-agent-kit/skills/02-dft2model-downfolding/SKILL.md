---
name: 02-dft2model-downfolding
description: 从 intake_spec.json 运行 dft2model 的局域簇 + Schrieffer–Wolff 下折叠，输出 canonical-hamiltonian/v1 有效模型和强耦合诊断；不满足局域磁绝缘体前提时 fail-closed。
---

# 02 — dft2model 下折叠

**阶段**: S2（下折叠 + 强耦合诊断）
**触发**: 已有 `intake_spec.json`（S1 通过），需要 `effective_model.json`。

## 输入 / 输出

| 输入 | 说明 |
| --- | --- |
| `intake_spec.json` | S1 产物（轨道、U、J_H、填充、SOC） |
| 配置 | `examples/srmno3_mott/config.json` 式参数（U/J_H/active cutoff） |

产物：

- `effective_model.json`：`canonical-hamiltonian/v1`（`lattice_structure`、
  `local_hilbert`、`terms`、`units`、`provenance`）；
- 磁矩算符：`local-observables/v1`（`observable_order = 0` 裸矩 / `2`
  Schrieffer–Wolff 修饰矩）；
- `diagnostics.json`：局域簇谱、Mott 隙、J_eff、H₂ 残余、t/U、旋转校验。

## 工作流

1. 运行 dft2model 的公开端到端脚本（示例即模板）：
   ```bash
   cd /Users/mengsu/soft/dft2model
   python examples/srmno3_mott/run_e2e.py            # 导出 order0/order2
   python examples/srmno3_mott/run.py                # 单次完整流程 + 报告
   ```
2. **强耦合诊断（gate）**——逐项检查：
   - 局域簇多重态是否孤立：`gap_multiplet / |J_eff| ≥ 3`（或按体系定阈值）；
   - Mott 隙（N±1 扇区）`> 0` 且 `|J_eff| / gap_Mott ≤ 0.1`（记录实际比值）；
   - `t/U ≤ 0.3` 且 `|J_eff|` 与带宽分离；
   - 键矩阵相对 Heisenberg 形式的残余：`‖H₂ − (c I + J ΣS·S)‖/‖H₂‖`；
     残余 >1e-6 时报告 DMI/各向异性项，不能把它们丢掉。
3. 导出 order0 与 order2，并验证 **Hamiltonian 逐位相同**（只有磁矩算符变化）：
   ```python
   # 两个 payload 的 terms 必须 bit-identical；投影/权重差异只来自 observable
   ```
4. 记录 J、c（pair 常数）、电荷隙、`|J_eff|/gap` 比值。

## Fail-closed 条件

- 多重态不孤立 / Mott 隙 ≤ 0 → 停止：“超出局域磁绝缘体范围”。
- `t/U` 或 `|J_eff|/gap` 超过阈值 → 停止并报告微扰失效。
- order0 与 order2 的 Hamiltonian 不一致 → 停止（数据/实现问题）。
- 键矩阵含不可忽略的非 Heisenberg 项且用户要求 QMC 求解 → 明确不支持（见 03）。

## 验收标准

- `effective_model.json` 通过 spinforge 的 canonical 校验
  （`common.canonical_hamiltonian.compile_canonical_hamiltonian`）；
- 报告给出 `J`、`c`、`Mott gap`、`|J_eff|/gap`、`t/U`、H₂ 残余；
- 两套 observable（order 0/2）都导出且 provenance 完整。

## 已知限制

- 只覆盖二阶 Schrieffer–Wolff（含 pair 常数 `c`）；更高阶/三体项以
  `H_residual` 显式报告；
- 巡游/重费米子体系不在范围内（见 AGENTS.md 第 10 条）。
