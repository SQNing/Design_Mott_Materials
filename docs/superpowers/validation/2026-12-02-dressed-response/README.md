# 修正物理算符动力学（F5）

分支 `codex/dressed-physical-response`，起点 `d25ec14`；独立工作树
`/Users/mengsu/soft/spinforge-dressed-response`。全部数值执行在 studio2：
`/Users/zhanghuanli/.codex-validation/dressed-response-GKzNcf`。
独立审查目录为 `review-dressed-response-wEV23Z`。最终审查 Ready，相关回归已完成。
F5不依赖尚在核实的F4b实/复截断差异，先单独合并；F4b分支及计算保留。

## 产品范围

- 零温 ED/MPS 消费完整 onsite 加有序双站点修正，保留逻辑 anchor、分数位置、
  矩阵因子顺序和测量站点归一化。MPS 的任意站点顺序映射同样作用于全部端点。
- GSWT 收集实际 Fourier 支撑后收缩旁观端点的基态 ray，保留两个端点的线性
  creation/annihilation 顶角与磁胞平移相位。只返回单玻色子线性通道；多激发
  连续谱不在这个求和规则内。
- 预检包含成对矩阵副本、响应 MPO 的切割宽度、精确 connected seed、演化状态
  和输出。没有新增固定站点数限制。
- 源/目标 charge/irrep 通道的分块动力学仍不支持；现有 SSE 的修正算符估计器
  继续明确拒绝。有限温动态响应不是本 phase 的实现范围。

## 数值稳定性与审查

独立审查首先找到：不同 anchor 的大矩阵合并后才形成 scalar identity，在合并前
剥离各项不足以保护微弱响应。原反例真实 connected weight 为
6.623981422193881e-9，旧 ED 得到21.5400390625（inconclusive），旧 GSWT 得到
0.25（误报ok）。现在按真实 Fourier 支撑补偿求和，实部和虚部分别剥离合并后
的 identity，再进行态收缩、connected subtraction 和局域 frame 旋转。

互易格矢对照继续发现未约化的 exp 相位舍入：等价晶胞的微小差异被1e16的常数
放大。相位现在对输入浮点数所代表的精确数及整数晶胞分别处理，先模一周，再
使用靠近0的有符号余数与精确四分之一周值。不会把微小非零 q 近似成0；超过
2^53的整数平移也不先转浮点。测试覆盖 q=0/1、分数位置0/.25/.13、正负微小q、
大整数奇偶性、实际 MPS 和零响应 MPO。

审查另外构造72个 d=3、多子格、不同复数局域基底/分数位置、非互易 hopping、
仅测一个子格及测两个子格、磁胞1/2/3和显式 phase dressing 的独立单激发对照。
最终修复后0至3阶谱矩最大差9.24e-14；完整复验脚本、日志、重放命令和五个数值
源文件哈希在 `review-final/`，与最终工作树逐项匹配。审查未重复主侧 Julia 实算。
其中REPLAY.txt是远端原始记录；本地重放探针时，将PYTHONPATH指向该数值提交的
`translation-invariant-spin-model-simplifier/scripts`，或使用原远端冻结目录。

## Benchmark

验证脚本属于 audit infrastructure；文献名称和参考数值不进入产品求解器。

六站点周期 transverse-field Ising，Pauli 约定下 J=h=1，使用明确给定的
onsite X、source .07 YX 与 target -.09 XZ 修正探针。该 Hamiltonian 是
[Pfeuty 1970](https://doi.org/10.1016/0003-4916(70)90270-8) 的模型族；这里的探针
系数是验证输入，不声称来自该论文或新的电子降阶计算。三个动量的谱与独立
完整占据基嵌入的 Lehmann 结果比较，MPS 使用非几何顺序、dt=.01/.005、bond32。

| 量 | 实测最大绝对误差 |
| --- | --- |
| dense 基态能量对有限环自由费米子解析式 | 5.33e-15 |
| MPS 基态能量对 dense | 4.44e-15 |
| ED Lorentzian 谱密度 | 4.17e-14 |
| ED 等时 connected 权重 | 3.11e-15 |
| MPS 等时 connected 权重 | 3.11e-15 |
| MPS 时间关联 | 6.52e-5（按各动量权重归一后最大2.16e-5） |

原始记录 `tfim-response.json` 包含完整模型、设置、结果、环境、参考及源码哈希。
该次源码在最后的大整数奇偶性及 GSWT JSON 整数类型修复之前；其小整数计算不受
这两项修复影响。最终阶段另保留这些差异与针对性验证，不能冒称同一冻结快照。
原有方格/立方 AF Heisenberg 谐波 benchmark 首次输出暴露 workspace 的 NumPy
整数序列化错误；修复后完整重跑通过，结果见 `gswt-goldstone-final.json`。
方格/立方色散最大误差3.89e-15/1.02e-14，横向权重误差1.94e-16/8.33e-17，
同网格零点能误差均不超过1.12e-16。仍是谐波理论对照，不称为精确多体谱。

## 测试记录

- 首轮 ED 三项与 GSWT 三项都在旧的显式拒绝处分支失败。
- 最初17项相关测试通过；完整新测试17项通过，其中12组GSWT基底/磁胞/平移对照。
- 大常数反例 red 为2失败；稳定组装后的19项通过。
- 实际 MPS 大常数及零 MPO 的附加验证5项通过。
- 受影响套件65项通过后，在未配置 NetKet 环境的 VMC 测试停下：`unsupported`，
  未执行计算。指定原有可用环境后，后续套件55 passed, 2 skipped；重叠去重后
  共102项通过。两项skip均因缺少上游源码，随后指定dft2model91e296b完成
  observable_order0/2的实际HR导出交接，2 passed。以上共104项不同测试通过。
- 最终相位/GSWT JSON 的专项24 passed, 5 deselected，0.89秒；独立审查 Ready。

所有测试集合有重叠，计数不相加。没有放宽已有物理收敛容差。
