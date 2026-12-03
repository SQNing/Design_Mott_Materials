# dft2model / spinforge：求解能力与验证结果

本轮先完成相互作用原子 Hamiltonian 的全谱和态分析，再完成晶格 ED 分块、
DMRG/VMC 几何与扇区修正、一般局域混合对称、跨 sector 态性质、通用有限温与
MPS 纯化及 GSWT 零模处理。后续补齐虚电荷物理算符、守恒荷 MPS 和多能级 SSE。
已完成的计算阶段均经过独立复核，并合并到各仓库的本地 `main`；数值验证全部
在 `studio2` 运行。本文列出实际功能与验证范围；各阶段提交及远端同步状态以Git记录为准。

## 原子 ED 与晶格 ED

`dft2model` 的 `analyze_atom` 求解包含局域单体项及相互作用的 `H_atom`。
`wannier90_hr.dat` 提供单粒子矩阵，仍需显式的轨道/站点映射及相互作用参数；
不是把 hopping 矩阵对角化后就当成原子多体谱。已有数据的读入不运行 Wannier 局域化。

| 需求 | 已实现的行为 | 需要明确的边界 |
| --- | --- | --- |
| 原子全谱 | 指定一个、多个或所有电子数 N；所有所选块和 irrep 行的能级 | 有效模型抽取原有的低能窗口与全谱分析是不同入口 |
| 原子分块 | N、已提供并验证的对称生成元、有限非阿贝尔群及行分解；包括一般轨道混合矩阵 | 一般混合矩阵的 dense 路径有更高工作区需求；不猜测 A1g 等材料标签 |
| 原子本征态性质 | 期望、方差、守恒性、好量子数、简并消解、占据数、一体密度矩阵、块/完整本征矢及 Kramers 检查 | S/L/J 需实际基底中的物理矩阵；SOC/晶场破坏的量不能强行贴标签 |
| 晶格全谱 | `eigenvalues: "all"`；可用 `eigenvalues_only: true` 只保存能量 | “完整”针对所选空间；单个 sector 的全谱不是所有 sector 的全谱 |
| 晶格分块 | 显式整数守恒荷；站点置换及一般局域幺正矩阵生成的有限群；非阿贝尔 irrep 行 | 一般混合使用有资源预检的密集表示；不自动处理连续群 |
| 晶格态分析 | 总自旋/磁化、显式物理算符的完整作用、方差、关联、密度矩阵、纠缠及指定 sector 之间的跃迁矩阵 | 量子数需守恒证书；跨 sector 输出离散 Lehmann 能量和权重，尚非通用跨 sector 时间演化/谱展宽 |

没有固定 N 或 Hilbert 维数硬上限。内存预检在枚举、群投影、对角化及输出前执行；
显式 `max_dimension` 是用户选择的限制。全谱的 dense 存储随块维数平方增长，
对角化成本随块维数立方增长。整数编码也不再人为限制为最多 62/63 个模式。

对称性缩减已实际验证，而不只是预留接口：24 个自旋的完整空间为 16,777,216 维，
固定 Sz=0 后为 2,704,156 维，再取 k=0 为 112,720 维，加入反射偶和自旋翻转偶
特征标后为 28,968 维。该块的低能谱与 QuSpin 一致。缩减倍数由实际守恒量和
对称群决定；没有声称所有千万维模型都能化到千维，也没有声称已求这个大体系的全谱。

入口：[原子全谱示例](../../dft2model/examples/atomic_spectrum/README.md)、
[晶格 ED 和本征态分析](../translation-invariant-spin-model-simplifier/reference/ed-eigenstate-analysis.md)。
前者链接假设两个仓库按本地布局并列放置。

一般局域混合的后续验收使用复旋转 AKLT 链：4/6 站点全部能级与独立 QuSpin
组装最大误差为 1.07e-14 / 4.80e-14，且恢复精确零能基态。
见 [AKLT 混合对称 benchmark](superpowers/validation/2026-12-02-mixed-symmetry/README.md)。

## DMRG 与 VMC

虚电荷算符修正通过 `dft2model` 的 `observable_order: 2` 开启，默认 0 保留原来的
直接投影。修正使用与有效 Hamiltonian 相同的二阶变换，包含归一化及必要的中性
激发贡献，输出显式双站点算符。spinforge 的静态经典、ED、DMRG/VMC 和通用有限温
测量已消费这些修正；关联函数保留重叠项和四站点项。零温 ED/MPS 动力学现在使用
完整修正算符，GSWT 谱权重包含双站点修正在两个端点产生的线性单玻色子顶角。
GSWT 的求和规则只覆盖这个线性通道，不包含双激发及更高连续谱。现有 SSE 响应
估计器仍明确拒绝修正算符；charge/irrep 分块动力学尚需显式源、目标通道。
大空间中修正后总荷的守恒性若未完成认证，不会标成好量子数。
接口、Hubbard 二聚体精确对照及真实后端验收见
[F1 算符修正记录](superpowers/validation/2026-12-02-virtual-charge/README.md)。

DMRG 接通 ITensorMPS/ITensors，支持有限周期 1D、2D、3D 胞及自定义站点排序，
包括多基底站点。没有链长或条带宽度硬上限；两站点算法至少需要两个站点。
限制来自实际 MPO/MPS 工作区、键维数和纠缠。宽二维或三维截面可能需要很大的
键维数，能接受几何输入不保证它能经济地收敛。扫描收敛也不是全局基态证明。

普通自旋 DMRG/VMC 默认使用完整空间；只有用户明确指定 `sz_total`，并通过守恒
检查后，才约束磁化。不能预设零磁化就是基态。retained-local DMRG 现可通过显式
`charge_sectors` 使用一般整数守恒荷的 ITensor 块稀疏张量；每个局域能级的荷必须
明确给出，完整 Hamiltonian 必须通过守恒检查。VMC 的一般 charge/irrep 及这些规范
模型入口的开边界尚未接通。默认无执行时间截止；用户自己设置的预算仍生效。
设置、测量规则和后端限制见[守恒荷 MPS](../translation-invariant-spin-model-simplifier/reference/charge-conserving-mps.md)。

VMC 接通 NetKet，当前试探态是复多值 RBM。它有三个独立的误差来源：

1. 表达误差：选定 RBM 可能表达不了真实基态；增大模型容量会改变这个误差。
2. 优化误差：有限迭代可能停在局部极小值；需要不同初态及优化参数对照。
3. 采样误差：有限样本和自相关影响期望值估计；报告误差条、链间一致性和有效样本。

增加样本主要改善第三项。`full_sum` 精确求的是当前试探态的期望，不会把 VMC
变成精确基态求解器。小体系可做 ED 交叉检查。高自旋固定磁化的采样更新允许局域
能级占据改变，避免单纯交换构型造成的不可遍历子空间。未证明所有复杂模型都已平衡。

使用设置与后端环境见
[研究流程](../translation-invariant-spin-model-simplifier/reference/research-workflow.md)和
[环境说明](../translation-invariant-spin-model-simplifier/reference/environment.md)。

## 任意有限 Hamiltonian 的热迹与抽样

统一接口接收实/复 Hermitian dense、sparse 或 matrix-free 算符；局域矩阵入口还
接受各站点不同维数和任意体数，保留张量因子顺序。有限温规范模型入口接收同一局域
维数的完整 onsite/pair 矩阵，不从局域维数猜测自旋。

`quantum_thermodynamics` 的 `quantum_method: "auto"` 在小空间用全谱热迹，
符合完整矩阵、顶点和符号检查的较大模型可用 SSE：原有二能级 XXZ/横场 Ising，
以及具有已验证非简并可加整数荷、可实规范化为非负顶点的多能级模型。后者包括
适用的自旋1、自旋3/2交换与三色置换模型；荷标签不会自动当成物理自旋。
其它模型使用复振幅随机热态
TPQ；若完整向量预算不足，则可转到 ITensorMPS 纯化。后端包括仓库内 SSE、
NumPy/SciPy 热迹和 ITensorMPS/ITensors；TeNPy、QuSpin 不是产品求解依赖，
QuSpin 在本轮用作独立 benchmark。

一般多重态已可计算能量、热容、熵、自由能、对数配分函数及显式物理算符。
`basis_samples` 输出 Gibbs 密度矩阵在输入计算基中的构型抽样：exact 使用精确
分布；TPQ 使用明确标记的估计分布，样本共享该分布的估计误差。MPS 则从近似纯化态
测量物理基底，样本共享时间步和截断偏差。
SSE 当前不输出完整基底概率、熵或自由能；要求这些量应选择 exact/TPQ/MPS。

SSE 已支持独立链多进程和逐 sweep 检查点；恢复会验证源码、模型、采样设置、
内容摘要和完整世界线。改变 worker 数不改变随机流和科学结果；中断的多尺寸任务
可从已完成尺寸继续。实际工作区随并发副本增长，未增加站点数硬上限。

这实现了“完整有限 Hamiltonian 可以交给统一入口”，但不是普适高效地消除符号
问题：TPQ 不要求正 Monte Carlo 权重，却仍保存随 Hilbert 维数增长的向量/Krylov
基底。无限维局域空间需先作物理截断。矩阵接口的费米子符号必须已经包含在矩阵或
matvec 中；局域张量接口不自动补 Jordan–Wigner 串。显式选择不兼容的 SSE 会报错，
只有 `auto` 允许其他方法接手。

TPQ 分别报告随机向量统计误差、Krylov 收敛诊断和浮点精度限制。诊断未通过会返回
`inconclusive`，不会把结果标成精确。有限温 MPS 现区分两种守恒荷使用方式：
`conserved_charges` 保留全部物理总荷的 Gibbs 热迹；含显式 total 的 `charge_sectors`
求固定物理总荷的热迹，并从完整 canonical Bell 初态开始。初态与配分函数使用
目标 sector 的确切状态数。exact/TPQ 规范模型入口的 charge/irrep 路由仍未连接，
可将预先限制的矩阵交给低层 API。有限温 MPS 已连接完整 onsite/pair 矩阵、
虚时间/键维数分别细化，以及基底 Born 抽样。
它保留有限纠缠与时间步误差，检查未通过会标为 inconclusive。温度沿用模型能量单位，k_B=1，不会自动把 meV 当作 Kelvin。

有限温MPS支持独占检查点目录、按完整虚时间步保存和中断恢复，三个细化各自保存。
恢复绑定模型、设置、数值源码和环境，返回实际新算/已恢复步数。严格实数Hamiltonian
使用实数状态和门，复数观测量仍保留。实/复运算在近简并Schmidt截断边界可能选择不同
保留子空间；只有原有细化与截断诊断通过才称为可用结果，运行时间缩短本身不证明收敛。

自旋1周期链N64的三组独立精化已实际完成，T/J=2和1均通过原1e-4/site的经验精化
以及1e-8截断/范数判据。最高精化的低温E/N=-1.052863114、C/N=0.529110441；
四项E/C与独立SSE参考相差至多1.649个SSE标准误。原任务45046.660秒，最大Julia
子进程RSS约19.037GiB；完成态恢复72.745秒、零新增/200恢复步，完整grid完全一致。
这不是严格误差界、热力学极限证明或任意同尺寸模型的成本保证。数据与来源见
[N64最终验收](superpowers/validation/2026-12-02-mps-runtime/n64/README.md)。

完整的 Python/JSON 例子见
[通用有限温与 Hamiltonian 采样](../translation-invariant-spin-model-simplifier/reference/quantum-thermal.md)。

## 独立 benchmark

下表中的误差为实际计算结果；能量使用相应 benchmark 输入单位。QuSpin 使用独立
算符组装，三体例子另外用独立索引嵌入和 SciPy Padé 矩阵指数对照。参考答案只存在于
验证脚本，不进入产品方法选择。耗时不是受控性能测量，下面只报告精度。

| 实际案例 | 对照 | 结果 |
| --- | --- | --- |
| 三轨道 N=2 Kanamori 原子，15 个能级 | 解析谱和 QuSpin 全谱 | QuSpin 最大能量误差 6.67e-16 eV |
| 六站点 Hubbard，固定 N 的 924 个态 | QuSpin 全谱 | 42 个 Sz/irrep 行块，最大块 66；全谱最大误差 1.09e-13 eV |
| 24 自旋，Sz/k/反射/翻转块，维数 28,968 | QuSpin 同 sector 低能谱 | 最大能量误差 5.33e-15 |
| 六个三能级站点，荷 N=6，141 个态 | QuSpin 完整荷 sector 谱 | 全部非阿贝尔行块合并谱最大误差 3.74e-14 |
| Heisenberg / AKLT N=4/6，跨磁化 sector 跃迁 | QuSpin 全空间 Lehmann 权重 | 跃迁能量差最大误差 2.03e-14；简并能级求和强度误差 6.33e-15；纠缠熵误差 8.89e-16 bit |
| 周期 2x2x2 AF Heisenberg，DMRG | QuSpin ED | 总能量差 1.07e-14 |
| 四站点易轴铁磁，DMRG 完整空间 | QuSpin ED | 总能量差 1.11e-16 |
| 同一铁磁模型，NetKet RBM `full_sum` | QuSpin ED | 总能量残差 7.89e-5；保留变分误差，不称精确 |
| 四个复旋转三能级站点，exact 热迹 | QuSpin 全谱热迹 | 每站点 E/C/S 最大误差 5.94e-15 |
| 六个复旋转三能级站点，TPQ 热迹 | QuSpin 全谱热迹 | 4 个温度共 12 项 E/C/S 偏差均小于 1 个标准误差，最大 0.998 |
| MPS 纯化 TFIM4 / XX6 / AKLT4 | QuSpin 有限温全谱热迹 | E/C/S 每站点最大误差 5.62e-5 |
| MPS 纯化开链 XX，N=20/40，beta=0..4 | 有限自由费米子解析热迹 | N40 每站点 E/C/S 最大误差 1.06e-6 / 3.25e-6 / 7.12e-6 |
| 守恒荷 DMRG 周期 AKLT，N=128/256 | 精确零能基态 | 总能量处于约1e-14舍入误差内，最终bond4；显式noise后关闭，完整诊断通过 |
| 守恒荷全 Gibbs MPS，XX128，beta=0.5,1,2 | 有限自由费米子热迹 | 每站点 E/C/logZ 最大误差4.11e-7 / 3.53e-6 / 1.44e-6，细化通过 |
| 固定 Sz=0 三能级热迹，N=128 | 独立多项式计数 | 每站点热力学量误差≤1.27e-13；精确canonical初态bond129 |
| 局域维数 2x3x2，带有序三体矩阵 | SciPy `expm` | E/C/基底概率最大误差 6.67e-16 |
| 二能级四站点 SSE，两个温度 | QuSpin 全谱热迹 | E/C 最大偏差 1.52 个标准误差 |
| 多能级 SSE：S=1 N6、S=3/2 N4 | 独立 QuSpin 完整谱热迹 | 首轮最大3.16个标准误差；S=1独立种子加长最大1.12个标准误差，全部原始记录保留 |
| 自旋1周期链N64，首轮SSE与守恒荷MPS | MPS bond128/256、步长0.025/0.0125 | T=2的MPS通过精化检查，E/C差1.10/1.68个原SSE标准误差；T=1未收敛，整次MPS保持inconclusive |
| 同一N64周期链，独立种子加长SSE参考 | 原参考及独立链诊断 | T=2/1的E/N=-0.652707672±0.000431908 / -1.052604828±0.000316200；最大split-Rhat1.0000194；随后用于下行已完成的MPS对照 |
| 同一N64周期链，MPS bond512/1024，步长0.025/0.0125 | 原始三组row独立复算及预定SSE参考 | T=2/1均ok，最大每站点精化差5.75877e-5；四项E/C最大差1.649个SSE标准误；零新增步的完成态恢复grid完全一致 |
| 自旋1 SSE，16x16周期方格，T/J=2 | 完整顶点/trace、独立链分块诊断 | E/N=-1.397960±0.001445；最终补偿测量复跑约552秒、135MB RSS |
| 同一256站点 SSE，串行/4 worker/完成态恢复 | 完整 scientific grid 逐项比较 | 科学结果完全相同；545.479/134.873/0.854秒，单次并行加速4.044倍 |
| S=1 MPS N4，旧/新/检查点/恢复，允许完整Schmidt秩 | 独立81维完整谱Gibbs热迹，严格旧新对照 | 四轮均ok；E/C/S每站点误差≤8.60e-6/4.40e-6/5.38e-6；旧新差≤9.24e-14，恢复grid完全相同 |
| S=1 MPS N16，同参数运行开销 | 实/复路径及独立近简并截断对照 | 319.012→196.407秒，Julia峰值3.57→2.63GiB；两轮均inconclusive，C/N差3.42e-6；共享主机下的实测，不称受控加速 |
| 自旋1 SSE，32x32周期方格，T/J=2 | 完整顶点/trace、独立链分块诊断 | E/N=-1.398903±0.000762；4 worker 539.494秒，无完整谱参考 |
| 自旋1 SSE，64x64周期方格，4096站点，T/J=2 | 完整顶点/trace、独立链分块诊断及完成态恢复 | E/N=-1.398071388±0.000277721，C/N=0.644719229±0.018258232；8worker 2116.491秒；4worker恢复2.126秒，完整grid完全相同；无完整谱参考 |
| 自旋1 SSE，30x30方格，T/J=2，显式交错Sz | [Harada等，JPSJ67,1130(1998)，TableI](https://arxiv.org/abs/cond-mat/9712292) | 均匀磁化率0.104132±0.000221，结构因子4.73526±0.02461；与文献相差+0.60/-1.65个合并标准误，采样诊断通过；保留原文边界约定未明确的限制 |
| 三色置换 SSE，N256，T=1 | 多值世界线与独立链诊断 | E/N=-0.817832±0.000862；约291秒、137MB RSS |
| 方格 / 简单立方 S=1/2 AF Heisenberg，GSWT | 解析谐波色散、独立 BZ 积分及横向谱权重 | 色散最大误差 6.22e-15 / 1.03e-14；同网格零点能误差 ≤1.67e-16；谱权重误差 ≤3.89e-16 |
| 六站点 TFIM，完整双站点修正探针，ED/MPS | 独立全空间 Lehmann 谱及有限环自由费米子能量 | ED谱密度最大误差4.17e-14；MPS等时权重3.11e-15、时间关联最大相对误差2.16e-5 |
| 修正GSWT，三能级双子格、复基底、磁胞1/2/3及相位规则 | 72组独立有限单激发投影的0至3阶谱矩 | 最大差9.24e-14；只核验线性单玻色子通道 |

TPQ 案例使用 96 个随机相位向量、最多 100 个 Lanczos 向量；原二能级 SSE 每个温度使用
4 条链、2000 次预热及 12000 次生产扫描。这些误差条仅描述相应统计估计；单个种子
的对照不证明所有输入的误差覆盖率。有限尺寸结果也不是热力学极限或临界指数认证。
首轮多能级规模案例使用4条链、1000预热及8000生产扫描，独立加长为2000/32000。
后续N64参考预先固定8条链、4000预热及128000生产扫描；4096站点方格使用8条链、
1000预热及8000生产扫描。4096站点采样诊断均通过，最大split-Rhat1.0003314；
实际内存记录区分主进程与最大单个worker，不把单worker峰值冒称为同时总RSS。
各次原始运行均保留，没有按与参考的吻合程度选择seed，也没有放宽收敛判据。
256站点案例验证规模和统计诊断，没有对应全谱精确参考；不声称任意同规模模型
都同样容易。测量保留大项抵消下的小贡献，并检查同一世界线改变切口后结果不变。

实际的 `wannier90_hr.dat -> dft2model -> effective_model -> spinforge` 交接测试
覆盖 ED 与通用有限温，并检查磁矩单位和同站点 Casimir。原子 CLI 也使用仓库中的
SrMnO3 输入验证 N=2/3/4 的 45/120/210 个态。

证据和复现脚本：

| 阶段 / 数值源码提交 | 验收记录 | 独立比较脚本 |
| --- | --- | --- |
| 原子 / dft2model `18c8194` | [152 tests 与完整谱](../../dft2model/docs/superpowers/validation/2026-12-01-atomic-spectrum/README.md) | [atomic benchmark](../../dft2model/examples/atomic_spectrum/benchmark.py) |
| ED 全谱 / `0ca7dfe` | [153 + 1 live handoff](superpowers/validation/2026-12-01-lattice-full-spectrum/README.md) | [full spectrum](../translation-invariant-spin-model-simplifier/scripts/validation/ed_full_spectrum_benchmark.py) |
| ED irrep / `9fb2c35` | [177 affected tests](superpowers/validation/2026-12-01-lattice-irrep-sectors/README.md) | [irrep benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/ed_irrep_benchmark.py) |
| DMRG/VMC / `ec73b6c` | [45、58、25 项相关验收](superpowers/validation/2026-12-01-mps-vmc/README.md) | [geometry benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/mps_geometry_benchmark.py) |
| 通用有限温 / `53dae93` | [173 passed、2 skipped、1 deselected](superpowers/validation/2026-12-01-generic-thermal/README.md) | [thermal benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/thermal_benchmark.py) |
| 一般混合对称 / `37b3665` | [131 项相关验收](superpowers/validation/2026-12-02-mixed-symmetry/README.md) | [混合对称 benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/mixed_symmetry_benchmark.py) |
| 跨 sector 态性质 / `4b59139` | [130 项 + 3 live 验收](superpowers/validation/2026-12-02-cross-sector/README.md) | [跃迁 benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/cross_sector_benchmark.py) |
| 有限温 MPS / `4a16c81` | [48 项 + 4 live 控制](superpowers/validation/2026-12-02-thermal-mps/README.md) | [纯化 benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/thermal_mps_benchmark.py) |
| 守恒荷 MPS / F2 | [47 项冻结验收 + noise专项16项（有重叠）](superpowers/validation/2026-12-02-charge-mps/README.md) | [规模 benchmark](../translation-invariant-spin-model-simplifier/scripts/quantum/benchmarks/charge_mps_scaling.py) |
| 多能级 SSE / F3 | [最终24项多能级、38项入口及30项实际后端回归（有重叠）](superpowers/validation/2026-12-02-multilevel-sse/README.md) | [SSE/MPS/QuSpin benchmark](../translation-invariant-spin-model-simplifier/scripts/quantum/benchmarks/multilevel_sse_scaling.py) |
| SSE 运行能力 / F4a | [77项相关回归、最终24项专项及独立复审（有重叠）](superpowers/validation/2026-12-02-sse-runtime/README.md) | [串并行和续算 benchmark](../translation-invariant-spin-model-simplifier/scripts/quantum/benchmarks/sse_runtime_scaling.py) |
| SSE规模与参考精度 / F4c | [4096站点及恢复、N64加长参考、源码审计与独立复审](superpowers/validation/2026-12-03-sse-scale/README.md) | [实际计算命令](superpowers/validation/2026-12-03-sse-scale/commands.md) |
| SSE文献对照 / F4d | [900站点固定样本与论文表格对照](superpowers/validation/2026-12-03-sse-scale/harada30-comparison.json) | [归一化、误差及限制](superpowers/validation/2026-12-03-sse-scale/README.md#文献的同尺寸同温度对照) |
| MPS 运行能力 / F4b | [49项相关回归、重启专项、严格控制与独立复审](superpowers/validation/2026-12-02-mps-runtime/README.md) | [旧新、保存及恢复 benchmark](../translation-invariant-spin-model-simplifier/scripts/quantum/benchmarks/mps_runtime_scaling.py) |
| N64 MPS规模验收 / F4b后续 | [三组完成、两温度ok、独立复算及完成态恢复](superpowers/validation/2026-12-02-mps-runtime/n64/README.md) | [复现、恢复与独立SSE比较命令](superpowers/validation/2026-12-02-mps-runtime/n64/completion-commands.md) |
| 修正算符动力学 / F5 | [104项相关测试、最终相位专项及独立复审](superpowers/validation/2026-12-02-dressed-response/README.md) | [TFIM修正响应 benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/dressed_response_benchmark.py) |
| GSWT 零模 / 本次 phase | [回归、装配误差与文献模型](superpowers/validation/2026-12-02-gswt/README.md) | [GSWT benchmark](../translation-invariant-spin-model-simplifier/scripts/validation/gswt_goldstone_benchmark.py) |

这些测试集合有重叠，不能相加当成全仓库唯一测试数。DMRG 与 VMC 各跳过一个可选大
benchmark；有限温跳过两个可选大 FTLM benchmark。默认数值接口没有因此设置尺寸
上限。上表给出每阶段实际验证范围，不声明 spinforge 全仓库测试全部通过。

数值环境包括 QuSpin 1.0.1、NumPy 2.4.6、SciPy 1.17.1，NetKet 3.23.0 / JAX 0.10.2，
Julia 1.12.5 / ITensorMPS / ITensors。独立 benchmark 使用 Python 3.11.16，主要
pytest 验收使用 Python 3.14.6；NetKet 测试使用其独立 Python 3.11 环境。
源码哈希、输入、原始结果和日志保存在各证据目录；
[集成源码审计](superpowers/validation/2026-12-01-solver-integration/source-audit.json)
按提交核对这些记录。MPS benchmark 后的三个文件差异为已记录并另外测试的资源估算
及环境发现修正，其最终清单独立保留；没有把早期快照冒称为所有最终文件的同一次计算。

复现时在 `ssh studio2` 后，进入对应 checkout，按脚本参数运行：ED 两个比较脚本
接受 `--large --output ...`，MPS 接受 `--output ...`，热迹接受
`--with-sse --output ...`。令 `PYTHONPATH` 指向 skill 的 `scripts`，使用含 QuSpin
的 benchmark 环境；DMRG/NetKet 的独立解释器按环境文档设置。先前的远端源码和
环境绝对路径见各验收记录，不需要在本机执行数值计算。

跨 sector 性质接口与完整证据见
[本征态分析使用说明](../translation-invariant-spin-model-simplifier/reference/ed-eigenstate-analysis.md)及
[2026-12-02 验证记录](superpowers/validation/2026-12-02-cross-sector/README.md)。

有限温 MPS 的输入、原始三组细化结果及测试见
[纯化验收记录](superpowers/validation/2026-12-02-thermal-mps/README.md)。

## GSWT 修复与仍需控制的误差

原有 cubic-AF CLI 的伪虚频问题已修复，原测试已纳入本次验收并通过。对算术精度内
半正定的完整玻色 Hessian，使用等价的 Hermitian 问题求非零频率，避免直接对角化
Goldstone 点的非正规动力学矩阵。未增大物理稳定性容差，也未添加人为能隙。
局域标量能量原点在旋转前分离；装配误差保留各原始项的贡献，防止抵消后丢失精度
信息。真实负曲率、非驻定参考态及非有限数值计算仍不能返回成功。

方格/立方 AF 取 J=1、S=1/2，磁性 BZ 每方向 4/8/16 点的零点修正分别为
[-0.1567277445, -0.1578003369, -0.1579291944] 和
[-0.1455540621, -0.1457264098, -0.1457363555]。与独立同网格公式符合机器精度，
但末两网格的差仍约 1.29e-4 / 9.95e-6，不是热力学极限已收敛的证明。
精确配对 Goldstone 点的频率可返回零；若请求其有限范数谐波真空谱权重，仍明确
返回 unsupported，因为稳定零频本身不保证存在这个真空。完整证据见
[GSWT 验收记录](superpowers/validation/2026-12-02-gswt/README.md)。

动力学的有限簇、截断、时间步和谱展宽误差，以及临界标度的尺寸区间、指数和修正
形式仍需针对研究问题检查。此次接口和 benchmark 不等价于自动确认任意模型的
普适类、材料模型精度或热力学极限。

## 2026-12-04 后续四阶段增强（studio2 验证）

- **Phase 1（有限温 MPS 共享 Swap 层与 O(1) 正交中心范数优化）**：距离为 2 的次近邻门按奇偶分组共享单层相邻 swap 并合并中间互易层，N=16 自旋-1 折叠链总区域耗时提速 **1.72×**（`site_moves` 提速 **2.53×**），累计截断损失下降 21%–49%，41 项 MPS/检查点测试全部通过。见 [2026-12-04-mps-swap-opt](superpowers/validation/2026-12-04-mps-swap-opt/README.md)。
- **Phase 2（有限温 exact/TPQ 公开入口对称性分块）**：`thermal_driver` 接通 `charge_sectors`、`conserved_charges` 与 `symmetry_sector`（含非阿贝尔群行分解），N=6 自旋-1 链（729 维 → 84 块、最大块 24 维）对照未分块精确热迹最大误差 `6.217e-15`，56 项回归测试全部通过。见 [2026-12-04-thermal-sectors](superpowers/validation/2026-12-04-thermal-sectors/README.md)。
- **Phase 3（虚电荷修正算符 SSE 估计器与跨 sector 动力学）**：二能级与多能级 SSE 支持实对角 `bond_corrections` 增量测量（非对角仍明确拒绝）；`product_sectors` 接通跨 sector Lanczos 动力学（支持自动分桶与显式 `target_charge_sectors`），对照全空间 ED 谱密度误差 `<1e-11`，108 项专项与回归测试全部通过。见 [2026-12-04-dressed-sse-and-sector-dynamics](superpowers/validation/2026-12-04-dressed-sse-and-sector-dynamics/README.md)。
- **Phase 4（VMC 增强）**：接通 `boundary="open"`、一般整数 `charge_sectors`（`GeneralChargeConstraint` + `GeneralChargeExchangeRule`）、纯站点置换 `symmetry_sector` 1D 特征标投影、`mlp`/`rbm_modphase` 试探态及 `vmc_restarts` 多初态优化，20 项真实 NetKet 测试全部通过。见 [2026-12-04-vmc-enhancements](superpowers/validation/2026-12-04-vmc-enhancements/README.md)。
