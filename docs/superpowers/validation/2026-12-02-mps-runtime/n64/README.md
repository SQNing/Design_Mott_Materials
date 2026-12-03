# N64 精化计算与运行成本审计

2026-12-03 完成记录。N64 三组独立精化及完成态恢复均已结束，T/J=2和1均通过
原定判据，最终状态为 **ok**。与预先固定的独立SSE参考比较，四项E/C差异最大
1.649个SSE标准误。下文保留中间检查与性能探针历史；最终证据见`final/`。
所有数值执行、独立复算与探针均在studio2，未设置运行时间截止。

## 固定物理问题与精度要求

与[原多能级 benchmark](../../2026-12-02-multilevel-sse/README.md)相同：自旋1、
64站点周期反铁磁 Heisenberg 链，每个最近邻键一次，J=1，完整 Gibbs 系综，
温度2与1。采用折叠站点顺序和守恒荷QN纯化。三组独立计算为：

| 组 | maxdim | beta步长 | cutoff |
| --- | ---: | ---: | ---: |
| 1 | 512 | 0.025 | 1e-12 |
| 2 | 512 | 0.0125 | 1e-12 |
| 3 | 1024 | 0.0125 | 1e-13 |

保持每站点精化阈值1e-4、最大单次截断损失1e-8；BLAS4线程、Julia1线程，
显式内存预算224GiB。冻结源码为远端 `candidate-mps-r1`，检查点每5完整步保存。
运行目录：`/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs`。
没有运行时间截止。与原SSE结果比较的 `compare.py` 保留每温度的收敛状态、原始
诊断和标准误差；已用此前完整但未全面收敛的MPS记录验证，见
`mps64-prior-comparison.json`。SSE统计误差与MPS截断/时间步偏差分别报告。

## 中间检查点

`mps64-progress-audit-initial` 保存独立的常规文件副本；活跃目录为
`mps64-runtime-checkpoints`。`input.json` 保留原始编译输入，`rows.json` 是首次
读取，`rows-r2.json` 增加了强制来源校验。下面是第1组的中间审计结果，尚缺完整
第2/3组对照：

| 温度 | 每站点能量 | 每站点热容 |
| --- | ---: | ---: |
| 2 | -0.652182692535 | 0.276886117265 |
| 1 | -1.052846329733 | 0.529064185448 |

最大单次截断损失3.26237e-9，低于原阈值；这一个检查不足以确定整体收敛。
能量已加回输入的总scalar offset64。第1组记录的区域耗时中，站点移动约62.34%，
分解约30.18%，局域收缩约3.52%，测量约3.88%；完整原始统计见
`partial-summary.json`。这些区域计时不含Julia启动，且不穷尽进程墙钟时间。

## 相同状态上的线程探针

从已完成第1组的不可变副本出发，每轮深复制同一状态，施加同样四个非相邻局域门。
五种配置分别预热，再轮换顺序各测三次；门、状态、步长、maxdim和cutoff保持相同。
该探针排除Julia启动、读入、状态复制、预热和事后能量测量。32核studio2仍有
N64长计算运行，因此数据仅描述这次局部门操作成本。

| 配置 | 四门中位耗时（秒） |
| --- | ---: |
| BLAS1，块稀疏线程关闭 | 10.9047 |
| BLAS2，块稀疏线程关闭 | 8.3449 |
| BLAS4，块稀疏线程关闭 | 8.0769 |
| BLAS8，块稀疏线程关闭 | 7.6361 |
| Julia块稀疏8线程，BLAS1 | 10.6805 |

各轮每站点能量最大差3.10863e-15，完整overlap与截断诊断保存在
`thread-probe.json`；数值证据不依赖仅比较计时。BLAS8在此探针稍快，现有长计算
继续使用原BLAS4配置。后续整次任务的速度和收敛需另作实测。
线程API与配置依据为 [ITensors官方文档](https://docs.itensor.org/ITensors/dev/Multithreading.html)。

## 来源身份与独立审查

最初两个Julia审计入口只比较输入携带的identity与检查点头，没有重算当前源码和
物理输入的身份。独立审查指出该缺口后，加入stdlib实现的 `validate_sources.py`：
两个入口在include数值源码之前强制重算physics、87个数值源文件和Manifest的SHA256。
原输入通过；修改physics、源码、Manifest分别拒绝；两个实际Julia入口也提前拒绝
修改后的physics，最终reader对原副本成功。证据为 `source-identity-checks.json`、
`entrypoint-negative-checks.json`、`read-r2.log` 及独立 `review-identity.json`。
最终独立审查为Ready，范围仅为这些审计工具。

15组线程记录运行于前置校验加入前的脚本，原文保存在 `thread_probe.executed.jl`。
审查期间独立重算确认实际冻结源码身份正确；最终 `thread_probe.jl` 只增加前置校验
和对应元数据，计时操作未变。版本与来源区别保留在 `thread-summary.json`。
身份为 `a7537cb1ca72163f05c7e922427550ee3fc6c4e42b2a31e2024a9cb2bf01ff75`。
探针有意改变线程数，除此之外逐项核对原Julia/ITensor环境；产品续算的环境要求未改。

远端最终审计工具在 `mps64-audit-tools-r2`。可用下面命令重放只读检查点检查：

```sh
task_root=/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs
SPINFORGE_AUDIT_PYTHON=/opt/homebrew/anaconda3/bin/python \
OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 JULIA_NUM_THREADS=1 \
/Users/zhanghuanli/soft/julia-1.12.5/bin/julia \
--project=/Users/zhanghuanli/.julia-env-dmrg --startup-file=no --history-file=no \
--compiled-modules=no --pkgimages=no \
"$task_root/mps64-audit-tools-r2/inspect_checkpoint.jl" \
"$task_root/candidate-mps-r1/translation-invariant-spin-model-simplifier" \
"$task_root/mps64-progress-audit-initial/input.json" \
"$task_root/mps64-progress-audit-initial" \
"$task_root/mps64-progress-audit-initial/replayed-rows.json"
```

若长计算以后需要恢复，使用原 `candidate-mps-r1` 和原检查点目录；当前main包含
F5源码变化，身份不同。审计副本只用于检查，保持原运行独占检查点目录的约定。

## 前两轮完成后的时间步核对

第三轮已启动后，将已完成的run1/run2复制到独立的远端
`mps64-progress-audit-two-runs`；两份普通文件的摘要和复制时进度记录于
`two-runs/copy-manifest.json`。继续使用上面带有强制来源校验的reader，身份与
Manifest均匹配。没有读取或改写第三轮的活动状态。

`two-runs/time-refinement-summary.json`由 `summarize_time_refinement.py` 在studio2
生成，仍标记为partial。固定bond512，将beta步长从0.025减半到0.0125后：

| 温度 | E/N绝对变化 | C/N绝对变化 | S/N绝对变化 | logZ/N绝对变化 |
| --- | ---: | ---: | ---: | ---: |
| 2 | 1.65636e-5 | 1.16603e-5 | 4.08423e-6 | 4.19755e-6 |
| 1 | 3.41898e-5 | 1.13320e-5 | 1.37792e-5 | 2.04107e-5 |

上述时间步差异均低于原1e-4阈值；第二轮最大单次截断损失2.32176e-9，也低于
原1e-8阈值。它们不能替代bond1024第三轮的独立检查，不作为最终整体收敛结论。
使用此前实际未完成的第二轮记录运行同一摘要工具会拒绝，见
`two-runs/incomplete-guard.json`。数值状态的大文件保留在studio2，仅归档JSON与日志。
独立只读审查复算四项每站点差异、核对完成标记及源码/副本摘要后给出Ready；
范围仅为这份两轮中间证据，未对第三轮或整体收敛作结论。

第三轮后半段等待下一个检查点期间，2026-12-03 04:14（香港时间）在studio2
对原Julia进程做了一次1秒的只读 `sample 2059 1` 调用栈采样。原文保存在
`third-run-sample.txt`；该窗口主要落在LAPACK `dgesdd` 及BLAS数值内核。
这是一段短窗口，不能作为全程耗时占比或性能加速证据。采样没有改动求解参数、
线程设置、源码或检查点。

65/80步后的下一个保存间隔较长，因此2026-12-03 07:00（香港时间）再做一次相同
的1秒只读采样，原文为`third-run-sample-65.txt`。主线程623个样本中，614个归于
活动Julia调用栈，其中421个落在`gesdd`分支；其下是`dgebrd`、`dgemv`、`dgemm`
等BLAS/LAPACK运算。这个窗口支持进程仍在执行数值运算，不构成全程性能占比或
剩余时长预测。原参数、线程与检查点未变；采样的physical footprint也不与
benchmark进程的RSS高水位混用。

## 第三轮中途的高温点检查

在第三轮60/80步时，复制三个检查点到独立的远端
`mps64-progress-third-60`，用相同的受审reader验证来源、版本及检查点内容。
`third-60/copy-manifest.json`记录源文件inode、时间及副本摘要，后处理再次核对
副本SHA256。没有在活动状态上演化或改写检查点。

此时三轮都已完成beta=0.5，即T/J=2。该温度的bond512→1024精化差为
E/N1.83172e-5、C/N1.82225e-5、S/N6.27748e-6、logZ/N2.88111e-6，均低于
原1e-4阈值。该温度三轮的最大单次截断损失1.71243e-11、最大范数一致性误差
2.05767e-12，每站点二阶矩舍入界1.24526e-12，亦通过原判据。
最高精化结果E/N=-0.652184446152、C/N=0.276892679457、S/N=0.940640321457。

原始row、读取日志及此温度的逐项差异见`third-60/`。这些差异从同一beta的
run2-run1及run3-run2取绝对值再除64；截断/范数/舍入取三轮最大值。
第三轮beta=1尚未完成，摘要明确为partial。最终审计器对这份实际三轮未完成数据
在加载最终结果前拒绝，见`third-60/incomplete-guard.json`。该单温度检查不等于
整次验收，也未提前运行完成态恢复。

独立只读审查在studio2重新计算该温度的所有差异，核对四份普通文件的大小与
SHA256、源码/物理/Manifest身份，以及本地五份归档与远端的一致性，结论Ready。
范围仅为此高温部分证据；复算脚本与记录见`review/third60_check.py`和
`review/third60-independent.json`，不包含低温点或整体完成结论。

## 最终三组精化

完整结果为`final/mps64-runtime.json`，原日志为`final/mps64-runtime.log`。
三轮从各自的无穷温纯化初态独立演化，分别完成40、80、80步，共200个新增步。
状态、Hamiltonian张量均实际记录为Float64，使用QN张量及完整Gibbs系综；
纯化态的总后端荷为0不代表固定物理磁化。T/J=1的三轮最大键维数为512/512/1024。

以下为最高精化的每站点值，J=k_B=1，能量已加回总scalar offset64：

| T/J | E/N | C/N | S/N | F/N | logZ/N |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | -0.652184446152 | 0.276892679457 | 0.940640321457 | -2.533465089066 | 1.266732544533 |
| 1 | -1.052863114438 | 0.529110441186 | 0.652373765626 | -1.705236880065 | 1.705236880065 |

保持原来的每站点精化阈值1e-4、截断与范数阈值1e-8。分别固定bond控制减半时间步，
以及固定细时间步增加bond并收紧cutoff，得到以下绝对差异：

| T/J | 检查 | E/N | C/N | S/N | logZ/N |
| ---: | --- | ---: | ---: | ---: | ---: |
| 2 | 时间步 | 1.65636e-5 | 1.16603e-5 | 4.08423e-6 | 4.19755e-6 |
| 2 | bond/cutoff | 1.83172e-5 | 1.82225e-5 | 6.27748e-6 | 2.88111e-6 |
| 1 | 时间步 | 3.41898e-5 | 1.13320e-5 | 1.37792e-5 | 2.04107e-5 |
| 1 | bond/cutoff | 5.09745e-5 | 5.75877e-5 | 3.02749e-5 | 2.06996e-5 |

| T/J | 三轮最大单次相对截断损失 | 最大范数一致性误差 | 每站点二阶矩舍入界 |
| ---: | ---: | ---: | ---: |
| 2 | 1.71243e-11 | 2.05767e-12 | 1.24526e-12 |
| 1 | 3.26237e-9 | 2.21530e-11 | 7.67319e-12 |

这些原判据均通过。最大每站点精化差为5.75877e-5。三轮的累计截断损失仍逐项
保留在原始诊断中，没有用累计量替换原来的单次判据，也没有放宽阈值。
精化差异是经验检查，不是严格误差界或热力学极限认证；本次只覆盖这一个有限周期
自旋1链的两个温度。早先bond128/256的低温inconclusive结果仍保留。

## 独立复算、完成态恢复与来源

任务完全结束后，把三份检查点复制到远端独立目录`mps64-final-checkpoint-audit`。
`final/checkpoints/copy-manifest.json`保留每个源文件的inode、时间、大小及副本摘要。
大约1.01GB的输入/状态副本留在studio2，不进入Git。受审reader重新验证原物理输入、
87个数值源文件及Manifest身份，再检查每份状态；导出为`final/checkpoints/rows.json`。
reader仍带有通用的中间证据警示，最终是否完整由下面的独立审计明确判断。

`audit_completion.py`直接从三份完成的原始row重新计算以上全部判据、每站点结果及
状态，不调用产品summary；`final/mps64-completion-audit.json`记录
`convergence_passed=true`。其1e-12/site摘要算术检查用于核对序列化/归一化，
不改变物理收敛阈值。针对真实两轮数据和实际未完成的第三轮数据的拒绝记录、
以及9项格式/错误状态探针都保留，人工fixture不作为物理证据。

完成态恢复使用完全相同的冻结源码、环境、模型及精化控制，只增加`--mps-resume`，
输出到新的`mps64-resumed.json/.log`。它报告ok，耗时72.745秒，新增步数0、恢复步数200，
完整科学grid与原结果逐项相同。恢复后原输入、三份原检查点和各副本的SHA256仍一致，
亦与reader的摘要匹配，见`final/mps64-completed-checkpoints.json`。
恢复只读取完成的计算，不能把45046.660/72.745的比值当作演化加速比。

`final/mps64-completion-source-audit.json`核对原结果和恢复结果各自记录的88个源文件，
全部匹配原`candidate-mps-r1`。该冻结快照与集成main `e4645b7`有四个已审查的F5
源文件差异及一个SSE专属benchmark CLI差异，审计只允许这些精确hash对；热MPS文件
相同。原任务不冒称为新main的重新执行。父目录`source-audit.json`及
`combined-integration.log`保留合并后实际8项集成测试，覆盖实数full-Gibbs、复数
fixed-QN恢复与修正算符的MPS动力学。该阶段新增内容是审计工具与证据，未修改
产品数值内核；不重复累加已有重叠测试数。

## SSE独立对照

使用在新MPS结束前已固定并完成的seed41033参考：8条链，每链4000次预热和
128000次生产扫描，两个温度。参考和诊断见
[SSE规模与参考精度记录](../../2026-12-03-sse-scale/README.md)。
`final/mps64-final-comparison.json`同时保留旧MPS的inconclusive和本轮ok，
并验证case、几何、站点数、局域维数及温度匹配。以下差值除以SSE标准误，
未把MPS精化差异当作统计标准误：

| T/J | SSE E/N ± SE | (MPS-SSE)/SE，E/N | SSE C/N ± SE | (MPS-SSE)/SE，C/N |
| ---: | ---: | ---: | ---: | ---: |
| 2 | -0.652707672 ± 0.000431908 | +1.21143 | 0.280776739 ± 0.002355688 | -1.64880 |
| 1 | -1.052604828 ± 0.000316200 | -0.816845 | 0.534066087 ± 0.005060352 | -0.979309 |

四项偏差最大1.649个SSE标准误，SSE独立链/trace诊断均通过。这是跨方法的一致性
检查，不能给MPS偏差提供严格置信界；SSE采样误差也不含有限尺寸效应。
未根据吻合程度选择seed、追加样本或修改内部收敛判断。

## 实测运行成本与停止边界

原任务墙钟45046.660秒（约12小时31分），CPU累计179565.744秒。Python协调进程
峰值RSS67,141,632bytes，最大单个子进程峰值20,440,727,552bytes，约19.037GiB；
后者包含Julia、JIT及临时工作区，不能和主进程相加冒称同时总RSS。原预检
187.532GiB、显式预算224GiB是保守的工作区控制，不是实测内存需求。
最高精化在T/J=1的已存状态张量664,004,976bytes，Hamiltonian张量2,375,296bytes，
它们排除临时工作区和进程运行时，不能代替RSS高水位。

三轮测得区域耗时中，站点移动占62.89%、分解占32.54%、局域收缩占2.17%、
测量占2.36%，检查点占0.043%。这些比例的分母是记录区域之和，不含Julia启动且
不穷尽进程墙钟。原任务与其它验证共享主机，还受到上述短采样观察，不能称为
受控性能实验。`summarize_completion.py`从已审计数据产生
`final/mps64-completion-metrics.json`，保留全部原始秒数、单位转换及SSE比值。

完成后按用户要求提交、合并到本地main并推送，然后停止。本次没有启动下一轮
更大N、更低温或更宽条带。后续优先减少MPS站点移动与SVD开销，再在同样的收敛
检查下扩规模；另外仍需接通charge/irrep的exact/TPQ有限温入口、显式跨sector
动力学，以及SSE对虚电荷修正物理算符的估计器。

最终数值证据的独立只读审查结论为Ready，复算两温度的全部判据、E/C/S/F/logZ
归一化、完整恢复grid与步数、源码/副本/本地12份归档摘要，以及摘要中的单位、
计时和SSE比值。脚本与记录为`review/final_check.py`、`review/final-independent.json`，
审查范围和结论见`review/final-ready.md`。它不将原历史inconclusive或人工fixture
当作本轮成功证据，也不声称全部模型或温度已经收敛。
最终文档亦经独立复核为Ready，范围与收尾修正见`review/docs-ready.md`。
