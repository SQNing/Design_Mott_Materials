# 守恒荷 MPS 扩容验收

F2 实现显式整数荷的 retained-local DMRG、全 Gibbs 与固定物理总荷的有限温纯化。
数值计算全部通过 `ssh studio2` 执行。没有加入站点数或条带宽度上限；资源仍由
用户内存预算、MPS 键维数及实际收敛控制。这是求解器规模与正确性验收，不扩展材料降阶 benchmark。

## 可复现设置与证据

- 起点为 spinforge `b1fdd30`，F2 本地分支为 `codex/conserved-charge-mps`。
- 远端记录根目录：`/Users/zhanghuanli/.codex-validation/charge-mps-eE4x0hBv`。
- `frozen-spinforge` 是第一份冻结验收源码；哈希见 `candidate-source-audit.json`。
- 该源码的 `test_charge_mps.py`、`test_retained_dmrg.py`、`test_thermal_mps.py`
  分别 **18、15、14 passed**，包含实际 ITensor 执行，不只是编译或模拟后端。
- 更早的入口/回归合集为 **57 passed、8 skipped、10 deselected**；它与上述集合有重叠。
- 独立审查复现了旧 FTLM 入口忽略新荷请求、普通自旋变分入口忽略 thermal-only
  `conserved_charges` 两个问题。新增 6 项回归先失败、修复后通过，两个入口均明确拒绝不兼容设置。
- 最后补充允许显式 `dmrg_noise` 的完整矩阵 QN 路径。第二份冻结源码为
  `frozen-noise-spinforge`；与前一份的数值差异是移除错误的前端 noise 拒绝，
  Julia 运算路径不变。专项验收为 **16 passed、2 deselected**，包括实际 noisy QN
  DMRG。最终源码哈希见 `source-audit.json`，大规模 AKLT 记录自带启动时源码哈希。

测试涵盖固定荷计数、精确 canonical Bell 初态、空 sector、预算拒绝、微弱破缺项、
跨项抵消、站点重排、复数矩阵、混合局域维数、多个荷、重复且非连续的荷标签，
以及完整关联查询乘积之后才作中性投影。固定荷样本逐个检查总荷。

## 文献模型与独立参考

使用 [Lieb–Schultz–Mattis 的 XY 链](https://doi.org/10.1016/0003-4916(61)90115-4)
的 XX 极限，约定 H=sum(Sx_i Sx_j+Sy_i Sy_j)，J=1，局域 Sz=±1/2。
周期链 DMRG 的参考为含正确 Jordan–Wigner 粒子数边界奇偶条件的有限自由费米子基态。
开链热迹的单粒子能量为 cos(pi*m/(N+1))；直接费米占据乘积计算 E、C 和 log Z。
参考值只在 benchmark 层比较，不输入产品求解器或收敛决策。

另用 [AKLT 链](https://doi.org/10.1103/PhysRevLett.59.799)，约定每键为
S_i·S_j+(S_i·S_j)^2/3+2/3，即两倍总自旋 2 投影，周期基态 E=0。
该模型局域维数为 3，验证的不只是二能级自旋。

固定荷热迹控制为 N=128 三能级站点，Sz=-1,0,+1，H=0.7 sum(Sz_i^2)，总 Sz=0。
独立参考按 k 个 +1、k 个 −1、N−2k 个 0 的多项式系数作加权求和。
这检验 canonical ensemble 的计数与归一化，不用于宣称困难相互作用模型的性能。
纯化系综区别参照 [Barthel, PRB 94, 115157 (2016)](https://doi.org/10.1103/PhysRevB.94.115157)。

## 已观测的精度与资源

| 计算 | 设置 | 独立误差与结论 |
|---|---|---|
| 周期 XX64，dense 与 QN DMRG | 最大 bond 96，12 sweeps | 每站点能量误差分别 4.56e-6、4.54e-6；二者均未过严格方差/截断标准，保留 inconclusive |
| 周期 XX64，QN 精化 | 最大 bond 384，20 sweeps | 每站点能量误差 5.37e-9；方差/site=1.44e-8，但截断4.57e-9仍高于请求的1e-10，保留 inconclusive |
| 周期 AKLT128，固定 Sz=0 | bond48，24 sweeps，noise=1e-5，末3轮关闭 | 总能量−7.69e-15，处于精确零能的舍入误差内；最终bond4，通过 |
| 周期 AKLT256，固定 Sz=0 | 同上 | 每站点能量误差5.68e-17；局域维数3、Hilbert空间3^256，最终bond4，通过 |
| 开链 XX128，全 Gibbs QN MPS | beta=0.5,1,2，bond 32，细化 bond 64，步长0.1及0.05 | 每站点 E/C/logZ 最大误差 4.11e-7 / 3.53e-6 / 1.44e-6；全部通过数值细化检查 |
| 三能级 N128，固定 Sz=0 | beta=0,1，bond160，初态精确bond129 | 每站点 E/logZ/C 最大误差 5.67e-15 / 2.23e-16 / 1.27e-13；通过 |

同 bond96 的 XX64 对照中，QN 状态张量3.41MB，dense15.35MB，约减少78%；
独立进程计时分别118.82秒、144.61秒，峰值RSS分别2.19GB、3.20GB。
这里比较的是达到相近
有限 bond 精度的数值结果，不能称为严格收敛基态。计时包括独立 Julia 启动/JIT，
`max_child_rss_bytes_macos` 是单个计算进程及子进程的最大 RSS，不能拿 Python 自身
的 footprint 当作整个计算峰值。`tensor_storage` 包含张量和索引元数据，但排除
临时收缩、Julia 运行时及分配器；它与保守 preflight 估计是不同指标。

较低纠缠的 XX32 热态中，QN 的分块元数据与调度会增加开销：该次计时约98秒，
dense约74秒，峰值 RSS 约1.47GB与1.39GB。不能据此承诺所有规模都提速或省总内存。
XX128 的末温度状态张量约1.43MB、峰值RSS约1.81GB；固定荷三能级 N128 的状态
张量约12.78MB、峰值RSS约1.85GB。实际有用规模由模型和所需误差决定。

## AKLT 的优化停滞控制

无 noise 的 AKLT32 dense 与 QN 都停在总 E≈0.649232768、方差≈0.702866 的状态。
AKLT128 也出现相同局域缺陷。能量随 sweep 几乎不再变化，但结果被正确标为
inconclusive；不能把它解释成真实基态或只靠能量稳定宣布收敛。

同一 QN Hamiltonian 加入显式 `dmrg_noise=1e-5` 后，AKLT32 探针恢复 E≈0，
最后三轮 noise 关闭，最终 bond4。旧前端对 QN noise 的全面拒绝不适用于这里的
完整矩阵、确定荷差的算符分解，已移除该拒绝。默认仍为0，用户可显式控制。
无 noise 的失败记录保留，用于说明初态与子空间扩充的影响，而非隐藏失败尝试。
独立审查又用 N4 周期 AKLT、站点重排[2,0,3,1]逐矩阵比较了实际 QN/dense MPO：
两者最大元素误差都是8.88e-16，Hermiticity误差0。见 `independent-review/`，
排除了该案例中 wrap 键或 QN MPO 改变 Hamiltonian 的解释。
正式 AKLT128 计算约177.30秒，峰值RSS2.18GB，最终状态张量0.446MB。
正式 AKLT256 计算约257.78秒、峰值RSS2.88GB。AKLT 有非常低的基态纠缠，
这个结果不代表任意256站点模型或任意长链都具有同样成本。

## 运行方式与边界

脚本是 `translation-invariant-spin-model-simplifier/scripts/quantum/benchmarks/charge_mps_scaling.py`。
可选 `xx-dmrg`、`aklt-dmrg`、`xx-thermal`、`canonical-spin1`，参数包含 `--sites`、
`--maxdim`、`--sweeps`、`--noise`、`--betas`、`--beta-step`、`--charge` 和 `--output`。
每个案例单独运行以隔离 RSS；输出包含全部求解器参数、诊断和后续版本的启动时源码哈希。

环境：studio2，256GiB物理内存；Julia1.12.5、ITensorMPS0.3.45、ITensors0.9.32；
NumPy/SciPy 用于独立小矩阵/自由费米子/组合参考。没有 Slurm 或子进程时间截止。
默认 512MB 的 preflight 预算不是物理机器限制；大 benchmark 显式申请65536MB。

当前 MPS 分块支持给定局域基中的对角可加整数荷，最多4个同时命名的荷来自
已安装 ITensor 的 QN 容量。它不等于非 Abelian 或空间群 irrep MPS。Cross-charge
动力学另需显式目标通道，当前拒绝；静态中性测量包含完整 bond-dressed 查询。
