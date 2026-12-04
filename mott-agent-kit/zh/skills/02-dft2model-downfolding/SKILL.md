---
name: 02-dft2model-downfolding
description: 从 intake_spec.json 运行 dft2model 局域簇精确对角化与二阶 Schrieffer–Wolff 下折叠，输出 canonical-hamiltonian/v1 有效模型与强耦合诊断；不满足局域 Mott 绝缘体前提时 fail-closed。
---

# 02 — dft2model 下折叠

**阶段**：S2（下折叠 + 强耦合适用性门禁）
**触发**：S1 已生成有效 `intake_spec.json`，需要导出 `effective_model.json`。

## 输入与输出

| 输入 | 说明 |
| --- | --- |
| `intake_spec.json` | S1 产物（轨道、`U`、`J_H`、填充、SOC） |
| `config.json` | 参考 `examples/srmno3_mott/config.json` 的局域簇与下折叠配置 |

产物：
- `effective_model.json`：`canonical-hamiltonian/v1`（`lattice_structure`、`local_hilbert`、`terms`、`units`、`provenance`）；
- 磁矩算符：`local-observables/v1`，同时导出 `observable_order = 0`（裸矩）与 `2`（二阶虚电荷修饰矩）；
- `diagnostics.json`：局域多重态能谱、Mott 电荷隙、`J_eff`、`H_2` 残余、`t/U` 与基矢旋转检验。

## 工作流

1. 运行 `dft2model` 公开端到端脚本（新材料照模板改 `config.json`）：
   ```bash
   cd "${DFT2MODEL_ROOT:-../dft2model}"
   PYTHONPATH=src python examples/srmno3_mott/run_e2e.py   # 导出 order0 与 order2
   PYTHONPATH=src python examples/srmno3_mott/run.py       # 单次完整流程报告
   ```
2. **强耦合门禁**——逐项核查：
   - 局域多重态孤立：`gap_multiplet / |J_eff| >= 3`；
   - Mott 电荷隙（`N ± 1` 扇区）`> 0` 且 `|J_eff| / gap_Mott <= 0.1`；
   - `t / U <= 0.3` 且 `|J_eff|` 与带宽分离；
   - 键矩阵相对各向同性 Heisenberg 的残余 `||H_2 - (c I + J S·S)|| / ||H_2||`：若 `> 1e-6`，必须显式报告各向异性/DMI 项，不得丢弃。
3. 同时导出 `order0` 与 `order2`，并验证**两者哈密顿量逐位一致**（仅磁矩算符变化）。
4. 记录 `J`、pair 常数 `c`、`gap_Mott`、`|J_eff|/gap_Mott` 与 `t/U`。

## Fail-Closed 条件

- 低能多重态不孤立或 `gap_Mott <= 0` → 停止：“超出局域 Mott 绝缘体适用范围”。
- `t/U` 或 `|J_eff|/gap_Mott` 超阈值 → 停止并报告二阶微扰失效。
- `order0` 与 `order2` 哈密顿量不一致 → 停止（导出/实现缺陷）。
- 存在不可忽略的 DMI/非 XXZ 项而用户要求 DSQSS QMC → 明确拒绝 QMC 路线（见 Skill 03）。

## 验收标准

- `effective_model.json` 通过 `common.canonical_hamiltonian.compile_canonical_hamiltonian` 校验。
- 诊断完整输出 `J`、`c`、`gap_Mott`、`|J_eff|/gap_Mott`、`t/U` 与 `H_2` 残余。
- `order0` 与 `order2` 均已导出且 provenance 完整。
