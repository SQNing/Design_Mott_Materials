---
name: 01-wannier-intake
description: 使用 dft2model 官方读取器解析 Wannier90 数据（hr.dat/win/wout/POSCAR），生成标准化 intake_spec.json，选定活性轨道与电子填充并在下折叠前锁定物理输入。
---

# 01 — Wannier 数据导入

**阶段**：S1（Wannier90 → 标准化输入规格）
**触发**：用户提供 `wannier90_hr.dat`（及 `.win`、`.wout`，可选 `POSCAR`/`centres.xyz`），希望构建强关联有效模型。

## 输入与输出

| 输入 | 说明 |
| --- | --- |
| `wannier90_hr.dat` | 必需；Wannier90 实空间跃迁哈密顿量 |
| `wannier90.win` / `.wout` | 推荐；轨道投影、自旋/SOC、晶格矢量与收敛性 |
| `POSCAR` / `centres.xyz` | 推荐；晶体结构与 Wannier 中心 |

输出 `intake_spec.json`：

```json
{
  "schema": "mott-agent-kit/intake/v1",
  "lattice_vectors": [[...], [...], [...]],
  "positions": [...],
  "orbitals": [{"index": 0, "label": "Mn-d", "angular": "d", "site": 0}],
  "active_space": {"selected_orbitals": [...], "criterion": "d-manifold", "cutoff_eV": 3.0},
  "electron_count": {"active_electrons": 3, "filling": "d3"},
  "interactions": {"U_eV": 4.0, "J_H_eV": 0.9, "source": "user-supplied"},
  "spin": {"soc": false, "quantization_axis": "z"},
  "hoppings": {"t_scale_eV": 0.2, "bandwidth_eV": 1.1, "fermi_gap_eV": 1.2},
  "provenance": {"files": {...}, "git": "...", "generated_at": "..."}
}
```

## 工作流

1. 使用 `dft2model` 内置读取器解析 `*_hr.dat`（**不要**自己重写解析器）：
   ```bash
   cd "${DFT2MODEL_ROOT:-../dft2model}"
   PYTHONPATH=src python - <<'PY'
   import json
   from dft2mott_model.io import read_wannier_hr
   from dft2mott_model.wannier import build_problem_from_wannier

   hr = read_wannier_hr("examples/srmno3_mott/inputs/SrMnO3_hr.dat")
   with open("examples/srmno3_mott/config.json") as f:
       config = json.load(f)
   problem, bonds = build_problem_from_wannier(hr, config)
   PY
   ```
2. 从 `.win` 读取投影、自旋极化与 SOC 标记，并在 `.wout` 核对 Wannier 数目与展宽收敛。
3. 选定活性轨道流形（默认过渡金属 `d` 轨道或用户指定指标）并检查活性/非活性杂化（`d-p` 泄漏）；若超阈值则警告并请用户确认，**不得静默扩大活性空间**。
4. 估算特征跃迁尺度 `t` 与活性带宽，供 S2 强耦合门禁使用。
5. **只问用户** Wannier90 文件里没有的最小必要参数：
   - 活性流形电子数（如 `Mn^{4+} d³ → 3`）；
   - 库仑参数 `U`（eV）、`J_H`（eV）以及是否开启 SOC（`λ_SOC`）。
   若用户希望用默认值，给出文献典型范围并显式标注 `"source": "assumption"`。
6. 写出 `intake_spec.json` 并运行 `python mott-agent-kit/scripts/doctor.py --json`。

## Fail-Closed 条件

- 缺 `R = 0` 块或轨道数与投影不符 → 停止并报告输入异常。
- 活性流形无法与旁观轨道分离（杂化泄漏 > 2× 阈值）→ 停止并请用户确认活性空间。
- 缺少电子数或 `(U, J_H)` 且不允许假设值 → 返回 `needs_input` 并停止。

## 验收标准

- `intake_spec.json` 含完整 provenance（文件路径、git commit、时间戳）。
- 已记录 `t_scale_eV`、带宽与 `t/U` 估算。
- 所有非用户/数据直接给出的参数均显式标记 `assumption`。
