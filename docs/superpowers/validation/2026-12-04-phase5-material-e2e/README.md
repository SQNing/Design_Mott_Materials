# Phase 5：真实材料端到端闭环（进行中，第一轮证据）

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
  `2` 个 q 点、`289` 行色散。q 路径解析对 3D 立方晶格仍需补全
  （Γ–X–M–R–Γ），目前不足以做谱权重对照。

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

**已知问题**：order 2 的同一测量被
`physical observable workspace exceeds max_memory_mb` 拒绝。原因是含
`bond_corrections` 的关联测量把每个 4 站点查询按稠密 `d^8` 存储估值，
8 站点 × 3 分量的 300 个配对查询估到 ~490 GB（实际数据远小于此）。
需要（下一轮）：给测量入口加分量筛选（只测 z 分量），或按真实稀疏度
修正该预估。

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
