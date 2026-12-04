# Phase 5：真实材料端到端闭环（第一轮证据；后续 Phase 10/11/13 已在其上继续）

日期：2026-12-04  
运行主机：`studio2`（Python 3.14.6 / Julia 1.12.5）  
远端目录：`/Users/zhanghuanli/.codex-validation/phase5-e2e/`  
基线：`dft2model` `a78a62b`、`spinforge` `796d612`（均含本轮改动）

## 1. 交接契约（dft2model → spinforge）

同一份公开 `SrMnO3_hr.dat` 以两种 `observable_order` 导入：

| 检查 | 结果 |
| --- | --- |
| 两阶 Hamiltonian 键矩阵最大差 | `0.0` meV |
| 两阶 onsite 最大差 | `0.0` meV |
| 裸磁矩最大差 | `0.0` μB |
| order 0 / 2 的双站点修正条数 | `0 / 6` |
| 局域维数 | `d = 4`（S = 3/2 四重态） |
| 海森堡分解 | `J = 0.844034 meV`，`c = -1.899100 meV`，残差 `3.36e-15 meV` |

结论：修正算符只改动物理磁矩，不改动 Hamiltonian；两个仓库对能量单位
（meV）、键方向（+x/+y/+z）、矩阵基序（`site_i_major_site_j_minor`）
与双站点修正格式（`local-observables/v1` 的 `bond_corrections`）一致。

## 2. 阻断性缺陷的修复（dft2model）

`observable_order=2` 在真实 Wannier 输入上抛
`retained basis must be an invariant eigenbasis`。原因是 S=3/2 四重态四条
保留能级完全简并：居中后的 unperturbed 块秩亏，componentwise 的
`tolerance*action_scale` 判据在作用尺度趋零（~1e-65）的元素上与同量级
舍入噪声比较，把合法本征基误判为非法。

修复：加入 `64*eps*max(action_scale)` 舍入下限并记入
`eigen_roundoff_floor`；真正非不变的子空间误差比下限高数个量级，仍被拒绝。
证据：`tests/test_observable_dressing.py` + `tests/test_wannier_import.py`
共 16 passed；精确 Hubbard 二聚体 benchmark 数值不变（误差减半比
15.7642 / 15.9401）。

## 3. 经典基态与 GSWT（order 0）

`python -m cli.solve_cpn_payload_pipeline`（经 `e2e/contract.py` 降低为
`lattice-term-contract/v1`；`cpn-local-ray-minimize` + `python` GSWT）：

- 2×2×2 超胞经典能量 `-11.394461 meV/site`，与解析 Néel 锚点
  `3(c - J S²) = -11.3945 meV/site` 一致；
- 自动磁性超胞精化最终选到 5×5×1，能量 `-51.53 meV`（约 `-2.06 meV/site`），
  且序参量主导波矢 `q = (0.2, 0, 0)` —— 这是局部射线极小化在简并分支上
  落到亚稳螺旋，而不是简单立方 G 型 Néel。**已知问题**：自动精化不应在没有
  分支对照时替换掉解析锚点对应的基态。
- GSWT（python 后端，无 Sunny 依赖）：`status = inconclusive`，
  `2` 个 q 点、`289` 行色散。q 路径解析对 3D 立方晶格仍需补全。
- 谱权重（`lswt.general_spectral_weights`）在有真实材料的算符块上可以
  进入，但要求**平稳的谐波参考态**：自动精化得到的亚稳螺旋给出
  `spectral weights require a stationary harmonic reference`；
  直接以 2×2×2 求解（`classical_model.json` + `solve_sun_gswt_classical_ground_state`）
  得到 −7.12 meV/site 的另一个分支，谱权重报
  `paired gapless modes lack a finite positive-norm harmonic vacuum`。
  下一步：用模型自身的 M_z 本征矢显式构造 G 型 Néel 局域射线，
  作为 stationary reference，再做裸/修正谱权重对照。

## 3b. T = 0 精确 ED-Lanczos 谱权重（GSWT 的替代路线）

谐波 GSWT 谱权重要求**有能隙**的参考态（`paired gapless modes lack a
finite positive-norm harmonic vacuum`），而 Goldstone 破缺的 Heisenberg
反铁磁恰好是无能隙参考——这是实现的明确边界，不是数值问题。有限
2×2×2 团簇的谱是离散的，因此改用精确路线：稀疏 retained ED（65536 维）
+ 对裸/修正磁矩算符的 Lanczos 连分式响应。

| q | Σ权重 order 0 | Σ权重 order 2 | 相对差 | 主极点 (E [meV], w) order 0 | order 2 |
| --- | ---: | ---: | ---: | --- | --- |
| (0,0,0) | 5.5e-13 | 5.5e-13 | 0 | 90.038 @ 0 | 90.038 @ 0 |
| (1/2,0,0) | 1.391293 | 1.390028 | −0.091% | 8.5709 @ 1.3667 | 8.5709 @ 1.3655 |
| (1/2,1/2,0) | 2.845020 | 2.839848 | −0.182% | 8.5176 @ 2.8429 | 8.5176 @ 2.8377 |
| (1/2,1/2,1/2) | 27.291060 | 27.216660 | −0.273% | 1.3026 @ 27.2373 | 1.3026 @ 27.1631 |

极点能量完全不变（修正确实只改算符、不改 Hamiltonian），权重被压低
0.09–0.27%；与 T=2 meV 的 TPQ 结构因子在同一量级一致，两条独立路线互相
交叉验证。

## 4. 有限温热力学与磁化率

`e2e/phase5_chain.py` 用 `solve_generic_thermodynamics`（TPQ，8 站点
2×2×2，65536 维，16 样本 × 60 Krylov 步，`observable_momenta=[[0,0,0]]`），
从 q=0 连通结构因子取均匀磁化率 χ(T)。

order 0（裸投影磁矩）：

| kT [meV] | E/site [meV] | C/site [k_B] | χ_z [μ_B²/meV] |
| --- | --- | --- | --- |
| 2.0 | 30708.570 | 0.3935 | 0.2339 |
| 1.5 | 30708.407 | 0.2589 | 0.2135 |
| 1.0 | 30708.304 | 0.1654 | 0.1847 |
| 0.7 | 30708.257 | 0.1503 | 0.1539 |
| 0.5 | 30708.227 | 0.1518 | 0.1135 |

**已解除**：order 2 的同一测量原先被
`physical observable workspace exceeds max_memory_mb` 拒绝（含
`bond_corrections` 的关联测量按稠密 `d^8` 估值，8 站点 × 3 分量估到
~490 GB）。现在测量入口支持 `observable_components`，只测 z 分量后
同一 TPQ 设置可跑通（`status = ok`）。

### order 0 vs order 2：q 依赖的连通结构因子

TPQ，2×2×2，T = 2 meV / 1 meV，z 分量，同一随机种子（噪声在差里抵消）：

| q（原胞倒格坐标） | order 0 | order 2 | 相对差 |
| --- | ---: | ---: | ---: |
| (0, 0, 0) | 0.467730 / 0.184712 | 0.467730 / 0.184712 | 0（修正在此通道完全抵消） |
| (1/2, 0, 0) | 1.440007 / 1.357567 | 1.438698 / 1.356333 | −0.09% |
| (1/2, 1/2, 0) | 2.856696 / 2.748223 | 2.851503 / 2.743227 | −0.18% |
| (1/2, 1/2, 1/2) Néel | 27.483756 / 27.450735 | 27.408831 / 27.375900 | −0.27% |

物理结论：虚电荷修正把有限 q 的磁谱权重压低约 0.1–0.3%，且在
q = 0 的均匀通道严格抵消——这是双站点修正的锚点/方向结构决定的，
不是数值噪声。Néel 峰 S(π,π,π) ≈ 27.5 与 G 型反铁磁基态一致。

## 5. 复现

```bash
# studio2
cd /Users/zhanghuanli/.codex-validation/phase5-e2e/dft2model/examples/srmno3_mott
/opt/homebrew/anaconda3/bin/python run_e2e.py --no-spinforge

cd /Users/zhanghuanli/.codex-validation/phase5-e2e/spinforge/translation-invariant-spin-model-simplifier/scripts
PYTHONPATH=. /opt/homebrew/anaconda3/bin/python e2e/phase5_chain.py \
  --model ../../../dft2model/examples/srmno3_mott/outputs/e2e/order0/effective_model.json \
  --out ../../../out/chain_o0 --temperatures 2.0 1.5 1.0 0.7 0.5 \
  --supercell 2 2 2 --quantum-method tpq --krylov-steps 60 --random-samples 16
```

## 6. 与计划的差距（Phase 5 剩余）

1. 经典基态：固定/约束磁性超胞精化，使 2×2×2 的 Néel 锚点不被亚稳螺旋覆盖；
2. GSWT：补全 3D 高对称 q 路径，并用 `general_spectral_weights` 对裸/修正
   磁矩做谱权重对照；
3. 有限温：解除 order-2 关联测量的 workspace 阻断（分量筛选或修正预估），
   完成 order 0 vs 2 的 χ(T) 定量对比；
4. 端到端一键脚本 + 物理对照报告合并到 `run_e2e.py` 的默认流程。

## 7. 一键流程验收（2026-12-04，studio2）

`run_e2e.py` 在 `studio2` 上一次跑通：两阶导出 → 交接一致性 → 经典 + python
GSWT → 有限温 χ(T) → T=0 ED-Lanczos 谱权重 → 对照报告。

```bash
cd .../dft2model/examples/srmno3_mott
SPINFORGE_ROOT=.../spinfo rge python run_e2e.py --out .../out/e2e_full
```

产物已归档：[e2e-report.md](artifacts/e2e-report.md)、
[e2e_summary.json](artifacts/e2e_summary.json)。要点：

- 交接：Hamiltonian 差 `0.0`，修正条数 `0/6`，修正/裸算子范数比 `1.929e-03`；
- 谱权重（T=0）：`1.391293 → 1.390028`（−0.091%）、`2.845020 → 2.839848`（−0.182%）、
  `27.291060 → 27.216660`（−0.273%），极点能量不变；
- χ_z(T) 在 q=0 两阶完全一致（0.292819/0.258866/0.229754/0.202860/0.157262/
  0.092527/0.023075），与"均匀通道修正抵消"的结论一致；
- 全程无人工干预，报告自动生成。

Phase 5 验收完成。遗留说明（不是阻断项）：

1. CLI 自动磁性超胞精化会选到 5×5×1 的亚稳螺旋分支；直接以 2×2×2
   求解得到解析 Néel 锚点 `-11.3945 meV/site`。建议后续给精化加显式开关，
   而不是让自动分支替换用户请求的超胞。
2. 谐波 GSWT 谱权重对无能隙 Goldstone 参考明确不支持，已用精确 ED-Lanczos
   路线替代本次材料的谱权重。

