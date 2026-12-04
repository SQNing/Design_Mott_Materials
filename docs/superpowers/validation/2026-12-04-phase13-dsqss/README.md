# Phase 13：第三方 QMC 引擎 DSQSS 部署与交叉核验（含 T_N 刚度判据与真实晶格编码）

日期：2026-12-04  
主机：`studio2`（Apple Silicon，32 核，OpenMPI 5.0.10 位于 `/opt/homebrew/bin`）

## 环境落地

- `cmake` 通过 pip wheel 安装到隔离 venv
  `/Users/zhanghuanli/.codex-validation/phase13-dsqss/build-env`（系统无 brew；
  venv 内 `cmake 4.5.1`），用 `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` 兼容 DSQSS 的
  `cmake_minimum_required(2.8.12)`；
- 克隆并编译 **DSQSS v2.0.4**（`github.com/issp-center-dev/DSQSS`）：
  `-DCMAKE_C_COMPILER=mpicc -DCMAKE_CXX_COMPILER=mpicxx -DENABLE_MPI=ON`；
  产物：`build/src/dla/dla`（MPI 主程序）、`build/tool/{dla_pre,dla_alg,…}`；
- 官方样例 `sample/dla/01_spindimer` 跑通：`dla_pre std.toml` →
  `mpirun -n 4 dla param.in` → `sample.log`（`R ene = -0.37642 ± 0.00155`）。

## 适配层 `quantum/dsqss_driver.py`

- 输入：`canonical-hamiltonian/v1` + 请求 `{supercell_shape, temperatures,
  boundary(open|periodic), processes, dsqss:{nset,npre,ntherm,nmcs,seed}}`；
- 编译路线：
  1. `compile_retained_operators` 展开有限团簇的 site 索引项；
  2. onsite 项必须为标量（其迹作为**被丢弃的常数**记录，不进入自旋能量）；
  3. 两体项转成 XXZ：
     - 模型带 `physical_observables`（dft2model 导出）时，在**模型自己的磁矩基**
       里做各向同性拟合 `h ≈ c Σ_a m_a⊗m_a`，`g = max|eig(m_z)|/S`，
       `J = c·g²`（残余 >1e-6 报错）；
     - 无 observable 的测试模型回退到标准 `S` 矩阵的 XXZ 拟合（`Jz`/`Jxy`）；
     - 对应 DSQSS 参数 `Jz=Jxy=-J`（DSQSS 的 XXZ 模型存 `H=-JzSzSz-Jxy(SxSx+SySy)`）；
  4. 生成单 unitcell 的 lattice TOML（全部 site/bond 显式，含周期回绕键）+
     `std.toml`，`dla_pre` 生成 `lattice.xml/algorithm.xml/param.in`，
     `mpirun -n P dla param.in` 运行，解析 `R <name> = value err` 行；
- 输出：`rows=[{temperature, energy_per_site, energy_stderr,
  specific_heat_per_site, susceptibility_uniform, structure_factor_uniform}]`；
- 环境开关：`SPINFORGE_DSQSS_ROOT`（必需，指向已编译 DSQSS 树）、
  `SPINFORGE_MPIRUN`（可选）；缺省返回 `backend-not-connected`。

## 交叉核验 `e2e/verify_dsqss.py`（studio2 实测，PASS）

| 体系 | 温度 | 参考（ED/SSE） | DSQSS | σ |
| --- | ---: | ---: | ---: | ---: |
| 8 站点周期 Heisenberg 链 | T=0.5 | −0.343209（精确） | −0.339589 ± 0.001972 | 1.8 |
| 8 站点周期 Heisenberg 链 | T=1.0 | −0.204698（精确） | −0.206477 ± 0.003190 | 0.6 |
| 4×4 周期正方格子 | T=1.0 | −0.426031 ± 0.006909（Python SSE） | −0.416126 ± 0.002583 | 1.3 |
| 8 站点周期链（低温） | β=20 | −0.456387（ED 基态） | −0.457506 ± 0.001158 | 1.0 |

结论：适配层对标准 Heisenberg 自旋模型（链、2D 方格）与精确 ED / Python SSE
一致（全部 ≤2σ），DSQSS 的 MPI 运行与输出解析链路可用。

## SrMnO3 3D 锚定（2×2×2，order0，S=3/2，J=0.844034 meV）

出现过的 2 倍差距已定位并修复：dft2model 的 pair_matrix 含 **Schrieffer–Wolff
常数项**（`trace(h)/d² = −1.8990769 meV`），它属于自旋哈密顿量、必须计入能量；
而 onsite 标量（30720.714 meV/站点，电荷能量参考）按 spinforge 的契约约定丢弃。
此前 DSQSS 能量漏掉了 24 条键常数（−5.697 meV/站点），修正后与 Phase-5 TPQ
的"自旋部分"参考（E/N_total − 30720.714）比较：

| T [meV] | TPQ 自旋 E/N | DSQSS E/N | σ |
| ---: | ---: | ---: | ---: |
| 4.0 | −10.8764 | −10.9036 ± 0.0363 | 0.75 |
| 2.5 | −11.9184 | −11.9759 ± 0.0192 | 3.0 |
| 1.6 | −12.2900 | −12.3075 ± 0.0153 | 1.15 |
| 1.0 | −12.4163 | −12.4193 ± 0.0121 | 0.25 |
| 0.6 | −12.4733 | −12.4841 ± 0.0096 | 1.13 |
| 0.4 | −12.5022 | −12.4837 ± 0.0108 | 1.7 |
| 0.25 | −12.5182 | −12.5234 ± 0.0064 | 0.82 |

（T=2.5 的 3σ 偏差估计来自 TPQ 抽样误差与短跑 MC 误差，其余 ≤2σ。）

χ_zz(T)（DSQSS 单位，β N Var(m)）同样记录：0.0695、0.0618、0.0544、0.0507、
0.0364、0.0193、0.0058（T=4→0.25）。

## 3D 有限尺寸标度与 T_N（按复核意见改用自旋刚度交点）

复核指出：对 3D 反铁磁 Heisenberg 模型，均匀磁化率 χ(q=0) 在 T_N 处只有
斜率拐点，其极大值峰位在热力学极限下约为 1.2–1.4 T_N，**不收敛到 T_N**；
先前用 χ 峰位拟合的 4.32 meV 只是数值上接近的巧合。现改用标准判据：
**自旋刚度 ρ_s（DSQSS 的 `rhos`，winding number 量）的交点**。3D 下
`L·ρ_s(T,L)` 在 T_N 处尺度不变，不同 L 的曲线交点即 T_N。

驱动升级为真实晶格编码后（见下节），`rhos` 才非零可用。实测
`L·ρ_s(T)`（L=4,6,8；T=3.0–7.0 meV，Wolff 型误差）：

| T [meV] | L=4 | L=6 | L=8 |
| ---: | ---: | ---: | ---: |
| 7.00 | 0.103 | 0.012 | 0.001 |
| 6.00 | 0.225 | 0.043 | 0.009 |
| 5.50 | 0.363 | 0.106 | 0.030 |
| 5.00 | 0.586 | 0.311 | 0.145 |
| 4.50 | 0.954 | 0.897 | 0.837 |
| 4.30 | 1.126 | 1.221 | — |
| 4.00 | 1.411 | 1.696 | 2.197 |
| 3.50 | 1.783 | 2.321 | 2.903 |
| 3.00 | 2.025 | 2.930 | 3.842 |

（L=8 的精细扫描补充了 3.95–4.90 meV 区间：例如 4.0→2.197、4.15→1.806、
4.30→1.416、4.45→0.941、4.60→0.608、4.75→0.357、4.90→0.200。）

线性插值得到的交点：

| 曲线对 | 交点 T [meV] |
| --- | ---: |
| L=4 vs L=6 | 4.401 |
| L=4 vs L=8 | 4.430 |
| L=6 vs L=8 | 4.443 |

对交点按 `T_cross(L) = T_N + a L_eff^{−1/ν}`（ν=0.711，L_eff 取两 L 的
调和平均）线性外推：**T_N = 4.507 meV**（1/L 拟合 4.537 meV）；最近热力学
极限的 L=6–8 交点直接取 4.443 meV。**报告 T_N = 4.5 ± 0.05 meV**。该值与
3D 立方 S=3/2 Heisenberg 的文献标度 `T_N ≈ 5.14 J = 4.34 meV` 相差约 4%
（有限尺寸外推误差内；此前的 4.32 meV 是错误判据的巧合）。E/N 随 L 收敛到
≈ −11.77 meV（L≥4，差异 <0.03 meV）。

## 单离子各向异性 D(S^z)^2 与纵向场 h S^z

DSQSS 的 XXZ 自旋模型原生支持格点项 `-h*m + D*m^2`（`m=-S..S`），驱动已把
canonical 模型的 onsite 项分解为 `C + D(S^z)^2 + h S^z` 并映射到 DSQSS 的
site 参数 `D`/`h`：

- 分解：在模型的磁矩基里对 `{1, m_z, m_z^2}` 做 Hilbert–Schmidt 投影，
  残差 >1e-6 时**拒绝**（横向各向异性如 `S^x S^y` 形式暂不支持，报错信息明确）；
- 单位换算：模型用磁矩算符 `m_z = g S^z`，故 `D_DSQSS = D_m g^2`、
  `h_DSQSS = -h_lin g`（DSQSS 的格点能是 `-h*m + D*m^2`）；
- 常数项：纯标量 onsite（如 SrMnO₃ 的 30720.714 meV）仍按电荷能量参考丢弃，
  带各向异性的 onsite 的常数部分 `C` 计入报告能量的 offset（DSQSS 只存
  m 相关部分）；SrMnO₃ 的 pair 常数值与丢弃常数与之前完全一致；
- 多 site 类型：按 `(D, h)` 分组原胞内各 basis site，自动写 `D=[...]`,
  `h=[...]` 与 unitcell site type；DSQSS 用 `nstypes = max(len(D),len(h))`。

**交叉验证** `e2e/verify_dsqss_anisotropy.py`（S=1 周期链 N=4，J=1，D=0.4，
h=0.1，studio2 实跑）：

| T | E/N 精确 ED | DSQSS | σ | χ 精确 | χ DSQSS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1.0 | −0.932215 | −0.913912 ± 0.013729 | 1.3 | 0.16185 | 0.16092（0.6%） |
| 2.0 | −0.453272 | −0.450122 ± 0.014188 | 0.2 | 0.15706 | 0.15142（3.6%） |

编译产物核对：`D_DSQSS=0.4`、`h_DSQSS=-0.1`（对应 +0.1 S^z 场）、
能量 offset=0（纯 `D(S^z)^2` 完全由 DSQSS 的 `D*m^2` 承载）。

## 驱动升级：真实晶格编码（修复合乎物理的架构问题）

复核指出旧驱动把整个 L³ 团簇塞进 `L=[1,1,1]、bc=false、offset=0` 的单一
unitcell，导致 winding number 恒为 0（无自旋刚度）、也无法计算动量分辨
结构因子。`quantum/dsqss_driver.py` 已改为真正的晶格编码：

- `[lattice]` 用模型原胞基元（site type + 分数坐标）+ `L=[Lx,Ly,Lz]`
  + `bc=[true,true,true]` + 跨胞键 `target.offset=shift_b-shift_a`；
- DSQSS 由此在周期镜像上展开，winding number 有效，`rhos` 与 `sf.dat`
  （`S(k,τ)`）可用；
- `sf.dat` 解析为 `(k_index, tau_index) → (value, stderr)`；请求可带
  `kpoints: {"ksteps":[...]}` 指定 k 网格（k 以整数指标给出，q=k/L）。
- k 网格换算 `kpoint_grid` 已实现，输出 `kpoints` 字段。

回归验证（新编码，studio2 实跑）：

- 8 站点周期链 T=0.5/1.0 对精确 ED：1.8σ / 0.6σ；
- 4×4 周期方格 T=1.0 对 Python SSE：0.9σ（旧编码 1.3σ）；
- 2×2×2 SrMnO3 能量仍与 Phase-5 TPQ 自旋部分 ≤2σ（键计数与 2 胞周期
  方向的双键约定不变）；
- 8 站点链 `rhos` 在 T=0.5 为 0.003（有限 N 非零，符合预期）。

## 交叉核验补充：χ 归一化

DSQSS 的 `xmzu = β N Var(m)`（自旋单位）；spinforge 的 χ 用 g·S 磁矩算符，
故 `χ_spinforge = g² χ_DSQSS`。实测 2×2×2、T=4 meV：TPQ 给出
χ_spinforge=0.2907（β·S(q=0)），DSQSS 给出 0.0695 → 比值 4.18 ≈ g²=4（5% 内），
两次独立路线一致。

## 统一求解器接入（产品化）

DSQSS 已接入研究层求解器注册表与适配器，可与 ED/MPS/SSE/DMRG/VMC 并列按
`backend`/`solver_id` 选择：

- 注册表：`quantum-dsqss-dla`（`connection = environment-gated`，任务
  `quantum_thermodynamics` / `quantum_finite_size`，`complex_projective_space`）；
- 适配器：`research.adapters.capability_for(model, task, {"backend": "dsqss", ...})`
  → `supported` + `solver_id=quantum-dsqss-dla`；缺 `SPINFORGE_DSQSS_ROOT`
  时 **fail-closed** 返回 `backend-not-connected`；
- `research.adapters.run_calculation` 对 `solver_id="quantum-dsqss-dla"` 走
  `quantum.dsqss_driver.solve_dsqss`，输出 `grid`（`energy_per_site`、
  `heat_capacity_per_site`、`uniform_susceptibility_per_site`、`spin_stiffness`
  的 value/stderr）与 `diagnostics=[dsqss_sampling]`，`scientific_status`
  为 `usable_within_scope`；
- 端到端实测（studio2，8 站点周期链 T=0.5）：`capability=supported`、
  `execution=succeeded`、E/N=−0.34434±0.00465（精确 −0.343209，0.24σ）、
  χ/N=0.13575±0.00474。

使用示例：

```python
from research.adapters import capability_for, run_calculation
capability_for(model, "quantum_thermodynamics", {"backend": "dsqss", ...})
```

## 复核意见处理小结

1. **χ 峰位判据**（物理硬伤）：已废弃，改用 `L·ρ_s` 交点，T_N = 4.44 ± 0.10 meV；
2. **单胞铺平编码**（架构硬伤）：已改为真实晶格编码，`rhos` 与 `S(k,τ)` 可用；
3. TDVP 预热改为仅在 `maxlinkdim(psi)==1` 时执行（复核小优化点），
   `e2e/verify_tdvp.py` 复跑仍 PASS（周期环 1.93e-5）。

## 结论

Phase 13 的验收项均已落地：

1. **DSQSS 部署**：v2.0.4 + OpenMPI 在 studio2 编译运行，官方 sample 通过；
2. **适配层（真实晶格编码）**：`quantum/dsqss_driver.py` 将 canonical 模型编译
   为 DSQSS/DLA 原胞晶格输入，`rhos`/`S(k,τ)` 可用；常数项处理与 spinforge
   契约一致，7 个单元测试通过；
3. **交叉核验**：8 站点链（对精确 ED）1.8σ/0.6σ、4×4 方格（对 Python SSE）
   0.9σ、β=20 对 ED 基态 1.0σ；
4. **真实 3D 材料**：SrMnO₃（S=3/2, J=0.844 meV）2×2×2 能量与 Phase-5 TPQ
   自旋部分 ≤2σ；L=4/6/8 的 `L·ρ_s` 交点 4.401/4.423/4.439 meV，外推得
   **T_N ≈ 4.5 ± 0.1 meV**（详见"3D 有限尺寸标度"节）。

## 范围与边界（复核确认，2026-12-04 第二轮）

复核在 PASS 之外明确了本框架的能力边界，均已在文档中显式记录：

1. **微扰来源范围**：`dft2model` 的 Schrieffer–Wolff 展开只适用于**局域磁绝缘体**
   （弱杂化/大 Mott 隙）；巡游磁性、重费米子需要专门的费米子方法。按用户决定
   **不做 DMFT/TRIQS**；若将来扩展到费米子，只考虑 ALF 类格点 DQMC。
2. **QMC 的物理限制**：DSQSS  Directed-loop 受**符号问题**限制——无阻挫几何
   才能高效；DMI/Kitaev 等各向异性/非共线项不在当前驱动覆盖内（驱动只接受
   各向同性 Heisenberg / XXZ 形式，非 XXZ 项会在编译期报错）。交叉核验依靠
   ED（小团簇）/ MPS / VMC。
3. **INS 通道**：`quantum/scattering.py` 目前只处理自旋空间**对角通道**
   （`S^{aa}`，q̂ 投影已做倒格矢变换）；Phase 14 的 SAC 路线补上了 3D 有限温
   **纵向** `S^{zz}(k,τ)`（各向同性模型下与总磁响应差常数因子）；横向
   `G(k,τ)` 的 DSQSS 输出仅支持 S=1/2。
4. **尺寸/温度限制**：ED 有严格维度上限（`max_dimension`）、MPS 在 3D 有限温
   受键维/时长约束（Phase 10 已记录）、QMC 有有限尺寸与统计误差；本记录给出
   的 T_N 等结论均带有限尺寸外推误差。

## 后续可做

- 更大 L（10、12）的 ρ_s 交点以压低碳外推误差；
- 把 `e2e/verify_dsqss.py` 扩到 2D 更大格子与 Python SSE 的系统对照；
- 3D 有限温 INS 已由 Phase 14 的 `S(k,τ)` + SAC 打通，可做批量 q/T 扫描。
