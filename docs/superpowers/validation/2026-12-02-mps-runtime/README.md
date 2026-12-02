# 有限温 MPS 运行能力与性能

F4b 从 spinforge `d25ec14` 开始，分支 `codex/thermal-mps-runtime`。
所有数值执行在 studio2；无助手施加的运行时间截止。

## 实现与验收范围

- `mps_checkpoint_dir`、`mps_resume`、`mps_checkpoint_interval` 通过通用有限温
  入口和低层 onsite/pair 入口传递；其它方法明确拒绝不适用的运行控制。
- 三个独立细化保存完整 MPS/指标、归一化、进度、完成的测量/样本与 RNG。
  同一目录绑定编译计划、数值源码和环境；协调进程与 Julia worker 各自持锁。
- Julia Serialization 仅作受信任本地重启：固定大小头、实际文件长度和预算、
  SHA256、源码/环境身份均在反序列化前检查，之后检查状态、系综和进度。
  不声称这是任意外部文件的安全反序列化器。临时文件与中断产物均保留。
- 严格实数 Hamiltonian 使用实数状态/门/H MPO，复数观测算符保持复数。
  任意非零虚部仍走复数路径。返回实际张量类型以审计存储，不能只凭标签宣称提速。
- 双站点门复用截断前的 evolved 张量，以 `replacebond!` 分解，避免第二次局域门
  作用。保留非相邻站点移动、范数损失与三个独立细化，不改变误差阈值。

## 已有证据与待完成工作

远端工作目录：
`/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs/work-mps`。
冻结旧实现位于同级 `mps-baseline`，基于 `9d46118`（F4a 没有更改 MPS 数值内核）。

新接口最初4项在旧实现均失败（未知续算设置/没有实数路径字段），
首轮实现后 **4 passed in 320.91s**，包括实数 full-Gibbs QN、复数 fixed-QN 的
完成态恢复及样本/观测量一致。该轮尚不含后来增加的实际张量类型记录与断言。
包含真实 Julia worker 中断的扩展测试8项通过；随后受影响套件在旧的 auto 路由
假设上停下（9 passed, 1 failed）。该失败在未改动的 `9d46118` 也复现：F3 已让
三能级对角模型走 SSE，旧测试却仍假定它必走 MPS。测试现在明确请求 SSE 不支持的
`basis_samples` 以验证 MPS fallback，产品算法选择未改变；受影响回归继续运行。

独立审查的12组门操作对照覆盖实/复、混合维数、dense/full-QN/fixed-QN、非相邻和
反向因子及 chi4/32，完整态及三类截断诊断差全部为0。实际张量类型分别为
Float64/ComplexF64。审查还复现并关闭两项检查点缺陷：错误总荷的缓存样本被接受，
以及缓存 row 诊断与累计状态矛盾可把真实 inconclusive 误报 ok。当前校验检查每个
固定荷、测量与诊断有限性/范围/单调性、最后完成 row 与 aggregate 的一致性、
logZ/归一化与熵恒等式，以及实际物理指标的 QN 标签和算术类型。

修复后的专项得到 **5 passed, 4 deselected**（其中含单进程 Julia 多状态断言）。
独立复验使用原来的两个反例，均明确拒绝；complex/fixed/第三组细化的真实进程
中断恢复 **1 passed in 293.88s**。最终独立审查结论为 **Ready**，不包含尚未完成的
规模性能结论。证据目录 `review-mps-runtime-A4qOyp` 及其 `closed-ub6T1m` 均在 studio2。

性能脚本 `scripts/quantum/benchmarks/mps_runtime_scaling.py` 将顺序比较冻结旧实现、
新实现、开启检查点和完成态恢复，物理模型与细化控制保持相同。实际数据完成后填入。
N64 自旋1、T/J=1 的原案例仍为 inconclusive；不得仅凭运行优化称其已收敛。
新规模计算从冻结的 `candidate-mps-r1` 运行，maxdim512/1024、步长0.025/0.0125，
仍要求 refinement1e-4、单步截断1e-8，BLAS4线程，显式内存预算224GiB，预检187.53GiB。
每5个完整步保存，目录 `mps64-runtime-checkpoints`。它与回归并行运行，墙钟时间
不能作为受控加速比；结束后报告实际收敛状态，性能比另用顺序对照。

最终受影响回归 `mps-affected-recheck.log`：48 passed, 1 skipped，651.92秒。
跳过的是远端未部署 dft2model 的上游集成；随后将 dft2model `91e296b` 的 git archive
送至独立 `upstream-dft2model`，同一测试单独补跑1 passed（`mps-upstream-integration.log`）。
该流程读取现成 HR 数据并检查热力学入口，没有执行 Wannier 局域化。
早先 `mps-runtime-affected-final.log` 只保留31个测试进度点，其 SSH 会话失去可确认的
远端完成状态；未据此声明通过，以上带完整日志及 JUnit XML 的复跑替代其验收。

N16 的旧/新/检查点/恢复顺序对照已在 `mps-runtime-sequential-load` 完成。
同一台主机仍有 N64 长计算及其它任务，故只报告这次实际时长和物理量一致性，
不把比值称为隔离负载下的受控加速比。四轮耗时319.012/196.407/200.246/62.820秒；
旧/新Julia峰值约3.57/2.63GiB。完成态恢复new_steps=0、resumed_steps=100，
checkpoint/resumed科学grid完全相同；无I/O与checkpoint的差约1e-14。

N16严格1e-8旧/新一致性审计**失败**，原日志和结果均保留。所有轮次物理状态都是
inconclusive；beta1的键维数细化差约E/N=.0029、C/N=.0020，单步截断约2e-5。
新旧E/N差3.33e-7、C/N差3.42e-6；不能把这次运行记作数值完全一致或已收敛。

随后隔离算术类型（`probe_arithmetic.py`）：同一N16模型、矩阵、温度、排序、键维数
及步长仅把candidate设为complex，E/N、S/N、logZ与baseline完全相同，C/N差≤1.42e-14。
独立审查进一步在N4、相同门系数下复现：chi64实/复完整态差2.24e-6，截断边界的
Schmidt值约2.804e-5且间隔约7.4e-13；chi128保留该边界后态差降到6.81e-15。
相同复数dtype下旧apply与新replacebond的完整态差始终为0。因此原因已隔离为近简并
截断对子空间选择的敏感性，不是门更新改错。独立复审再次Ready，范围不包含
尚未完成的N64物理收敛结论。

原失败阈值没有放宽。另以N4、允许完整Schmidt秩、步长.0125/.00625执行严格对照，
并与独立完整谱Gibbs热迹比较；结果完成后填入。benchmark脚本现在先保存comparison
再断言，默认采用这个控制案例。显式更大尺寸仍执行同一严格断言，失败不会消失。
