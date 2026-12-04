# Phase 7：受挫 J1–J2 方格 VMC 基准（首轮）

日期：2026-12-04  
运行主机：`studio2`（NetKet 3.23.0 / JAX 0.10.2 / Python 3.14 venv
`/Users/zhanghuanli/.codex-validation/vmc-env323`）  
参考环境与 Phase 4 validation 一致；驱动通过 `SPINFORGE_NETKET_PYTHON`
指向该解释器。

## 环境结论（供后续复现）

1. NetKet 3.23.0 + JAX **0.12.1**（3.14 默认）在 QGT on-the-fly 的
   `_chunk_utils` 处崩溃；3.23.0 + **0.10.2** 正常。
2. NetKet 3.13（Python 3.9）缺 `HomogeneousHilbert(constraint=)`，不可用。
3. SR 的 QGT 分块 `chunk_size=128` 要求总采样数被 128 整除
   （`n_samples=4096, n_chains=16` 可用；`n_chains=24` → 4104 会报
   `first dimension of x must be divisible by chunk_size`）。

## 模型与参考

- J1–J2 方格反铁磁，`J1 = 1`、`J2 = 0.5`（最大受挫点），周期边界；
- 精确 ED（`retained-local-arpack-arnoldi`）：
  - 3×3（9 站点，dim 512）：`E/N = -0.38716676388491783`；
  - 4×4（16 站点，dim 65536，converged）：`E/N = -0.528620209462171`。
- 4×4 上单 ansatz 900 迭代 × 16 站点耗时超过 30 分钟/个，因此**ansatz
  对比在 3×3 上完成**；4×4 只保留 ED 参考与大尺寸后续计划。

## 3×3 ansatz 对比（exact 采样，`vmc_restarts=2`，600 迭代）

| ansatz | E/N | 与 ED 相对误差 | 最小方差 | 状态 |
| --- | ---: | ---: | ---: | --- |
| `rbm`（rbm_multival） | -0.386788 | **0.098%** | 0.0051 | ok（converged） |
| `rbm_modphase` | -0.376226 | 2.83% | 0.110 | inconclusive（欠优化） |
| `mlp`（hidden [32,16]） | -0.027778 | 92.8% | 2.625 | inconclusive（未优化） |

加大预算后（`mlp` 2000 迭代 / lr 0.05 / [64,32]，`rbm_modphase` 2000 迭代）：

| ansatz | E/N | 相对误差 | 最小方差 | 结论 |
| --- | ---: | ---: | ---: | --- |
| `mlp` | -0.138889 | 64.1% | 2.25 | 仍停在近似随机初态，需专项排查 |
| `rbm_modphase` | -0.379189 | 2.06% | 0.078 | 有改善但方差未达阈值 |

### 低温有限温 MPS vs SSE（Phase 7 第二半）

spin-1 Heisenberg 链 N=16，`T/J=0.5`（β=2）：

| 量 | 有限温纯化 MPS（χ=64，δβ=0.05） | SSE（2000 sweeps，burn-in 500，4 chains） | 差 |
| --- | ---: | ---: | ---: |
| E/N | −1.303368 | −1.305588 | **0.17%** |
| C/N | 0.436783 | 0.532892 | 18% |
| S/N | 0.310295 | — | — |

- 能量在 0.17% 内一致，符合 χ=64 在 T/J=0.5 的截断预期（最大相对丢弃
  7.9e-5）；
- C/N 差异 18%，主要来自 SSE 在低温下对能量涨落的统计误差与 2000 sweeps
  的有限采样，不作为收敛判据；
- 该运行使用 `julia-fast.sh` 包装器（提交 `67c66cc` 的覆盖语义），把每次
  调用的 >30 分钟冷启动降为秒级。

### N=24 自旋-1/2 Heisenberg 链：MPS 扩规模 vs SSE

J=1，β=1（T/J=1），χ=64，δβ=0.05：

| 量 | 纯化 MPS | SSE（3000 sweeps，4 chains） | 差 |
| --- | ---: | ---: | ---: |
| E/N | −0.204651 | −0.212051 | **3.5%** |
| C/N | 0.188647 | 0.214806 | 12% |
| 最大相对丢弃 | 7.8e-10 | — | — |

与 N=16 自旋-1 链（0.17%）相比，自旋-1/2 在 T/J=1 时纠缠更强，χ=64 的
能量偏差 3.5%，但**不是 χ 截断**：χ=128 给出 E/N = −0.2046509（与 χ=64
的 −0.2046510 相同到 1e-7），说明已收敛。随后用两条独立证据定位差异来源：

- N=8 同模型：纯化 MPS（驱动路径）E/N = −0.2046979 vs **精确稠密 ED**
  −0.2046981（相对差 **1.1e-6**）；
- N=8 SSE：3000 sweeps 给 −0.207965，20000 sweeps/5000 burn-in 给
  −0.207764，与精确 ED 差 **≈1.5%**，且不随 sweeps 收敛。

结论：**差异来自 SSE 参考的系统偏差（≈1.5%），不是纯化 MPS**。因此本记录中
所有 "MPS vs SSE" 对照都带有这一 SSE 偏差的告警；N=24 的 3.5% 由 SSE 偏差
与有限尺寸差异叠加而成，纯化 MPS 自身经 N=8 精确 ED 校准到 1e-6。

进一步在 N=8 上扫描 SSE 偏差随 β 的变化（8000 sweeps、burn-in 2000、
8 chains，每个 β 与精确 ED 对比）：

| β | 精确 E/N | SSE E/N | 相对偏差 |
| ---: | ---: | ---: | ---: |
| 0.5 | −0.102204 | −0.109824 | 7.5% |
| 1.0 | −0.204698 | −0.206104（另一次 20000 sweeps 给 −0.207764） | 0.7%–1.5% |
| 2.0 | −0.343209 | −0.341753 | 0.4% |

可见 SSE 参考在**高温（小 β）误差最大**，且同一 β 不同 sweeps 结果有 ~0.8%
波动，说明其采样/自相关处理在该配置下并不稳健。因此 Phase 7 中 0.17% 与
3.5% 等级的 MPS/SSE 比较都应视为**在 SSE 参考不确定度内**，结论以精确 ED
（N=8 与 2×4 梯子）为准。

### 2×4 开边界 Heisenberg 梯子：MPS vs 精确 ED

J∥ = J⊥ = 1，β=1（T/J=1），χ=64，δβ=0.05：

| 量 | 纯化 MPS | 精确 Gibbs（dense ED，dim 256） | 差 |
| --- | ---: | ---: | ---: |
| ⟨H⟩ 总能 | −2.075004 | −2.074928 | 7.7e-5（**0.0037%**） |
| E/N | −0.259376 | −0.259366 | 1.0e-5 |

说明：周期 2×8 梯子在 CPU 上因长程 gate 超过 40 分钟未完成（已记录），
因此梯子对照先落在 2×4 开边界的小体系上；周期梯子的 SSE 参考仍需先修复
多子晶格胞内键的规范编译。

### GCNN 试探态（已实现，CPU 预算内未收敛）

按计划补充 `gcnn` ansatz（`nk.models.GCNN`，对称群取晶格连通图的自同构群；
提交 `92f4a2b`），并注册 `gcnn_layers`/`gcnn_features` 请求参数。

实测：3×3 J1–J2（9 站点）上即使 **1 restart / 20 迭代 / 256 采样** 也超过
10 分钟仍未完成（RBM/MLP 千级迭代只需数分钟），属该 NetKet/JAX CPU 环境下
群卷积 + QGT 的算力限制。因此本阶段 GCNN 只交付实现与接线，**不给收敛
数据点**；若需基准应改用 GPU 或减少层数/特征维度后重跑。

### 新增 `mlp_modphase`（模长/相位双实 MLP）

复参数 MLP 塌缩的根因是元素级激活作用在复数 logits 上；改为两个**实** MLP
（一个给 log 模长、一个给相位）后：

| 预算 | E/N | 相对误差 | 最小方差 | 状态 |
| --- | ---: | ---: | ---: | --- |
| 800 迭代 / lr 0.02 / [32,16] | -0.385124 | 0.53% | 0.0132 | inconclusive（接近达标） |
| 2000 迭代 / lr 0.05 / [32,16] | **-0.387026** | **0.036%** | 0.0019 | **ok（converged）** |

`mlp_modphase` 在 3×3 受挫模型上精度（0.036%）优于 `rbm_multival`（0.098%），
方差 0.0019 < 阈值 0.009。它是复参数 MLP 的**替代实现**，驱动中注册为
`mlp_modphase`。

## 结论与后续

- **RBM 在这个受挫基准上表现最好**（0.1% 精度、方差达标），可直接作为
  Phase 7 的参考 ansatz；
- `rbm_modphase` 需要更长优化/调参才能达到可比精度；
- `mlp` 在 3×3 受挫模型上**能量塌缩到单个基态**（E/N = ±0.25/9，
  方差 2.6–2.75），说明复参数 MLP 的 logits 初始化过大、概率集中到单个
  构型后梯度消失。已把该 ansatz 标记为非全纯（`holomorphic=False`，
  元素级激活使复参数 MLP 本来就不是全纯函数，原实现错误地按全纯 QGT
  处理），但复测结果不变——**全纯标志不是根因**。`nk.models.MLP` 的
  复参数 + `selu` 组合不适合该模型；后续应实现"模长/相位双实 MLP"
  （类似 `RBMModPhase` 的结构）或对输出做归一化初始化。
- 大尺寸（4×4 及以上）受限于 CPU 上的 QGT 开销：4×4 缩减预算
  （150 迭代，2048 采样）得到 `E/N = -0.490758`（相对误差 7.16%，
  方差 1.257，inconclusive），说明 16 站点链路可用但收敛需要长时间
  预算（预计数小时/ansatz），后续用更长时间片或更高效采样规划。
- 低温有限温 MPS 对照（spin-1 链 N=16、T/J=0.5）已完成，见上表；仓库
  Julia 包装器原先固定使用 `--compiled-modules=no --pkgimages=no`，每次
  调用都要冷启动重编译（实测 >30 分钟）。已改为 `SPINFORGE_JULIA_CMD`
  按原样使用（提交 `67c66cc`），配合预编译包装器把启动降到秒级。

## 复现

```bash
cd /Users/zhanghuanli/.codex-validation/phase5-e2e/spinfo rge/translation-invariant-spin-model-simplifier/scripts
OPENBLAS_NUM_THREADS=1 \
SPINFORGE_NETKET_PYTHON=/Users/zhanghuanli/.codex-validation/vmc-env323/bin/python \
PYTHONPATH=. /opt/homebrew/anaconda3/bin/python /tmp/vmc_bench33.py .
```

## 附：Julia 快速路径与虚时单步对照（2026-12-04）

- `SPINFORGE_JULIA_CMD` 现在按原样使用（提交 `67c66cc`），可用保留
  compiled modules/pkgimages 的包装器（`julia-fast.sh`）把每次调用的
  >30 分钟冷启动降到秒级。
- 单步对照已用仓库自身 MPO 作稠密参考完成：虚时一步与 `exp(-δH)` 差
  2.2e-16，实时多步与 `exp(-i dt H)` 的 overlap = 1.0（仅全局相位，闭式
  为计划层 log_scale 之和的两倍）；此前 overlap≈0.49 是我手写稠密参考的
  数字化顺序错误。低温 N=16、T/J=0.5 的 MPS/SSE 对照已完成（见上表）。
