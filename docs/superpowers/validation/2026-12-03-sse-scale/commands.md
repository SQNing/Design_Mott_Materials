# studio2 上的实际输入

以下记录本次已经提交的命令；活动目录已存在，不要重复启动同一任务。
重新独立计算须另选输出和检查点目录。原任务中断续算须保留冻结源码、模型、采样
设置和环境，增加 `--resume`，并使用新的输出文件及日志文件名，保留原始结果和日志；
不能把新的源码目录覆盖到旧检查点的身份上。

```bash
ssh studio2
audit_root=/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=scripts
```

N64 独立加长参考，两个温度：

```bash
cd "$audit_root/sse-reference-r1/translation-invariant-spin-model-simplifier"
/usr/bin/time -l /opt/homebrew/anaconda3/bin/python \
  scripts/quantum/benchmarks/multilevel_sse_scaling.py spin1 \
  --method sse --shape 64 1 1 --betas .5 1 \
  --chains 8 --workers 8 --burn-in 4000 --sweeps 128000 --seed 41033 \
  --sse-memory-mb 16384 \
  --checkpoint-dir "$audit_root/sse64-reference-r1-checkpoints" \
  --checkpoint-interval 1000 --output "$audit_root/sse64-reference-r1.json" \
  2>&1 | tee "$audit_root/sse64-reference-r1.log"
```

4096 站点规模，温度 2：

```bash
cd "$audit_root/sse-reference-r1/translation-invariant-spin-model-simplifier"
/usr/bin/time -l /opt/homebrew/anaconda3/bin/python \
  scripts/quantum/benchmarks/multilevel_sse_scaling.py spin1 \
  --method sse --shape 64 64 1 --betas .5 \
  --chains 8 --workers 8 --burn-in 1000 --sweeps 8000 --seed 41034 \
  --sse-memory-mb 32768 \
  --checkpoint-dir "$audit_root/sse4096-runtime-checkpoints" \
  --checkpoint-interval 500 --output "$audit_root/sse4096-runtime.json" \
  2>&1 | tee "$audit_root/sse4096-runtime.log"
```

该4096站点任务完成后的实际恢复检查使用4worker，保留原有检查点身份：

```bash
cd "$audit_root/sse-reference-r1/translation-invariant-spin-model-simplifier"
/usr/bin/time -l /opt/homebrew/anaconda3/bin/python \
  scripts/quantum/benchmarks/multilevel_sse_scaling.py spin1 \
  --method sse --shape 64 64 1 --betas .5 \
  --chains 8 --workers 4 --burn-in 1000 --sweeps 8000 --seed 41034 \
  --sse-memory-mb 32768 \
  --checkpoint-dir "$audit_root/sse4096-runtime-checkpoints" \
  --checkpoint-interval 500 --resume --output "$audit_root/sse4096-resumed.json" \
  2>&1 | tee "$audit_root/sse4096-resumed.log"
```

Harada 等 Table I 的 L30、温度 2 模型与显式交错 Sz 结构因子：

```bash
cd "$audit_root/sse-reference-r2/translation-invariant-spin-model-simplifier"
/usr/bin/time -l /opt/homebrew/anaconda3/bin/python \
  scripts/quantum/benchmarks/multilevel_sse_scaling.py spin1 \
  --method sse --shape 30 30 1 --betas .5 \
  --chains 8 --workers 8 --burn-in 10000 --sweeps 64000 --seed 41035 \
  --sse-memory-mb 16384 --order-momentum .5 .5 0 \
  --checkpoint-dir "$audit_root/harada30-checkpoints" \
  --checkpoint-interval 1000 --output "$audit_root/harada30.json" \
  2>&1 | tee "$audit_root/harada30.log"
```

只在原始结果文件完成后运行文献后处理：

```bash
/opt/homebrew/anaconda3/bin/python "$audit_root/compare_harada.py" \
  "$audit_root/harada30.json" --reference "$audit_root/harada-table-i.json" \
  --output "$audit_root/harada30-comparison.json"
```

数值源码与候选合并版本的 87 个 Python/Julia 文件哈希一致；r1/r2 的 benchmark
CLI 差异独立记录和审查。源码身份核查使用 `source_audit.py`，输入
`candidate-source-hashes.json` 和每个结果的 `source_hashes_at_start`。这不代替环境
版本记录，也不把未执行的新源码冒充为原计算源码。

三个任务与 N64 MPS 并发运行，因此墙钟及 RSS 是实际运行成本，不能由它们直接
推算受控串并行加速。最大单子进程 RSS 也不能当成同时总内存。
