# 多能级 SSE 与计算规模验收

F3 从 spinforge `75df603` 开发，分支 `codex/multilevel-sse`。全部数值计算经
`ssh studio2`，没有 Slurm/子进程时间截止。这里验证求解器与规模，不扩展材料降阶
benchmark。产品接收通用 Hamiltonian 和显式物理算符，不按文献名称分派答案。

## 实现与边界

新增多值世界线和 directed worm。每个局域能级带一个非简并整数荷，完整有限
Hamiltonian 必须精确守恒这个荷。默认候选为基底序号，或通过 `sse_charges`
提供实际布局；不从维数猜物理自旋。局域实 ±1 基矢相位通过 GF(2) 方程求解，
每个非对角矩阵元随后复查。没有通过该规范搜索，不代表已证明所有变基都存在符号问题。

每个散射先形成带缺陷的中间顶点，再对全部单腿合法修复按权重作热浴选择。
正反更新共享分母；传播实际 digit，并逐次验证最终链接和周期 trace。缓存用尽
只停止记忆新散射表，不截断更新。无需生成全 Hilbert 向量，亦未增加 N/宽度上限。
普通自旋已支持适用的 spin=1、3/2 等；原有二能级 XXZ/横场 Ising 路径保留。
任意无荷多能级顶点、复数符号问题模型、非对角或 bond-dressed SSE 响应仍明确拒绝；
通用 auto 可另选 exact/TPQ/MPS。详见 [SSE 接口](../../../../translation-invariant-spin-model-simplifier/reference/quantum-sse.md)。

## 文献模型与参考计算

采用 [Xiang, PRB 58, 9142 (1998)](https://arxiv.org/abs/cond-mat/9808179)
研究的自旋1、自旋3/2反铁磁 Heisenberg 模型，约定每个最近邻键为
J(Sx_i Sx_j+Sy_i Sy_j+Sz_i Sz_j)，J=1，周期边界，beta=1/T。
小体系用独立 QuSpin 的 zz、+-、-+ 算符组装全矩阵、求完整谱并作热迹；
它不调用 spinforge 的顶点、荷认证或能量估计器。较长链另与 ITensorMPS 纯化交叉。
文献用于指定模型，未把无限链曲线或数字冒称为有限周期簇的精确参考。

另有三色置换控制 H=-sum(P_ij)，P 交换两个站点的三态；它验证跨不相邻 digit
的交换，局域维数3。磁响应字段在这个控制中指显式给定的 diag(-1,0,1) 颜色矩，
不称为材料磁矩。二维测试为16x16自旋1方格，周期 x/y 各一条正向键，J=1。
算法背景参考 [Syljuåsen–Sandvik, PRE 66, 046701 (2002)](https://arxiv.org/abs/cond-mat/0202316)；
这里使用保留 bounce 的热浴散射，不宣称实现该文全部优化算法或一般符号问题求解。

## 独立数值结果

除注明外，每温度4条独立链、1000次预热、8000次生产扫描，seed=41031。
能量、热容均按每站点归一化；括号内为 block-jackknife 标准误差。

| 案例 | 结果与对照 |
| --- | --- |
| 自旋1 N6，beta=0.5,1 | 首轮 E/C 与独立 QuSpin 的最大差为3.16个标准误差（beta=1能量）；完整保留首轮 |
| 自旋1 N6，独立加长 | seed=41032，4链各32000生产扫描、2000预热；两个温度 E/C 最大差1.12个标准误差，能量最大差0.39个标准误差 |
| 自旋3/2 N4，beta=0.5,1 | E/C 与独立 QuSpin 最大差0.95个标准误差 |
| 自旋1链 N64，T=2 | E/N=-0.654810(2378)，C/N=0.25643(1220)；采样诊断通过 |
| 自旋1链 N64，T=1 | E/N=-1.054524(1735)，C/N=0.52112(2839)；采样诊断通过 |
| 自旋1方格16x16，T=2 | E/N=-1.397960(1445)，C/N=0.62822(2569)，chi/N=0.103940(847)；采样诊断通过 |
| 三色置换链 N256，T=1 | E/N=-0.817832(862)，C/N=0.20342(2309)；采样诊断通过 |

独立加长是针对首轮统计偏差的复核，不覆盖或替换首轮。小体系 QuSpin 和测试中的
直接矩阵 Kubo 参考检验正确性；256站点案例检验可运行规模与统计诊断，没有对应
全谱参考，不能称为所有误差已认证。有限尺寸与有限温结果不推断临界指数或热力学极限。

N64链两温度耗时150.44秒、峰值RSS132.35MB。16x16方格耗时492.38秒、RSS139.71MB；
三色N256耗时290.66秒、RSS136.71MB。后三者最大 split-Rhat 分别为1.00042、
1.00027、1.00076；最小每链有效样本数分别1788、3498、1125。每个案例独立进程，
但不同案例可能并发，时间只说明该次运行成本，不能据此声称精确加速比。
RSS包括 Python/NumPy；编译工作区是保守预检量，不等于实际RSS。
这些运行显式设置 `OPENBLAS_NUM_THREADS=1`、`OMP_NUM_THREADS=1`，MPS 同时设置
`JULIA_NUM_THREADS=1`。时间记录包含后端启动/JIT，没有把单核结果当作整台 studio2
多核吞吐量；高精度纯化中复杂 SVD 的成本也不能直接与较宽统计误差的 SSE 相比。
最后补偿测量实现的16x16复跑耗时552.13秒、峰值RSS135.23MB，仍通过统计诊断；
能量和热容统计与首轮一致。这里额外约60秒是该次运行的实测差异，没有将数值稳定性
修复描述为性能优化。

首轮 N64 MPS 使用自然站点顺序、最大 bond48/精化96、步长0.1/0.05。
在1e-5每站点精化目标下为 **inconclusive**，beta=1的 bond 能量差约1.02e-2/site。
此轮结果仅作未收敛对照，不能充当准确参考。后续独立精化采用显式折叠站点顺序、
最大bond128/256、步长0.025/0.0125，目标1e-4/site（小于 QMC 统计误差）；
使用守恒荷 QN 的全 Gibbs 纯化。精化计算完成，耗时12407.81秒（3.45小时）、
Julia子进程峰值RSS8.50GB，所得结果如下。

| 精化 MPS 温度 | 每站点结果 | 精化检查 | 与 SSE 的差 |
| --- | --- | --- | --- |
| T=2 | E/N=-0.652183359，C/N=0.276888361 | 通过；E/C的bond精化差3.56e-5 / 6.71e-5，最大单次截断8.06e-9 | E/C相差1.10 / 1.68个SSE标准误差 |
| T=1 | E/N=-1.052675245，C/N=0.528266315 | 未通过；E/C的bond精化差1.04e-3 / 2.08e-3，最大单次截断1.48e-6 | E/C相差1.07 / 0.25个SSE标准误差，另有MPS系统误差 |

T=2的时间步、bond和截断检查均通过；T=1的能量时间步差1.69e-4/site也超过
1e-4目标，故整次运行保持 **inconclusive**。较小的跨方法差异不替代内部精化检查，
尤其不能把T=1当作已收敛参考。T=2也只通过指定的经验精化标准，非严格误差界。
最终bond256状态张量在两个温度约93.1/94.1MB，远小于包括JIT/SVD临时量的进程RSS。
两轮全部输入、逐温度收敛诊断及最终对照由 `comparison.json` 和原始 JSON 保留。
此次退出码2表示已完成但未全面通过收敛标准，不是计算被中止。

## 测试与审查

- 多能级局域细致平衡、完整符号规范、trace闭合、非相邻digit交换、d=4、真实物理
  Kubo/热容/关联对照、缓存开关一致、全 Gibbs 路由、预算及公开 research 入口均有回归。
- `final-reviewed-spinforge` 的多能级和通用热入口为 **38 passed、1 skipped**。
  自旋1和重排三能级两个 public research 入口实际执行了采样。
- 最后补偿及正值缩放更新的多能级全套为 **24 passed**；包括同一合法闭合世界线的三个
  循环切口，原实现给出1、4、4/3，修复后均为精确均值2。累加器从原始局域分量
  初始化，将 new 和 -old 分别加入，并把残差保留到虚时间积分；仅给最终平均值
  加 fsum 或只补偿 +=change 不足以修复这个反例。另验证4096个恒定弱矩顶点：
  四阶矩1e-320仍保留，Binder为2/3；先对每个幂矩除以顶点数会下溢，现改为
  最大值缩放后的正值累计，避免两端溢出。
- 共享展开器修复后的较大集合先得到125 passed、6 skipped、3 deselected，3个 VMC
  测试因未指定已有 NetKet 解释器失败。明确设置现有 Julia/NetKet 环境后，实际
  retained DMRG/VMC 文件合计 **30 passed**。这些集合重叠，不能相加作唯一测试总数。
- 早期70/71项冻结回归、各问题的 red/green 日志也保留。初始 SU3 二聚体单链固定
  绝对容差控制偏差0.0308，随后改为两条独立链并使用已有分块标准误差判据；未改
  求解器去拟合该数字。正式小体系参考均记录标准误差和完整采样参数。
- 独立审查枚举两顶点完整 worm 转移矩阵（19/15个闭合配置，含站点不同的非等距荷），
  最大细致平衡误差5.2e-18。审核并修复五项：默认标签分配前预算、物理块复制预算、
  大 scalar offset 抵消下的 order/Binder、强 Hamiltonian 项抵消时保留弱项，以及旧
  FTLM 入口忽略嵌套 SSE 控制。五项均有先失败后通过的证据。之后追加的第六项是
  上述增量/时间矩累计的切口依赖，第七项是单位尺度下溢，均单独保留独立反例
  和关闭证据。最终独立复审恢复 Ready，无剩余阻断项。

独立探针与关闭结果见 `independent-review/`。其中源码副本保存在远端审查目录；
本仓库归档探针、日志和哈希，不重复提交整个源目录。

## 源码与复现

远端根目录 `/Users/zhanghuanli/.codex-validation/multilevel-sse-yCW5QbsU`，包含
`final-spinforge`、`final-offset-spinforge`、`final-sum-spinforge` 和最终
`final-reviewed-spinforge`、`final-compensated-spinforge`、`final-scaled-spinforge` 冻结快照。
`source-audit.json` 给出各关键文件哈希。
主要 SSE benchmark 运行于 `final-offset-spinforge`；之后的源码差异是重复支持项的
稳定合并和旧入口路由。使用同一组探针参数重新编译五类 benchmark 模型，
两份源码的**完整编译计划哈希逐一相同**，见
`plan-before.json`、`plan-after.json` 与 `audit_snapshot_plans.py`。
最终回归与独立加长使用最终快照。MPS 直接调用 local purification，不经过这两处
修改；各原始结果记录启动时哈希，不把不同快照冒称为同一次计算。
补偿测量快照另复跑16x16方格；最后缩放修复仅改变正值幂矩累计的单位尺度处理。
针对自旋1、自旋3/2、三色置换各1000个
同种子样本，修复前后 expansion-order 两列和全部运行轨迹诊断逐个完全相同，
物理矩采样列最大缩放差1.98e-16，见 `sampler-comparison.json` 和最终
`sampler-scaled-comparison.json`；此前零偏移的
常规模型对照仍适用。该核对不替代大偏移反例的修复，也不将旧计时当作新实现计时。

脚本：`scripts/quantum/benchmarks/multilevel_sse_scaling.py`，参数支持 case
`spin1`/`spin3half`/`su3`、`--shape`、`--betas`、`--method sse/mps/quspin`。
大案例例如 `spin1 --shape 16 16 1 --betas 0.5 --output result.json`；
MPS 精化另加 `--method mps --shape 64 1 1 --maxdim 128 --beta-step 0.025
--tolerance 0.0001 --folded-order`。所有运行仍在 ssh studio2 后执行。
`compare_multilevel_sse.py` 只作结果后处理，不参与产品求解或误差估计。

环境：Python3.14.6、NumPy2.4.6/SciPy1.18.0；QuSpin1.0.1独立Python3.11环境；
Julia1.12.5、ITensors0.9.32、ITensorMPS0.3.45。没有模型注册名依赖或新增固定尺寸上限。
