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

`quantum_method` 可显式设为 `exact` 或 `tpq`。显式 `sse`/`qmc` 请求保留严格的
SSE 能力检查；要允许其它方法接手，使用 `auto`。自动路由记录 `method_selection`
及 SSE 不适用的原因。局域维数不等于二、复数矩阵、顶点类型或符号检查失败是不同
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
- 这些不是能量本征态抽样，也不是逐个样本都含有全部非对易物理量；一般算符期望直接从热迹计算。

`return_probabilities=true` 同时输出基底概率。SSE 当前不输出这种完整基底分布，
所以请求它或 `basis_samples` 会让自动路由使用 exact/TPQ。SSE 的熵、自由能不是
现有算符串估计器的输出；要求这些量时显式选择 exact/TPQ。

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
入口当前不实现有限温 charge/irrep 请求，会明确拒绝而非忽略。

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

## 能力边界

任意有限 Hermitian 矩阵有统一计算入口；不意味着任意大问题都能高效解决。
exact 的稠密存储约随维数平方增长，TPQ 至少保存 Hilbert 空间向量和 Krylov 基底，
多站点乘积空间维数仍呈指数增长。符号问题模型可交给复振幅方法，但不能据此声称
普适高效地解决了符号问题。无限维局域空间需要用户选择物理截断。

后端是 NumPy/SciPy 的精确/随机热迹及仓库内的 SSE；DMRG 使用 ITensorMPS/ITensors，
基态 VMC 使用 NetKet。旧的普通自旋 FTLM/TPQ 积分接口保留给显式 legacy 请求，
包括 `method=ftlm/both` 或 `samples/lanczos_steps/fields`；新接口使用
`quantum_method=tpq`、`random_samples` 和 `krylov_steps`。

参考：[canonical TPQ](https://arxiv.org/abs/1302.3138)、
[QuSpin](https://quspin.github.io/QuSpin/)、
[SciPy matrix exponential](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.expm.html)。
独立软件比较脚本位于 scripts/validation/thermal_benchmark.py，预期答案不进入产品路由。
