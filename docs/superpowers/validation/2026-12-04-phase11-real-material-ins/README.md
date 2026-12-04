# Phase 11：实验散射接口与 SrMnO3 真实材料有限温 INS/χ(T)（验收记录）

日期：2026-12-04  
主机：`studio2`

## 交付接口

- `quantum/scattering.py`：
  - `reciprocal_basis(lattice_vectors)`：由实空间晶格矢量得到倒格基（满足
    `a_i·b_j = 2πδ_ij`）；动量以**分数倒格坐标**给出，投影前先乘倒格基转笛卡尔；
    立方/正交晶格方向不变，非正交晶格（六角等）才出现差异；
  - `transverse_projector(q, reciprocal_lattice=None)`：INS 横向投影 `δ_ab − q̂_a q̂_b`；
  - `transverse_spectrum(spectra, q, reciprocal_lattice=None)`：`S_perp = Σ_a (1 − q̂_a²) S^{aa}`（自旋空间对角假设）；也接受完整张量（键为 "xx"/"xy"/…），此时用精确收缩 `S_perp = Tr((1−q̂q̂ᵀ) S^{ab})`；
  - `contract_transverse_tensor(tensor, q, reciprocal_lattice=None)`：非对角交叉项 `S^{ab}(a≠b)` 的精确收缩（含实性/共轭一致性检查）；
  - `finite_temperature_ins(..., include_cross_terms=True)`：走张量路径，输出 `s_perp`、`s_perp_diagonal_only` 与 `cross_terms` 三项；
  - `finite_temperature_ins(model, request)`：按模型 observable 的分量（x/y/z）逐个跑
    `finite_temperature_response`，再按 q 做横向投影；q=0 默认报错（投影子无定义），
    可选 `on_zero_q="mean"` 仅作诊断；
  - `write_spectrum_table`（CSV）与 `write_ins_json` 导出，供直接作图。
- 非对角交叉项的精确来源：新增
  `quantum.finite_temperature_response.finite_temperature_tensor_response`，
  返回完整 `S^{ab}(q,ω,T)`（对角项实非负、非对角项互为共轭）；
- 测试：`tests/test_scattering.py`（投影子幂等/横截性、q∥z 与 q∥x 权重、q=0 行为、
  组件选择、JSON 往返、倒格基正交性、立方不变性、六角晶格旋转后的权重、
  **张量收缩 = Tr(P M)、非共轭张量拒绝**）与
  `tests/test_tensor_response.py`（对角项与单分量响应一致、`S^{ab}=conj(S^{ba})`、
  交叉项非零、收缩实时性/非负性、`finite_temperature_ins(include_cross_terms=True)`
  端到端），studio2 全绿（53 passed）；
- `e2e/verify_cross_ins.py`：在 `S^{ab}` 非零的模型（各向异性场打破 SU(2)）上，
  交叉项对 `S_perp` 的贡献最大 0.6655（总强度 1.0610），对角近似的旧路径
  与其差 0.6655——说明交叉项在破缺 SU(2) 的体系里不可忽略；对各向同性
  Heisenberg（如 3D SrMnO₃，无外场）交叉项在收缩中抵消，旧数值不变。
- 多维纯化 MPS：`allow_multidimensional_mps` 开关（`quantum/dynamical_response.py`），
  默认关闭、显式开启；契约测试 `e2e/verify_multidim_mps.py` 在 2×2 方格 4 站点上
  对精确有限温 Lehmann：等时权重相对差 **2.8e-5**、复数 C(t) 距离 **4e-4**。

## 真实材料模型

来自 dft2model `examples/srmno3_mott/run_e2e.py` 的导出（order 0 与 order 2）：

- `local_dimension = 4`（S=3/2 多重态），立方晶格 a=3.81 Å，1 个 basis site；
- bond translations `+x`、`+y`、`+z`；`J = 0.844034 meV`，`c = −1.899077 meV`；
- observable `magnetic_moment` 含 `x, y, z` 三个分量；order 2 带 6 条键修正。

## 方法（2D slab 截断，已注明）

3D 2×2×2 团簇的 retained-ED 维度为 65536，稠密有限温 Lehmann 不可行；因此本记录
把模型截断为 **2×2×1 slab**（去掉 `+z` 键，并同步去掉 observable 的 `±z` 键修正），
团簇 4 站点、维度 256，走精确有限温 Lehmann：

- 有限温 Lehmann：`S(q,ω,T) = (1/Z) Σ_nm e^{−βE_n} |⟨m|O(q)|n⟩|² δ(ω−(E_m−E_n))`；
- INS：`S_perp(q,ω,T) = Σ_a (1 − q̂_a²) S^{aa}(q,ω,T)`；
- χ(T)：`χ = β·S_connected(q=0)`（z 分量，精确热力学）。

## 结果 1：χ(T)（order 0 vs order 2）

| T [meV] | χ_z order 0 | χ_z order 2 | 相对差 |
| ---: | ---: | ---: | ---: |
| 4.0 | 0.415164 | 0.415164 | ~1e-16 |
| 2.5 | 0.382103 | 0.382103 | ~1e-16 |
| 1.6 | 0.334851 | 0.334851 | ~1e-16 |
| 1.0 | 0.275782 | 0.275782 | 0 |

q=0 的均匀磁化率对虚电荷修正不敏感（修正键在 q=0 求和相互抵消），与 Phase 5
"q=0 χ 跨 order 相同"的结论一致。

## 结果 2：INS 横向谱权重（order 2 / order 0）

| q | T [meV] | 峰位 [meV]（两 order 相同） | ∫S_perp（order 0） | 相对权重差 |
| --- | ---: | ---: | ---: | ---: |
| (0.5,0,0) | 4.0 | 3.375 | 2.662908 | **−0.0909%** |
| (0.5,0,0) | 2.5 | 1.700 | 0.950200 | −0.0909% |
| (0.5,0,0) | 1.6 | 1.700 | 0.267168 | −0.0909% |
| (0.5,0,0) | 1.0 | 1.700 | 0.077547 | −0.0909% |
| (0.5,0.5,0) | 4.0 | 3.375 | 17.066948 | **−0.1818%** |
| (0.5,0.5,0) | 2.5 | 3.375 | 23.587794 | −0.1818% |
| (0.5,0.5,0) | 1.6 | 1.700 | 28.013189 | −0.1818% |
| (0.5,0.5,0) | 1.0 | 1.700 | 30.235929 | −0.1818% |
| (0,0,0.5) | 4.0 | 0.000 | 3.268459 | 0（slab 去掉 ±z 修正） |

- 虚电荷（order 2）把有限温 INS 权重压低 **0.0909%/0.1818%**（q 依赖的标量
  重整化，比例与温度无关）；
- 该比例与 Phase 5 的 T=0 ED-Lanczos 谱和之比（−0.091%、−0.182%）**一致**，
  是两条独立路线（T=0 谱权重、有限温 Lehmann）交叉吻合的证据；
- 峰位在 T=4 → 2.5 meV 时由 3.375 → 1.700 meV（热布居转移），两 order 相同；
- q=(0,0,0.5) 的修正为零是 slab 截断的直接结果，已注明。

## 晶格几何说明

- SrMnO3 为立方晶格（a=3.81 Å，对角），倒格基对角 ⇒ 横向投影与直接对分数坐标
  归一化一致，本记录数值不受影响；
- 非立方/非正交晶格必须用倒格基变换：六角晶格例子（`a1=(1,0,0)`,
  `a2=(1/2,√3/2,0)`）下 `q=(1,0,0)` 的 q̂ 为 `(√3/2,−1/2,0)`，同一组
  Sx=1、Sy=2、Sz=3 谱的 `S_perp` 由 5.0 变为 4.75（见单元测试）。

## 复现命令（studio2，`scripts/`）

```
PYTHONPATH=. python e2e/srmno3_slab_ins.py \
  --order0 <order0>/effective_model.json \
  --order2 <order2>/effective_model.json --outdir /tmp/srmno3_slab
PYTHONPATH=. SPINFORGE_JULIA_CMD=.../julia-fast.sh python e2e/verify_multidim_mps.py
```

## 工件

- `artifacts/srmno3_order{0,2}_effective_model.json`：两份 dft2model 导出；
- `artifacts/srmno3_slab_ins.json`：完整热力学 + 三 q 的三分量谱/S_perp；
- `artifacts/srmno3_order{0,2}_q0.csv`：q=(0.5,0,0) 的 Sx/Sy/Sz/S_perp 表（可直接作图）。

## 遗留

- 全 3D 2×2×2 的有限温谱需要纯化 MPS 路线；多维开关与 2×2 验证已完成，但 8 站点
  χ=32 的单分量 smoke 超过 10 分钟未完成，未在本轮收敛（后续可按 T=4 高温柔化预算再跑）。
- 横向投影假设自旋空间对角（模块只计算对角分量），非对角 S^{ab} 未实现。
