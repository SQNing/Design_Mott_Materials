# mott-agent-kit

跨 `dft2model` + `spinforge` 的 Agent 编排套件：物理铁律、五阶段流程、
环境探测与 6 个技能文件。目标是把"Wannier90 数据 → 有效模型 → 热力学 / INS →
交叉核验报告"变成**可复现、fail-closed** 的流水线，而不是黑盒调用。

## 目录

```text
mott-agent-kit/
├── AGENTS.md                     # 全局铁律 + 五阶段 gate + 环境变量 + 陷阱（入口）
├── README.md                     # 本文件
├── scripts/
│   └── doctor.py                 # 一键环境探测（Python/Julia/NetKet/MPI/DSQSS/GPU → JSON）
└── skills/
    ├── 01-wannier-intake/SKILL.md          # hr.dat/win/wout → intake_spec.json
    ├── 02-dft2model-downfolding/SKILL.md   # 下折叠 + 强耦合诊断 → canonical model
    ├── 03-solver-selection/SKILL.md        # ED/TPQ/SSE/MPS/DMRG/VMC/DSQSS 路由
    ├── 04-thermodynamics-tn/SKILL.md       # E(T), Cv(T), χ(T), Lρ_s → T_N
    ├── 05-spectroscopy-ins/SKILL.md        # T=0/有限温 INS + SAC + S^{ab}
    └── 06-crosscheck-report/SKILL.md       # 交叉核验报告模板与验收清单
```

## 快速开始

```bash
# 1) 环境探测（JSON；缺后端会给出环境变量建议）
python mott-agent-kit/scripts/doctor.py --json
python mott-agent-kit/scripts/doctor.py --deep      # 追加 ITensor/NetKet 导入探测

# 2) dft2model 公开示例（SrMnO3：Wannier → ED → 下折叠 → 导出）
cd /Users/mengsu/soft/dft2model
python examples/srmno3_mott/run_e2e.py

# 3) spinforge 求解器验证套件
cd /Users/mengsu/soft/spinforge/translation-invariant-spin-model-simplifier/scripts
PYTHONPATH=. python -m pytest tests/ -q
```

## doctor.py 输出（`mott-agent-kit/doctor/v1`）

每个组件给出 `status ∈ {ok, degraded, missing, unknown}`：

- `python`：python/numpy/scipy/toml 版本；
- `spinforge`：scripts 路径 + 关键模块可导入性（`quantum.dsqss_driver`、
  `quantum.sac`、`research.adapters` 等）；
- `dft2model`：仓库路径、示例可用性；
- `julia`：`SPINFORGE_JULIA_CMD`/`julia` 版本，`--deep` 时导入 ITensor；
- `netket`：`SPINFORGE_NETKET_PYTHON` 的 NetKet 版本、JAX backend/devices；
- `mpi` / `dsqss`：`SPINFORGE_DSQSS_ROOT` 的 `dla`/`dla_pre`；
- `gpu`：`nvidia-smi` 设备；
- `required_missing` + `advice` 汇总。

`--strict` 在必需后端缺失时返回非零（用于 CI/agent gate）。

## 五阶段与 gate

| 阶段 | skill | gate（不满足则停） |
| --- | --- | --- |
| S0 环境 | `doctor.py` | 必需后端缺失 → 报告 blocker |
| S1 导入 | 01 | R=0 块/活性空间分离/物理量来源明确 |
| S2 下折叠 | 02 | 多重态孤立、Mott 隙>0、t/U 与 \|J_eff\|/gap 达标、order0/2 的 H 一致 |
| S3 路由 | 03 | `capability_for` 返回 supported；DMI/阻挫不得进 QMC |
| S4 计算 | 04 / 05 | 单位/常数项/尺寸/误差棒齐全；T_N 用 Lρ_s |
| S5 报告 | 06 | 至少一个独立对照 ≤2σ，否则 `inconclusive` |

## 与两个仓库的关系

- `dft2model`：负责 S1–S2（Wannier 解析、局域簇、Schrieffer–Wolff 下折叠、
  `canonical-hamiltonian/v1` + `local-observables/v1` 导出）；
- `spinforge/translation-invariant-spin-model-simplifier/scripts`：负责 S3–S4
  （`quantum/retained_ed.py`、`thermal_driver.py`、`sse_driver.py`、
  `dmrg_driver.py`、`vmc_driver.py`、`dsqss_driver.py`、`sac.py`、
  `scattering.py`、`e2e/*`）；
- `spinforge/docs/superpowers/validation/`：S5 报告存档与总索引。

## 维护约定

- 每个 skill 的"命令"必须对应仓库中真实存在的入口；改动接口时同步更新；
- 新增求解器/物理量时：先加单元测试与 e2e 验证，再更新 03/04/05 与 AGENTS.md；
- 本套件自身不复制代码，只做路由/门禁/流程说明，避免与仓库实现双维护；
- 版本记录随 spinforge 仓库提交（kit 与代码同仓）。
