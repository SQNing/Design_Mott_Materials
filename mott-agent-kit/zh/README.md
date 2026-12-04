# mott-agent-kit（简体中文）

> 语言：[English](../README.md) | **简体中文**

跨 `dft2model` + `spinforge` 的 Agent 编排套件：包含物理铁律、五阶段门禁流程、一键环境体检脚本与 6 个模块化技能。目标是让 Agent 仅凭 Wannier90 文件（`wannier90_hr.dat`、`.win`、`.wout`）即可按可复现、fail-closed 的标准完成有效模型构建、有限温热力学、`T_N` 标度与 INS 光谱计算。

## 目录结构

```text
mott-agent-kit/
├── AGENTS.md                     # 英文总控入口（默认）
├── README.md                     # 英文总览
├── scripts/
│   └── doctor.py                 # 中英文共用的一键环境体检（JSON）
├── skills/                       # 英文技能集合（01–06）
└── zh/                           # 简体中文完整镜像（与英文版严格同步）
    ├── AGENTS.md                 # 中文总控入口
    ├── README.md                 # 本文件
    └── skills/
        ├── 01-wannier-intake/SKILL.md
        ├── 02-dft2model-downfolding/SKILL.md
        ├── 03-solver-selection/SKILL.md
        ├── 04-thermodynamics-tn/SKILL.md
        ├── 05-spectroscopy-ins/SKILL.md
        └── 06-crosscheck-report/SKILL.md
```

## 快速开始

```bash
# 1) 环境探测（快模式 < 1s；--deep 额外导入 ITensors 与 NetKet/JAX）
python mott-agent-kit/scripts/doctor.py --json
python mott-agent-kit/scripts/doctor.py --deep

# 2) dft2model 公开示例（SrMnO3：Wannier → ED → 下折叠 → 导出）
cd "${DFT2MODEL_ROOT:-../dft2model}"
PYTHONPATH=src python examples/srmno3_mott/run_e2e.py

# 3) spinforge 求解器验证套件
cd "${SPINFORGE_SCRIPTS:-translation-invariant-spin-model-simplifier/scripts}"
PYTHONPATH=. python -m pytest tests/ -q
```

## `doctor.py` 输出（`mott-agent-kit/doctor/v1`）

每个组件输出 `status ∈ {ok, degraded, missing, unknown}`：
- `python`：Python、`numpy`、`scipy`、`toml` 版本；
- `spinforge`：scripts 路径与 6 个核心模块导入检查；
- `dft2model`：仓库路径（优先 `DFT2MODEL_ROOT`，缺省自动探测同级 `../dft2model`）；
- `julia`：`SPINFORGE_JULIA_CMD` / `julia` 版本（`--deep` 导入 `ITensors`）；
- `netket`：`SPINFORGE_NETKET_PYTHON` 可执行文件检查（`--deep` 导入 `netket`/`jax` 并列出设备）；
- `mpi` / `dsqss`：MPI 启动器、`SPINFORGE_DSQSS_ROOT` 的 `dla`/`dla_pre` 与前处理 Python 依赖；
- `gpu`：`nvidia-smi` 设备检测；
- `required_missing` 与 `advice`（`--strict` 在缺失必需后端时返回退出码 1）。
