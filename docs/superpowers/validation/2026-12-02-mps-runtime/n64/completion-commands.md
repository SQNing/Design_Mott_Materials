# N64 完整精化与完成态恢复命令

数值命令只在studio2执行。本文件记录已完成实验的控制参数、恢复和后处理调用。
下面固定的结果、日志、reader的rows及比较/审计/摘要输出路径如今均已存在，
不能按原路径重复执行。重放任何一段都必须为这些输出选择新的路径，并相应调整
后续命令的读入参数，避免混用新旧结果。独立重复演化还必须使用新的检查点目录；
仅复核本任务的完成态恢复时，保持原冻结源码、输入与检查点目录，另选新结果及日志。
原输入和已归档证据均保留。原任务的默认seed41031在这里显式列出。

第一段以复现形式记录原运行控制，其中time包装可在重放时额外采集资源；原任务
日志只包含CLI摘要，原始耗时和资源以`final/mps64-runtime.json`为准。

```bash
ssh studio2
task_root=/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs
cd "$task_root/candidate-mps-r1/translation-invariant-spin-model-simplifier"
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 JULIA_NUM_THREADS=1
export SPINFORGE_JULIA_CMD=/Users/zhanghuanli/soft/julia-1.12.5/bin/julia
export SPINFORGE_DMRG_PROJECT=/Users/zhanghuanli/.julia-env-dmrg
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=scripts

/usr/bin/time -l /opt/homebrew/anaconda3/bin/python \
  scripts/quantum/benchmarks/multilevel_sse_scaling.py spin1 \
  --method mps --shape 64 1 1 --betas .5 1 --seed 41031 \
  --maxdim 512 --beta-step .025 --tolerance .0001 --folded-order \
  --mps-memory-mb 229376 \
  --mps-checkpoint-dir "$task_root/mps64-runtime-checkpoints" \
  --mps-checkpoint-interval 5 --output "$task_root/mps64-runtime.json" \
  2>&1 | tee "$task_root/mps64-runtime.log"
```

以下是原任务完成、释放检查点锁后执行的恢复验收记录。重放时保留全部物理设置
及冻结源码，并把下面已存在的结果/日志名换成新的名称；期望新增演化步数为0，
完整grid与原结果逐项相同。此步骤核验完成态恢复，不能替代三组精化的收敛检查。

```bash
/usr/bin/time -l /opt/homebrew/anaconda3/bin/python \
  scripts/quantum/benchmarks/multilevel_sse_scaling.py spin1 \
  --method mps --shape 64 1 1 --betas .5 1 --seed 41031 \
  --maxdim 512 --beta-step .025 --tolerance .0001 --folded-order \
  --mps-memory-mb 229376 \
  --mps-checkpoint-dir "$task_root/mps64-runtime-checkpoints" \
  --mps-checkpoint-interval 5 --mps-resume \
  --output "$task_root/mps64-resumed.json" \
  2>&1 | tee "$task_root/mps64-resumed.log"
```

下列对照使用独立seed41033、8链各128000生产扫描的已完成SSE参考，同时保留
此前bond128/256的inconclusive结果。误差比使用SSE标准误；MPS精化差异单独报告，
不作为统计标准误相加，也不由对照吻合程度覆盖MPS自身失败的收敛判据。

```bash
/opt/homebrew/anaconda3/bin/python "$task_root/compare_mps64.py" \
  --sse "$task_root/sse64-reference-r1.json" \
  --mps /Users/zhanghuanli/.codex-validation/multilevel-sse-yCW5QbsU/spin1-mps64-refined.json \
        "$task_root/mps64-runtime.json" \
  --output "$task_root/mps64-final-comparison.json"
```

当前main包含后来合并的F5响应功能，完整源码身份与原冻结任务不同。原任务的
恢复必须使用candidate-mps-r1。四个已审查的F5文件差异及原集成测试，见父目录
`source-audit.json`和`combined-integration.log`；数值热MPS文件本身相同。

原任务完成后，已把三个run的检查点复制到当时新建的
`mps64-final-checkpoint-audit`，同时保存原input及复制摘要。该目录中的大文件留在
studio2。以下为使用受审reader读取副本的调用记录；重放时rows输出也必须另选
新路径。reader先核对物理输入、源码、Manifest身份，再检查检查点内容，不会
演化状态或取得原任务的worker锁。比较与审计命令的输出也须遵守开头的新路径约定。

```bash
SPINFORGE_AUDIT_PYTHON=/opt/homebrew/anaconda3/bin/python \
/Users/zhanghuanli/soft/julia-1.12.5/bin/julia \
  --project=/Users/zhanghuanli/.julia-env-dmrg \
  --startup-file=no --history-file=no --compiled-modules=no --pkgimages=no \
  "$task_root/mps64-audit-tools-r2/inspect_checkpoint.jl" \
  "$task_root/candidate-mps-r1/translation-invariant-spin-model-simplifier" \
  "$task_root/mps64-final-checkpoint-audit/input.json" \
  "$task_root/mps64-final-checkpoint-audit" \
  "$task_root/mps64-final-checkpoint-audit/rows.json"

/opt/homebrew/anaconda3/bin/python "$task_root/mps64-final-audit-tools/audit_completion.py" \
  --rows "$task_root/mps64-final-checkpoint-audit/rows.json" \
  --result "$task_root/mps64-runtime.json" \
  --resumed "$task_root/mps64-resumed.json" \
  --output "$task_root/mps64-completion-audit.json"

/opt/homebrew/anaconda3/bin/python "$task_root/mps64-final-audit-tools/audit_sources.py" \
  --current-manifest "$task_root/mps64-final-audit-tools/completion-source-manifest.json" \
  --integration-audit "$task_root/mps64-final-audit-tools/source-audit.json" \
  --record-snapshot "$task_root/mps64-runtime.json" \
    "$task_root/candidate-mps-r1/translation-invariant-spin-model-simplifier/scripts" \
  --record-snapshot "$task_root/mps64-resumed.json" \
    "$task_root/candidate-mps-r1/translation-invariant-spin-model-simplifier/scripts" \
  --output "$task_root/mps64-completion-source-audit.json"

/opt/homebrew/anaconda3/bin/python "$task_root/mps64-final-audit-tools/summarize_completion.py" \
  --result "$task_root/mps64-runtime.json" \
  --audit "$task_root/mps64-completion-audit.json" \
  --comparison "$task_root/mps64-final-comparison.json" \
  --output "$task_root/mps64-completion-metrics.json"
```

后两个审计器拒绝覆盖已有输出。`audit_completion.py`独立复算每站点的时间步与
键维数差异，并核对截断、范数、舍入及完成态恢复。输出的`convergence_passed`
仍须为true，不能把脚本正常退出当作物理收敛。`audit_sources.py`核对全部88个记录
源文件，并把当前main与原冻结任务之间的5项已审查差异逐项列出。
`summarize_completion.py`只从已审计文件派生报告数据，不改变判据或运行求解器；
同样拒绝覆盖已有输出。完成记录见本目录README与`final/`。
