# N64 精化计算与运行成本审计

2026-12-03 补充记录。MPS 运行功能已在 `e29136b` 合并本地 main；本目录的
N64 三组精化计算仍在 studio2 运行，整体收敛结论待定。所有数值探针也在 studio2。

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
