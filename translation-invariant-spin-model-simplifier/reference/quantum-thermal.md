# 通用有限温与 Hamiltonian 采样

`quantum_thermodynamics` 接受完整有限周期模型。普通自旋需要明确给出 `spin`；
retained-local 输入使用提供的局域矩阵，任意局域维数，不把多重态自动解释成某个自旋。
当前规范模型入口支持同一局域维数的一体/二体项；下面的有限算符 API 还支持不同站点
具有不同维数以及任意体数的完整局域矩阵。

## 从 dft2model 导出的模型计算

沿用 research 的 model_file/source 入口，提交动作：

```json
{
  "action_id": "thermal",
  "type": "calculate",
  "task": "quantum_thermodynamics",
  "reason": "计算完整多重态模型的有限簇 Gibbs 系综。",
  "settings": {
    "supercell_shape": [2, 2, 1],
    "temperatures": [0.2, 0.5, 1.0, 2.0],
    "quantum_method": "auto",
    "max_memory_mb": 4096,
    "basis_samples": 1000,
    "observables": ["physical_observables", "physical_correlations"]
  }
}
```

温度与 Hamiltonian 使用相同能量单位，k_B=1。例如模型能量为 meV，温度输入也为
meV，不能直接当作 Kelvin。物理算符保持自身单位，例如磁矩的 mu_B。

自动选择使用完整模型和资源估计，不匹配文献模型名称：

| 路线 | 选择与输出 |
| --- | --- |
| exact | 小空间且稠密内存足够时，完整谱计算对数配分函数、能量、自由能、热容、熵及物理算符 |
| SSE | 更大空间在完整局域矩阵、支持顶点和符号检查全部通过时可选；不分配全 Hilbert 向量 |
| TPQ | 一般实/复 Hermitian H，用随机热态估计热迹；不要求正 Monte Carlo 权重 |
| MPS purification | 显式选择，或 auto 的全 Hilbert 向量预算不足且 SSE 不适用时；用纯化 MPS 表示完整有限温系综 |

`quantum_method` 可显式设为 `exact`、`tpq`、`mps`（别名 `purification`）。显式 `sse`/`qmc` 请求保留严格的
SSE 能力检查；要允许其它方法接手，使用 `auto`。自动路由记录 `method_selection`
及 SSE 不适用的原因。多能级 SSE 已支持通过完整矩阵检查的非简并可加整数荷与
实符号规范；默认尝试并验证局域基底序号荷，需要时可在 `sse_settings.sse_charges`
提供显式荷标签。详见 [SSE 顶点与测量](quantum-sse.md)。复数矩阵、荷不守恒、顶点类型或符号检查失败是不同
原因，不能一概解释为已证明存在不可消除的符号问题。

`thermal_exact_threshold` 默认 512，只是自动算法选择阈值，不是 Hilbert 空间上限。
显式 `exact` 可在资源允许时超过它。没有默认 N、维数或空间方向硬上限；
`max_memory_mb` 预检实际工作区，用户明确给出的 `max_dimension` 对自动路由也生效。
大尺寸 SSE 的 Hilbert 维数用符号/对数元数据表示，避免创建不可序列化的大整数。

## 随机热态和抽样的含义

TPQ 使用独立复随机相位向量、完全再正交化的 Hermitian Lanczos，以及小 Krylov
矩阵的热指数。`random_samples` 默认 16，`krylov_steps` 默认 80，
`krylov_tolerance` 默认 1e-9；均可设置。数值比较相邻 Krylov 空间的归一化热态和
权重，未满足诊断时返回 `inconclusive`。该比较是收敛诊断，不是严格误差上界。

热迹贡献按分子/分母分别求和，再取比值。误差条使用随机向量之间的 delete-one
jackknife；它不包含有限样本偏差、Krylov 截断、浮点误差或有限尺寸效应。
不同温度共享随机向量，因此温度点误差相关。应比较更多随机向量、更大 Krylov
空间和多个有限尺寸，不能把小标准误差当作所有近似均已消失。

`basis_samples` 请求的是在输入计算基中测量 Gibbs 密度矩阵的构型：

- exact 给出 `exact_gibbs_diagonal` 的独立分类抽样；任意非对易 Hamiltonian 都可测量其基底分布。
- TPQ 给出 `tpq_estimated_gibbs_diagonal`；样本对同一个估计分布条件独立，共享该分布的估计误差。
- MPS 给出 `purification_approximate_gibbs_diagonal`，从最终纯化态作 Born 抽样并丢弃辅助态标签；共享时间步和 MPS 截断偏差。
- 这些不是能量本征态抽样，也不是逐个样本都含有全部非对易物理量；一般算符期望直接从热迹计算。

`return_probabilities=true` 同时输出基底概率。SSE 当前不输出这种完整基底分布，
所以请求它会让自动路由使用 exact/TPQ；MPS 支持 `basis_samples`，但不枚举整个基底概率。SSE 的熵、自由能不是
现有算符串估计器的输出；要求这些量时显式选择 exact/TPQ/MPS。

## 有限矩阵、稀疏矩阵和任意局域维数

在 scripts 可导入的环境中：

```python
from quantum.thermal_hamiltonian import matrix_hamiltonian, local_hamiltonian
from quantum.thermal_trace import thermal_trace

# H 可以是 NumPy dense、SciPy sparse；完整 H 必须 Hermitian。
h = matrix_hamiltonian(H, local_dimensions=[2, 3, 2], max_memory_mb=4096)
result = thermal_trace(h, {
    "temperatures": [0.2, 1.0], "thermal_method": "tpq",
    "random_samples": 64, "krylov_steps": 120,
    "basis_samples": 1000, "max_memory_mb": 4096,
}, observables={"measured_operator": O})

# 12x12 的 three_body_matrix，其张量因子顺序明确是 site 2、0、1。
h = local_hamiltonian([2, 3, 2], [((2, 0, 1), three_body_matrix)])
```

该 API 不需要晶格平移对称性。费米子模型可传完整 Fock 空间矩阵或已经包含费米
符号的 matvec；局域张量接口不自动补充 Jordan–Wigner 串。可以传预先选择的对称
子空间矩阵，但得到的是该输入子空间中的系综，不能冒称全空间配分函数。规范模型
的 exact/TPQ 入口当前不实现有限温 charge/irrep 请求，会明确拒绝而非忽略。
MPS 入口已支持显式整数 `conserved_charges` 的全 Gibbs 热迹，以及 `charge_sectors`
的固定物理总荷热迹；后者使用精确计数和 canonical Bell 初态。详见
[守恒荷 MPS](charge-conserving-mps.md)，两种系综不能混用。

SciPy `LinearOperator` 需要显式 `hermitian=True`。这是调用方的声明，不是随机
探测得到的 Hermiticity 证明；内部 matvec 的工作内存仍由调用方负责。为了保留小
能隙的精度，传入已中心化的算符，并用 `energy_offset` 单独给出常数。例如：

```python
h = matrix_hamiltonian(centered_linear_operator, hermitian=True,
                       energy_offset=1e14, max_memory_mb=4096)
```

exact 在物化矩阵后再中心化；TPQ 对不透明 matvec 估算大能量零点的舍入风险。
事后减常数不能恢复 matvec 内部已经损失的有效位数，诊断不足时不会报告成功。
显式可观测量也保持中心化统计，常数不会人为放大 jackknife 误差。

JSON 文件入口及可运行示例：

```sh
PYTHONPATH=translation-invariant-spin-model-simplifier/scripts \
python -m quantum.thermal_cli \
  translation-invariant-spin-model-simplifier/scripts/quantum/examples/thermal_matrix.json \
  --output thermal-result.json
```

## 有限温 MPS

MPS 后端使用 ITensorMPS/ITensors。每个站点把维数为 d 的物理态与辅助态融合为
维数 d²，初始态是各站点物理—辅助最大纠缠对的乘积。只让 Hamiltonian 作用于
物理部分，采用二阶对称虚时间分解，累计每一步归一化以计算 logZ。
能量和热容由完整 H 与 H² 的收缩得到，熵和自由能由 logZ 得到。

```json
{
  "quantum_method": "mps", "supercell_shape": [20, 1, 1],
  "betas": [0, 0.5, 1, 2], "mps_beta_step": 0.05,
  "mps_maxdim": 64, "mps_cutoff": 1e-12,
  "mps_convergence_tolerance": 1e-4,
  "mps_truncation_tolerance": 1e-8,
  "max_memory_mb": 4096, "basis_samples": 1000
}
```

普通自旋模型另需明确的 `spin`；一般多重态不提供该字段。
默认运行三个独立的演化：给定步长/键维数、半步长/同键维数、半步长/双倍键维数
及十分之一 cutoff。最终报告第三个结果。`diagnostics.time_step_differences` 与
`bond_refinement_differences` 分别比较步长和键维数/截断，广延量按每站点比较；
显式算符按其输入单位比较。`refinement_difference` 不是统计标准误差或严格误差界。
任何诊断未过阈值时，结果为 `inconclusive`。

虚时间演化本来就改变范数，不能把范数变化全当成截断误差。相邻门在截断前直接
收缩得到精确作用范数，再与截断后范数比较。非相邻门先移动站点至相邻、施加门、
再恢复次序，分别记录两个酉移动和局域门 SVD 的范数损失，避免不同阶段相互抵消。仍应检查累计丢弃范数、不同键维数及时间步，
不应只看单步最大值。通过经验收敛诊断不证明任意温度或无限尺寸的精确性。

站点次序沿用有限 1D/2D/3D 蛇形排序，也接受 `mps_order`。没有固定链长、宽度或
局域维数上限；资源预检覆盖完整局域门、MPO、MPS、热容所需的双 MPO 收缩、细化运行和输出。宽截面、低温
或大局域维数可能需要很大资源。默认没有执行超时，只有显式 `mps_timeout_seconds`
会施加用户要求的超时。

长计算可显式设置 `mps_checkpoint_dir`（独占的任务目录），
`mps_checkpoint_interval`（默认每10个完整虚时间步）和 `mps_resume`（默认 false）。
三组细化各自保存 MPS、物理指标、归一化、温度与步数、已测量结果和随机数状态。
每个温度完成后也保存。恢复跳过完成步骤；`execution.new_steps` 与
`resumed_steps` 区分本次和已有工作，`execution.runs` 提供门构造、站点移动、
局域收缩、分解、测量和保存的累计计时。计时区域不包含 Julia 启动，也不等于进程总耗时。
目录中的 `progress.json` 记录最后一个持久化步骤及 worker PID。

同一任务目录绑定完整编译模型、温度、步长、三组键维数/截断设置、观测算符、随机种子、
源码及 Julia/ITensor 环境。改变物理或数值设置须另选目录；内存预算与保存间隔可调整。
已有目录需要 `mps_resume: true`，不能无意覆盖旧任务。协调进程与 Julia worker 分别
持锁，因此协调进程退出但 Julia 还在运行时，第二个 worker 也不能覆盖它的进度。
没有显式目录则不写检查点。自动路由选择其它后端时会拒绝这些 MPS 运行设置。

检查点是同一受信任本地计算的 Julia Serialization 重启文件，不是外部数据导入格式。
加载前检查长度预算、源码/环境身份和 SHA256 摘要，再检查 MPS 指标、范数、系综荷、
进度与已完成测量。该格式不接收来源不明的文件；Julia 的反序列化本身不验证任意二进制
数据，详见 [Serialization 文档](https://docs.julialang.org/en/v1/stdlib/Serialization/)。
中断发生在保存之后时，最多重算尚未保存的完整步及当前未完成步；保存使用原子重命名。

所有 Hamiltonian 条目严格为实数时，后端使用实数 MPS、门和 Hamiltonian MPO；
任何非零虚部都会保留复数路径。复杂观测算符不因此丢弃虚部。
局域门计算复用截断前已构造的演化张量，并以 ITensorMPS 的
[`replacebond!`](https://docs.itensor.org/ITensorMPS/stable/MPSandMPO.html) 分解相邻双站点张量；
原有的范数损失、时间步及键维数诊断仍然执行。
有限键维数若截断一个近简并 Schmidt 多重态，实数和复数运算的舍入可能选择不同
保留子空间，产生不同的近似轨迹。因此旧复数路径与新实数路径不保证逐位一致；
必须看原有细化与截断诊断，不能仅凭时长缩短称物理结果收敛。同一源码、环境和
算术路径的检查点恢复另行验证结果一致性。

非周期、不同局域维数的有限 onsite/pair 图可使用低层接口：

```python
from quantum.thermal_mps import solve_local_purification
result = solve_local_purification(
    [2, 3, 2], [((2, 1), pair_matrix_6_by_6), ((0,), onsite_2_by_2)],
    {"betas": [0, 1, 2], "mps_maxdim": 32, "max_memory_mb": 2048},
    observables={"measured_operator": [((1,), local_3_by_3)]},
)
```

矩阵严格按列出的张量因子顺序解释。不从局域维数推断 spin、粒子数或费米符号。
当前 MPS 门路线支持 onsite/pair；更高体数矩阵仍可用上面的通用热迹 API。
Hamiltonian 与物理算符的标量常数分别保存；演化、涨落和细化比较使用中心化量，
最后恢复常数，避免大能量零点或大实数背景掩盖小的复数响应。

后端环境使用现有 `SPINFORGE_JULIA_CMD` 与 `SPINFORGE_DMRG_PROJECT`，缺少时明确
返回 `backend-not-connected`，不会伪造结果或静默改用其它模型。

方法参考：[Verstraete, García-Ripoll and Cirac (2004)](https://arxiv.org/abs/cond-mat/0406426)、
[ITensorMPS 时间演化文档](https://docs.itensor.org/ITensorMPS/stable/tutorials/MPSTimeEvolution.html)。

## 能力边界

任意有限 Hermitian 矩阵有统一计算入口；不意味着任意大问题都能高效解决。
exact 的稠密存储约随维数平方增长，TPQ 至少保存 Hilbert 空间向量和 Krylov 基底，
多站点乘积空间维数仍呈指数增长。符号问题模型可交给复振幅方法，但不能据此声称
普适高效地解决了符号问题。无限维局域空间需要用户选择物理截断。

后端是 NumPy/SciPy 的精确/随机热迹、仓库内的 SSE 和 ITensorMPS 纯化；DMRG 也使用 ITensorMPS/ITensors，
基态 VMC 使用 NetKet。旧的普通自旋 FTLM/TPQ 积分接口保留给显式 legacy 请求，
包括 `method=ftlm/both` 或 `samples/lanczos_steps/fields`；新接口使用
`quantum_method=tpq`、`random_samples` 和 `krylov_steps`。

参考：[canonical TPQ](https://arxiv.org/abs/1302.3138)、
[QuSpin](https://quspin.github.io/QuSpin/)、
[SciPy matrix exponential](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.expm.html)。
独立软件比较脚本位于 scripts/validation/thermal_benchmark.py，预期答案不进入产品路由。
