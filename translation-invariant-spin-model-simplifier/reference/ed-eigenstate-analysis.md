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
有限群 irrep 分块使用下面的 `symmetry_sector` 接口。反幺正时间反演标签不在
该接口内；时间反演不能简单当成 ±1 宇称。

## 固定守恒荷和有限群不可约表示

retained-local 模型可在基底枚举前固定一个或多个显式整数守恒荷。例如三个三能级
位点上，每个局域基矢携带粒子数 0、1、2：

```json
{
  "supercell_shape": [3, 1, 1],
  "charge_sectors": [{"name": "N", "local_values": [0, 1, 2], "total": 3}],
  "symmetry_sector": {
    "generators": [
      {"name": "T", "sites": [1, 2, 0]},
      {"name": "P", "sites": [0, 2, 1]}
    ]
  },
  "eigenvalues": "all",
  "eigenstate_analysis": true,
  "observables": ["gaps", "local_density_matrices"]
}
```

只在完整 Hamiltonian 确实守恒这些荷和生成元时运行。`values_by_basis` 可替代
`local_values`，为原胞内不同基底站点分别给出标签；分数荷应明确乘以公分母变成整数。
生成元可同时指定 `local_permutation` 和单位模 `local_phases`，表示同一局域幺正
单项矩阵作用于各站点。一般局域混合可改用 `local_unitary`（所有站点共同的 d x d
矩阵）或 `local_unitaries`（按有限簇原始站点顺序给出每站点的矩阵）。两者不能混用，
也不能与 permutation/phases 混用。复杂矩阵沿用 `kind: complex, re, im` 编码。
操作先在源站点 i 施加 U_i，再把该因子送到 `sites[i]`；省略 sites 表示不移动站点。

一般矩阵会检查幺正性、完整 Hamiltonian 的对称性和所选 charge 基底的封闭性，
然后构造有限群特征标及非阿贝尔行块。此路径显式存储所选 product 基底上的矩阵，
成本约为群阶乘基底维数平方，有独立内存预检；不把一般混合强行转换为稀疏置换。
仅支持有限群，不自动将连续 SU(2) 旋转闭包命名为有限群。

不选择 irrep 时返回全部不可约块，非阿贝尔 irrep 默认进一步分到各行。结果包含
群阶、共轭类、特征标表、生成元特征标、irrep 维数和行号。`irrep` 可选表中一个
索引；一维 irrep 更适合用 `characters: {"T": 1, "P": 1}` 指定所有生成元本征值。
表描述的是所选荷扇区上的群表示像；若某些群元素在该扇区作用相同，商掉表示核后
的群阶可能更小。必须同时阅读特征标和生成元名称，不能把数值索引当成材料点群名称。

`blocks` 保存每块的维数、能级、残差和完整性；顶层能级在所选块之间排序，整数
`eigenvalues` 截取其中最低若干级，`"all"` 保留全部。`max_dimension` 检查每个实际
求解块。计数、基底、群投影和对角化均受 `max_memory_mb` 预检约束。非阿贝尔行
分解当前有密集工作区，其成本也会报告并检查。

此分块路径支持已验证的 sector 荷/irrep、附加物理 charge、局域密度矩阵、物理
关联和纠缠。算符作用保留源 charge/irrep 外的振幅，因此零期望不等于零方差。
例如两自旋的磁化为零三重态，总 Sx 的期望为零而方差为 1。
只在同一个 irrep 行的能量简并空间内解析附加标签；不能为非对易算符强行指定
同时确定的量子数。普通自旋的通用分块路线也分析总自旋平方与总 Sz。

`eigenstate_transitions` 可以计算显式算符连接到其他 charge/irrep 的矩阵元：

```json
{
  "eigenstate_transitions": {
    "source_states": [0],
    "operators": [{"name": "raise_site_0", "terms": [
      {"sites": [0], "matrix": [[0, 0], [1, 0]]}
    ]}],
    "targets": [{"name": "Nplus1",
      "charge_sectors": [{"name": "N", "local_values": [0, 1], "total": 2}],
      "eigenvalues": "all"
    }]
  }
}
```

这里的两能级矩阵只是输入基中的一个例子，程序不会由维数推断它是物理自旋。
每个算符可包含多个任意有序局域矩阵项，允许非 Hermitian 和复数矩阵。目标项可
另含 `symmetry_sector`，不继承源 sector。输出矩阵的轴为“目标本征态、源本征态”，
包含复矩阵元、绝对平方、能量差、总强度、已解析强度和未解析强度。未解析强度
来自实际投影残差，包含其他 sector 与未求出的目标本征态，不会被默认置零。
`relative_unresolved_norm` 按完整算符作用范数归一化，完整性判断不依赖算符单位。
各目标单独报告；重叠目标不能直接相加强度。矩阵元依赖态的相位和简并空间换基，
完整简并能级内求和的强度才不依赖这类选择。

这个接口给出离散 Lehmann 跃迁，不自动对跨 sector 谱线作展宽或时间演化。
原有完整空间的 `dynamics` 接口仍保留。资源预检覆盖可达支持、目标本征向量和
输出大小；不会为了性质分析盲目展开整个 d**N 空间。

普通自旋模型可在 `sz_total`、`momentum` 之上继续指定一维生成元特征标，例如六位点链：

```json
{
  "spin": 0.5, "supercell_shape": [6, 1, 1], "sz_total": 0,
  "momentum": [0, 0, 0],
  "symmetry_sector": {
    "generators": [
      {"name": "reflection", "sites": [5, 4, 3, 2, 1, 0]},
      {"name": "spin_flip", "local_permutation": [1, 0]}
    ],
    "characters": {"reflection": 1, "spin_flip": 1}
  }
}
```

在一般动量处，反射把 k 映到 −k，单个动量扇区不能同时指定反射宇称；必须处理
整个动量星。普通路径会拒绝这种不相容的选择。额外分块后，原有总 Sz、总自旋
平方和平移算符分析还会计入离开所选 irrep 的分量，避免虚假的零方差。
若普通自旋请求省略 `characters`，则改走通用 product-sector ED，直接使用明确给定
spin 的完整局域自旋矩阵，并求所有非阿贝尔 irrep 行；可同时固定 `sz_total` 或
显式 `charge_sectors`。这条路径用生成元描述完整动量星，不能另加单个 `momentum`。
其性质输出范围与上面的通用 product-sector 路径一致。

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
- product-sector 路线的顶层 `operators` 保留完整簇证书；每个
  `blocks[i].operator_diagnostics` 另存该块检查，各态以 `block` 关联。
  某一块内守恒不等于完整空间守恒，不同块的结论不会相互覆盖。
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
- DMRG 已接受有限周期 1D/2D/3D 胞和自定义站点排序，没有链长或条带宽度硬上限。
  MPS 键维数决定可保留的纠缠；宽截面可能需要很大键维数，必须检查截断和优化收敛。
- VMC 有试探波函数表达误差、优化误差和采样误差。增加样本只直接改善最后一种。
- 当前 SSE QMC 包含通过完整矩阵检查的二能级 XXZ/横场 Ising，以及具有非简并
  可加整数荷、可实规范化为非负顶点的多能级模型。其它顶点类别仍需 TPQ/MPS，
  不能把顶点不支持等同于已证明的不可消除符号问题。
- 有限簇/有限温/动力学的尺寸、采样、键维数、时间步和谱展宽误差应分别检查。
  临界标度拟合目前条件于用户选择的指数和修正形式，拟合良好不等于自动确定普适类。
- 一般 retained-local 模型已接通全谱热迹和随机 TPQ，符合条件的二能级或多能级模型可自动
  使用 SSE，见 [通用有限温接口](quantum-thermal.md)。有限温 MPS 已连接完整局域矩阵及独立步长/键维数细化；经典 CP
  产品态热采样也不是完整的量子热系综。统计误差、Krylov/MPS 截断和有限尺寸需分别检查。
