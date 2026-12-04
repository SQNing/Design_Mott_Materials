# Phase 12：GPU 触发的 VMC 接口（验收记录）

日期：2026-12-04  
主机：`studio2` 与本地均为 **CPU-only**（NetKet 3.23.0 + JAX 0.10.2 专用 venv
 `/Users/zhanghuanli/.codex-validation/vmc-env323`）

## 交付接口

VMC 请求新增两个设置（`quantum/vmc_driver.py` 的 `_RETAINED_SETTINGS`）：

- `vmc_device`：`"auto"`（默认）/`"cpu"`/`"gpu"`；非法值返回 `invalid_request`；
- `require_gpu`：布尔；为真且 JAX 看不到 GPU 设备时，**不启动子进程**，直接返回
  `{"status": "gpu-unavailable", "blocker": "require_gpu requested but JAX reports no GPU device; ..."}`。

`quantum/run_vmc_netket.py`：

- 启动时解析设备：`jax.devices()` 平台集合；`device="gpu"` 且无 GPU → 输出
  `{"status":"gpu-unavailable","requested":"gpu","platforms":[...]}`；
  `device="cpu"` → `jax.config.update("jax_platform_name","cpu")`；
- 结果 JSON 增加 `device_report = {"requested","platforms"}`，驱动结果同时带
  `device` 与 `device_report`。

## 实测（studio2，3×3 J1–J2，ED −0.3871668 meV）

```
require_gpu=True, vmc_device="gpu"
  -> {"status": "gpu-unavailable",
      "blocker": "require_gpu requested but JAX reports no GPU device; ..."}
vmc_device="cpu"（mlp_modphase，60 迭代，512 采样）
  -> {"status": "inconclusive", "device": "cpu",
      "device_report": {"requested": "cpu", "platforms": ["cpu"]},
      "energy_per_site": -0.3571337638166332}
```

测试：`tests/test_vmc_device.py` 4 passed（`_vmc_device` 校验、
`_gpu_available` 平台解析、`require_gpu` 拒绝、`device` 透传到 worker payload）；
studio2 上 `scripts/tests` 全量 **18 passed**。

## GPU 触发条件（后续在有 GPU 的机器上执行）

| 工作负载 | 现有 CPU 基线（Phase 7） | GPU 触发理由 |
| --- | --- | --- |
| 3×3 J1–J2 `mlp_modphase` | 0.036% vs ED（✅ 已可用） | 不需要 |
| 3×3 J1–J2 RBM | 0.098% vs ED | 不需要 |
| 4×4 J1–J2 RBM（缩减预算） | 7.16%，inconclusive | QGT 成本随站点数增长，需 GPU 预算 |
| GCNN（3×3） | 1 restart/20 迭代 >10 分钟未完成 | 群卷积+QGT 在 CPU 上不可行 |
| 4×4/6×6 受挫相图、charge_sectors/symmetry_sector 组合 | 未开展 | 采样与 QGT 的 GPU 加速 |

开启命令（示例）：

```
PYTHONPATH=. SPINFORGE_NETKET_PYTHON=<gpu-env-python> python - <<'PY'
from quantum.vmc_driver import solve_quantum_vmc
result = solve_quantum_vmc(model, {
    "supercell_shape": [4, 4, 1], "ansatz": "mlp_modphase",
    "vmc_device": "gpu", "require_gpu": True,
    "vmc_n_iter": 800, "vmc_n_samples": 4096, "vmc_n_chains": 16,
    ...})
PY
```

## 结论

GPU 触发接口、设备上报与 CPU 上的明确拒绝路径均已交付并测试；本环境无 GPU，
未产生 GPU 数据点。GPU 大规模 VMC（GCNN、4×4/6×6 相图）按上表条件在 GPU 主机上
复用手工命令即可运行。
