---
name: 01-wannier-intake
description: 把 Wannier90 数据（hr.dat/win/wout/centres）解析成标准化 intake_spec.json，选定活性轨道与电子填充；在任何下折叠之前锁定物理输入。
---

# 01 — Wannier intake

**阶段**: S1（Wannier → 标准化输入）
**触发**: 用户给出 `wannier90_hr.dat`（+ `.win/.wout/.pwi`/POSCAR/centres）并希望
构造强关联有效模型。

## 输入 / 输出

| 输入 | 说明 |
| --- | --- |
| `wannier90_hr.dat` | 必需；Wannier90 紧束缚数据（R 空间） |
| `wannier90.win` / `.wout` | 推荐；给出投影、自旋、SOC、晶胞 |
| POSCAR / centres.xyz | 推荐；结构与轨道中心 |

输出 `intake_spec.json`（本 skill 定义）：

```json
{
  "schema": "mott-agent-kit/intake/v1",
  "lattice_vectors": [[...],[...],[...]],
  "positions": [...],
  "orbitals": [{"index": 0, "label": "Mn-d", "angular": "d", "site": 0}, ...],
  "active_space": {"selected_orbitals": [...], "criterion": "d-manifold", "cutoff_eV": 3.0},
  "electron_count": {"active_electrons": 3, "filling": "d3"},
  "interactions": {"U_eV": 4.0, "J_H_eV": 0.9, "source": "user-supplied"},
  "spin": {"soc": false, "quantization_axis": "z"},
  "hoppings": {"t_scale_eV": 0.2, "bandwidth_eV": 1.1, "fermi_gap_eV": 1.2},
  "provenance": {"files": {...}, "git": "...", "generated_at": "..."}
}
```

## 工作流

1. 用 dft2model 的读取器解析数据（**不要**自己写 hr.dat 解析器）：
   ```bash
   cd /Users/mengsu/soft/dft2model
   python - <<'PY'
   from dft2mott_model.io import read_hr          # R 空间哈密顿量
   from dft2mott_model.wannier import build_problem_from_wannier
   hr_path = "examples/srmno3_mott/inputs/SrMnO3_hr.dat"
   hr = read_hr(hr_path)
   problem, bonds = build_problem_from_wannier(hr_path, config)
   PY
   ```
2. 读 `.win` 的投影/自旋/SOC；与 `.wout` 核对 Wannier 数目与收敛。
3. 选活性空间：默认取 d 流形（或用户指定轨道）；检查 d–p 泄漏：
   若活性/非活性耦合超过阈值，记录警告或让用户确认，**不得静默扩大**。
4. 计算 `t` 与带宽，供 S2 的强耦合诊断使用。
5. 问用户（只问两个物理量，其它从数据读）：
   - 活性空间电子数（例如 Mn⁴⁺ d³ → 3）；
   - Hubbard `U`（eV）与 Hund `J_H`（eV），以及 SOC 是否开启。
   未提供时写 `source: "assumption"` 并在报告中标出，**不得**偷偷用文献值。
6. 写 `intake_spec.json` 并跑 `doctor.py --json`。

## Fail-closed 条件

- 缺 `R=0` 块 / 轨道数与投影不符 → 停止，报数据问题。
- 活性空间无法与其它流形分离（泄漏超过 2× 阈值）→ 停止并让用户选择。
- 用户未给 `U`/填充数且不允许 assumption → 停止（`needs_input`）。

## 验收标准

- `intake_spec.json` 含完整 provenance（文件、git commit、时间）；
- `t/U` 与带宽/费米隙已计算；
- 来源不明的物理量全部显式标记 `assumption`。

## 已知限制

- 目前示例数据是 SrMnO3（d³, S=3/2）；f 电子/多轨道需扩展示例；
- 只解析 Wannier90 格式；其它 DFT 输出需先转换。
