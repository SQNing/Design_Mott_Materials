# mott-agent-kit：跨仓库 Agent 编排套件（AGENTS.md + doctor.py + 6 skills）

日期：2026-12-04  
位置：`spinforge/mott-agent-kit/`（dft2model 根新增 `AGENTS.md` 指针）

## 交付内容

```text
mott-agent-kit/
├── AGENTS.md                     # 物理铁律 + 五阶段 gate + 环境变量 + 常见陷阱
├── README.md                     # 索引与快速开始
├── scripts/doctor.py             # 一键环境探测（JSON，可 --strict/--deep）
└── skills/
    ├── 01-wannier-intake/SKILL.md           # hr.dat/win/wout → intake_spec.json
    ├── 02-dft2model-downfolding/SKILL.md    # 下折叠 + 强耦合诊断 gate
    ├── 03-solver-selection/SKILL.md         # ED/TPQ/SSE/MPS-DMRG/VMC/DSQSS 路由
    ├── 04-thermodynamics-tn/SKILL.md        # E(T)/Cv/χ + Lρ_s 判据 T_N
    ├── 05-spectroscopy-ins/SKILL.md         # T=0/有限温 INS + SAC + S^{ab}
    └── 06-crosscheck-report/SKILL.md        # ≤2σ 交叉核验报告模板与验收清单
```

技能内容与 Phase 1–14 的实测能力一致（DSQSS 真实晶格编码 + `D(Sz)²`/`hSz`、
`L·ρ_s` 交点 T_N、SAC 等温线+协方差+误差棒、`S^{ab}` 交叉项、产品化 solver
registry 等），并把已知约束写成 fail-closed 规则（不做 DMFT、DMI/阻挫不得进
QMC、χ 峰位不得用于 T_N、SAC 等温线纪律等）。

## doctor.py 独立实测

- 本机（macOS，anaconda python 3.11）：`--json` 输出
  `mott-agent-kit/doctor/v1`，python/spinforge/dft2model/julia/netket/mpi/dsqss
  各自 `status`，`required_missing=[]`；`--strict` 返回 0；
- studio2（Apple Silicon，32 核）实测（设置
  `SPINFORGE_SCRIPTS`/`DFT2MODEL_ROOT`/`SPINFORGE_DSQSS_ROOT`/
  `SPINFORGE_JULIA_CMD`/`SPINFORGE_NETKET_PYTHON`/`SPINFORGE_PYTHON`）：

| 组件 | 结果 |
| --- | --- |
| python | ok 3.14.6（numpy/scipy/toml） |
| spinforge | ok，6 个关键模块全部可导入 |
| dft2model | ok（examples 可见） |
| julia | ok：julia 1.12.5 |
| netket | ok：NetKet 3.23.0，JAX backend `cpu` |
| mpi | ok：Open MPI 5.0.10（`/opt/homebrew/bin/mpirun`） |
| dsqss | ok：`dla`/`dla_pre` 存在，`SPINFORGE_PYTHON` 依赖可用 |
| gpu | missing（该机无 NVIDIA GPU，符合预期） |

## 复现

```bash
python spinforge/mott-agent-kit/scripts/doctor.py --json
SPINFORGE_SCRIPTS=... DFT2MODEL_ROOT=... SPINFORGE_DSQSS_ROOT=... \
SPINFORGE_PYTHON=... SPINFORGE_NETKET_PYTHON=... \
python mott-agent-kit/scripts/doctor.py --json   # studio2 上
```

## 已知边界

- 套件只做路由/门禁/流程说明，不复制求解器代码；
- `intake_spec.json` schema 是 kit 自定（v1），dft2model 暂未强制消费该文件，
  skill 01 用示例仓库的读取器演示；
- 技能中的命令随仓库接口演进需同步维护。
