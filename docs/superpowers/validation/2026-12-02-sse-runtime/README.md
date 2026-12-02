# SSE 并行、检查点和规模验收

F4a 基于 spinforge `9d46118`，本地分支 `codex/scalable-quantum-runtime`。
计算全部经 ssh studio2；没有运行时间截止。该阶段改动通用 SSE 执行路径，
不增加文献模型分派或新的采样近似。MPS 运行优化与修正算符动力学属于后续阶段。

## 行为

- `workers` 控制独立链的 spawn 进程数；随机种子由原来的温度/链序号决定，
  不依赖调度顺序，结果仍按固定链顺序组合。默认一个进程。
- 显式 `checkpoint_dir` 开启原子保存，`checkpoint_interval` 按完整 sweep 计。
  保存世界线、随机数状态、样本、计数和散射缓存键；`resume` 恢复已完成的工作。
  没有目录时不写检查点。目录和每条链分别加锁，保护父进程退出后仍存活的 worker。
- 恢复前校验源码/环境/完整编译计划身份、内容摘要、NPY 头与实际存储尺寸、
  合法 kernel/顶点和整个周期 trace，以及样本/计数/RNG/cache 元数据。
  已完成的链也必须通过验证，不能因不再进入采样循环而跳过检查。
- 多尺寸任务先绑定父任务身份和完整尺寸清单，再初始化各尺寸 manifest。
  已完成一个尺寸、下一尺寸未启动或初始化期间中断，都可恢复同一任务。
- 工作区预检包括并发副本和 IPC；它不是整个 Python 进程 RSS 的上界。
  不增设站点数、条带宽度或 Hilbert 维数上限。

公开接口见 [SSE reference](../../../../translation-invariant-spin-model-simplifier/reference/quantum-sse.md)。

## 测试与独立审查

初版 runtime 专项10项通过；随后在 studio2 执行 runtime、multilevel、binary SSE
和 generic thermal 相关文件，得到 **77 passed、1 skipped**。追加审查修复后，
完整 runtime 专项为 **24 passed**，覆盖三种采样器的逐项串并行一致、真实公开
research 执行、完整/中断恢复、损坏状态、预算、锁及多尺寸恢复。这些集合重叠。

保留先失败后通过的日志：新接口、路由/锁/尺寸隔离、NPY 头预算、完成态校验和
父尺寸任务/统计源码身份。最初一次测试使用了未复制完整的工作目录，缺少
research.contracts；这是环境准备失败，不计作有效的功能 red。之后使用仅包含
Git 源码的 `work-clean` 快照重跑，功能 red/green 均有独立记录。

独立审查在 `/Users/zhanghuanli/.codex-validation/review-sse-runtime-q73Cz7/`
复现两项 P1：损坏的完成态曾被接受、多尺寸部分完成不能恢复；另指出统计依赖
未纳入源码身份的 P2。三项已修复，窄复审结论为 **Ready**，且复审额外验证父
manifest 创建后、第二个子 manifest 创建前中断的恢复，以及数据摘要损坏拒绝。
关闭证据在其 `closed-bNUJeA` 子目录。

## 性能与规模 benchmark

冻结源码：
`/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs/candidate-sse`。
审计脚本 `scripts/quantum/benchmarks/sse_runtime_scaling.py` 顺序运行四个案例：
16x16 自旋1方格的串行、四 worker、改为两 worker 的完成态恢复，以及32x32
自旋1方格的四 worker 计算。所有原始请求、源码哈希、统计输出和计时都保留。

约定每键 J S_i·S_j，J=1，二维周期边界，T=2；4条链，每链1000预热与8000
生产扫描，seed=41031，检查点间隔100 sweep。只改变 worker 数与检查点目录。
结果比较要求整个 scientific grid 完全一致，而不只比较平均能量。
1024站点案例用于规模和统计诊断，不冒称有完整谱精确参考。

实际结果见 `runtime-comparison.json` 与四份完整案例 JSON：

| 案例 | 状态 | 墙钟秒数 | 父进程 / 最大单个子进程 RSS（MB） |
| --- | --- | --- | --- |
| 256站点，串行4链 | ok | 545.479 | 154.26 / 0 |
| 256站点，4 worker | ok | 134.873 | 134.81 / 92.50 |
| 同一完成任务，2 worker 恢复 | ok | 0.854 | 140.02 / 71.01 |
| 1024站点，4 worker | ok | 539.494 | 154.48 / 99.53 |

前三份结果的完整 scientific grid 逐项相同。同机本次串行/并行墙钟比为 **4.0444**。
1024站点每站点能量 **−1.3989028931 ± 0.0007620789**，热容
**0.6816037325 ± 0.0275404323**，独立链诊断通过；误差是分块 jackknife 标准误差。
该结果不代表已经排除有限尺寸误差，也没有将统计诊断当成严格平衡证明。

`ru_maxrss` 的子进程值是最大单个
子进程的高水位，不是四个 worker 同时占用内存之和；CPU秒数才是等待回收后的
父/子进程累计值。单次同机计时不证明所有模型或机器都具有相同加速比。
