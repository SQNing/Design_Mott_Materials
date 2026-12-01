# ED 本征态、量子数与性质

在研究入口的 `quantum_low_energy` action 中启用 `settings.eigenstate_analysis`。
普通自旋和一般 retained-local 模型均可使用。输出保存在
`calculation.eigenstate_analysis`，schema 为 `eigenstate-analysis/v1`，报告也读取
这份已保存的结果，不重新计算。

`eigenvalues: "all"` 求完整的所选空间谱；未选 sector 时为整个有限体系，设置
`sz_total`/`momentum` 时为该 sector。`spectrum_complete` 和 `spectrum_scope`
明确这一区别。全谱根据内存预算使用 dense LAPACK，1024 维只是低能求解时的
算法切换阈值，不是全谱上限。`eigenvalues_only: true` 可只计算能量；它不能
同时要求本征态分析、态观测量或动力学，残差/本征矢正交性字段为 null。

没有固定站点数或 Hilbert 维数硬上限；`max_memory_mb` 在 sector 基底枚举和
对角化前检查资源。显式 `max_dimension` 是用户自己的所选 sector 上限，不会
被隐藏常数再次截断。超过 int64 的 product-state 编码使用 Python 整数，超过
256 维的局域自旋使用更宽的数字类型。全谱仍然需要各块二次存储、三次运算；
分块能减小计算，但不是任意模型都能获得同样倍数的缩减。

```json
{
  "task": "quantum_low_energy",
  "settings": {
    "supercell_shape": [4, 1, 1],
    "spin": 0.5,
    "eigenvalues": 8,
    "eigenstate_analysis": true,
    "observables": ["entanglement", "correlations", "structure_factor"]
  }
}
```

这是 action 的任务/设置片段，完整 action 仍需 `action_id`、`type`、`reason`。
普通自旋默认分析总自旋平方、总 Sz、各非平凡周期方向上的原胞平移。
总自旋平方只有在守恒、态具有确定取值并符合自旋 Casimir 谱时才输出 `spin`。
`sz_total` 与 `momentum` 扇区仍可使用；分析在已枚举的扇区基底中完成，不扩展到
完整的指数大 Hilbert 空间。已有扇区限制下的确切对易检查只证明该扇区内的守恒，
输出的 `conservation.scope` 会明确指出这一点。

## 一般局域多重态

局域维数不决定自旋。三能级可能是晶场 singlet + doublet，也可能是轨道态，不能
自动解释成 S=1。`dft2model` 产生的 retained-local 模型保留输入矩阵；其 ED 分析
默认只候选检查原胞平移。总磁矩、总角动量分量等必须用模型中已提供的
`physical_observables` 矩阵定义：

```json
{
  "supercell_shape": [4, 1, 1],
  "eigenvalues": 8,
  "eigenstate_analysis": {
    "charges": [
      {"name": "M_z", "observable_id": "magnetic_moment", "component": "z"}
    ],
    "resolve_degeneracies": true,
    "tolerance": 1e-8,
    "degeneracy_tolerance": 1e-9
  },
  "observables": ["entanglement", "local_density_matrices", "physical_observables"]
}
```

这里的 `magnetic_moment` 必须与模型里的 ID 一致，每个原胞基底站点都必须明确
提供该分量矩阵。`M_z` 是这些局域矩阵在整个有限簇上的和；是否守恒由 Hamiltonian
决定，不能因为命名为磁矩就认为守恒。可选择 `physical_correlations` 和现有
`observable_momenta` 输出逐态物理关联及结构因子。普通自旋使用 `correlations`、
`structure_factor`；两条路径的 `entanglement_cut` 都沿用原来的站点编号。

显式空间置换可在 retained-local 路径中添加：

```json
{"eigenstate_analysis": {"permutations": [{"name": "site_swap", "sites": [1, 0]}]}}
```

这表示两个站点的 Hilbert 因子交换，`sites[i]` 是原站点 i 的目的站点。它不包含
未提供的轨道、自旋旋转或内部相位。检查失败时不能解释成反演宇称。更一般的空间群
irrep 分解和反幺正时间反演标签不在当前接口内；时间反演不能简单当成 ±1 宇称。

## 如何读结果

每个 `states[index]` 对应顶层 `eigenvalues[index]`，包含能量残差、简并组编号、
`quantum_numbers`，以及选择的逐态 `properties` / `physical_observables`。
普通自旋的每个 `compare_sectors` 结果也包含该扇区各返回态的分析和所选性质。
原有顶层 `observables` 仍是返回的最低态/所选扇区最低态；谱隙和能级统计不作为
逐态性质重复。

- `expectation` 是期望值；Hermitian 算符另有 `variance`。
- `sharp` 表示该态是该算符的数值本征态，依据是实际算符作用后的残差。
- `operators[name].conservation` 保存对易/完整局域项变换检查及其作用空间。
  `conserved` 表示在报告容差内验证通过；`not_conserved` 来自完整矩阵或完整局域支持检查失败；
  `not_verified` 表示现有充分条件不足，不能当成已证明不守恒。
- 只有守恒、取值确定且状态残差/正交性合格时，`good_quantum_number` 才为 true，
  `value` 才会给出标签。否则保留期望和涨落，标签为 null。
- 平移采用主动正向原胞平移，本征值为 `exp(+2*pi*i*n/L)`；`momentum_index=n`，
  `momentum_rlu=n/L`。这是周期原胞动量，不是多原子基底中的原子间距动量。

默认在能量简并空间内依次尝试对角化所选守恒算符。每次旋转先检查子空间是否封闭，
保留已经分辨的标签，再检查能量残差。普通自旋优先总自旋平方、总 Sz、平移；
retained-local 优先按输入顺序的 charges，再平移和用户置换。非对易算符不一定能
同时赋确定标签。设 `resolve_degeneracies: false` 可直接测量求解器返回的态。

`degeneracy_tolerance` 是模型能量单位下的绝对容差，应小于研究中要分辨的真实劈裂；
`tolerance` 用于归一化的算符检查，两者都必须大于零且不超过 1e-4。
每个简并组报告返回重数、是否位于谱截断边界以及完整性。只返回前 k 个态时，
最上面的简并组可能被截断；不能把返回的个数当成真实简并度。迭代求解未证明完整谱时
也不宣称所有简并伙伴已找到。纠缠和局域矩阵属于所选的纯态，简并空间内换基可能改变
它们，不等于简并态的等权热混合。

分析有额外内存预检。维数不超过 256 的待解空间可做完整矩阵对易检查。retained-local
模型还会把 pair 中隐藏的标量和单体项归并到相应支持，利用不同无迹支持的正交性
计算完整算符的 Hilbert–Schmidt 误差；onsite/pair 相消不能掩盖不守恒。
普通自旋的大空间也使用结构充分条件，未满足时可能保持 `not_verified`。
不使用随机向量探测冒充守恒证明。最多允许 32 个显式 charge/置换。未提供一般非阿贝尔表示
矩阵时不自动命名 irrep；未提供的物理算符也不猜测。
预检包括完整对易检查时的扇区展开列、稠密对角化、逐态物理张量、显式算符存储，
以及跨比较扇区累计保留的输出。它是保守工作区估计，不是操作系统的硬 RSS 限额。
守恒与涨落检查先分离 Hamiltonian/局域 charge 的标量常数，避免大常数掩盖不守恒；
报告的能量和物理期望值保留这些常数。

## 与求解方法限制的关系

- ED 的数值精确性只针对输入 Hamiltonian、有限簇和已返回的本征对，不证明输入
  有效模型与材料完全等价，也不自动给出热力学极限。
- DMRG 的 MPS 键维数决定可保留的纠缠；链和有限宽条带可逐步增加键维数检查收敛。
  当前条带接口不等于任意宽二维/三维系统的通用求解器。
- VMC 有试探波函数表达误差、优化误差和采样误差。增加样本只直接改善最后一种。
- 当前 SSE QMC 只连接通过完整矩阵和符号检查的二能级模型子集。高维局域空间也可能
  存在无符号问题 QMC 算法，但当前更新规则未实现这些一般矩阵模型。
- 有限簇/有限温/动力学的尺寸、采样、键维数、时间步和谱展宽误差应分别检查。
  临界标度拟合目前条件于用户选择的指数和修正形式，拟合良好不等于自动确定普适类。
- 一般 retained-local 模型的低能 ED/DMRG/VMC 与通用有限温求解是不同能力。
  当前通用多重态的全谱热迹、FTLM/TPQ 或有限温 MPS 没有统一连接；经典 CP 产品态
  热采样也不是完整的量子热系综。
