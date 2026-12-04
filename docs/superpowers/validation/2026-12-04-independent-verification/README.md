# 独立核验记录（Antigravity task-419，studio2）

日期：2026-12-04  
核验方：独立 agent 在 `studio2:/Users/zhanghuanli/.codex-validation/verify-deepseek`
的全新 checkout 上分项复跑（不依赖本会话的工作副本）。

## 1. dft2model Phase 8 测试

```
tests/test_asymmetric_bonds.py::test_asymmetric_bonds_are_refused_by_default PASSED
tests/test_asymmetric_bonds.py::test_asymmetric_bonds_can_be_requested_and_are_reported PASSED
tests/test_perturbative_applicability.py::test_small_t_over_u_reports_ok_and_keeps_the_second_order_result PASSED
tests/test_perturbative_applicability.py::test_large_t_over_u_warns_and_reports_the_estimate PASSED
4 passed
```

## 2. spinforge Phase 5/6 新增测试

```
test_e2e_phase5_handoff.py: 4 passed
test_finite_temperature_response.py: 2 passed
6 passed
```

## 3. SSE N=8 精度（对照精确 ED）

| β | 精确 E/N | SSE E/N | 相对差 | z | diagnostics |
| ---: | ---: | ---: | ---: | ---: | --- |
| 0.5 | −0.102204 | −0.103375 ± 0.003079 | +1.15% | −0.38σ | passed |
| 1.0 | −0.204698 | −0.204672 ± 0.002858 | −0.01% | +0.01σ | passed |
| 2.0 | −0.343209 | −0.341600 ± 0.002377 | −0.47% | +0.68σ | passed |

结论：SSE 驱动与精确 ED 统计一致，无系统偏差。此前本会话记录的
"SSE 偏差 7.5%"来自采样不足的临时运行（`measurement_interval=5` + 短
burn-in），已更正。

## 4. 第二轮复核：两项硬伤修复（2026-12-04）

复核指出首次修复只覆盖了 SSE 误判一项，另两项未动，现已完成：

### 4.1 Phase 6 实时动力学（`run_thermal_mps_dynamics.jl`）

- **ancilla 反向演化**：改为双倍哈密顿量 `H_phys − H_anc`，每个门直接构造
  `exp(−i·coeff·(h_phys − h_anc))`（1 站点 4×4、2 站点 16×16）；
- **步长**：对称二阶积公式，正反两遍 `dt/2`，不再出现“只演 dt/2”；
- **相位**：门不再减本征值锚 ⇒ 不产生假相位，关联函数直接取
  `weight·⟨seed|state(t)⟩`；带有 `phase_steps` 的旧载荷仍由驱动去旋转。

对照精确有限温 Lehmann（4 站点环，β=1，dt=0.05）：
q=1/2 峰位 1.000（精确 1.000）、C(t) 逐点距离 **1e-4**、等时权重
0.420384 vs 0.420377；q=0 峰位 0.000（弹性）。
回归测试：`tests/test_finite_temperature_mps_response.py`（2 passed）。
可复现命令与实测输出（PASS，q=1/2 距离 1e-4）记录在
Phase 6 记录的末尾；整套 `scripts/tests` 在 studio2 上 11 passed。

### 4.2 `dmrg_driver.py` 裸解释器路径

`SPINFORGE_JULIA_CMD` 指向**裸 `julia` 路径**（无 shebang）时补回
`--project=<DMRG env> --startup-file=no --history-file=no
--compiled-modules=no --pkgimages=no`；指向**带 shebang 的包装脚本**时仍按
原样使用（由包装器自己选择 project 与编译标志）。回归测试
`tests/test_julia_command_override.py`（2 passed）。

## 5. 第三轮复核：复数/非对称键隐患（2026-12-04）

核验指出的两处边缘隐患已修（详见 Phase 6 记录的"复数/非对称键加固"）：

- ancilla 项改为 `conj(h)`（Hermitian 时即转置），修复复数 DMI/手性键；
- 双站点指标序改为小端以匹配 `ITensor(A, inds...)` 的列优先约定，修复
  站点交换反对称键；
- 门张量在时间循环外预计算。

对照精确有限温 Lehmann（复数反对称键，q=1/2 的 C(t) 距离）：修复后 1.2e-4，
旧指标序 5.7e-2、旧 ancilla 6.3e-2。`e2e/verify_finite_t_mps.py` 现在覆盖
Heisenberg 与复数 DMI 两种键并输出 PASS。

## 6. 由此前的核验驱动的改动

- 新增回归测试 `scripts/tests/test_sse_exact_consistency.py`（N=8、β=1，
  要求 SSE 与精确 ED 差不超过 3σ；studio2 实测 4.9 s 通过）；
- Phase 7 validation 与总览中的 SSE 结论已按核验结果更正；
- N=24 链的 MPS vs SSE 用充分采样重算：`−0.204651` vs `−0.202687 ±
  0.001508`（≈1.3σ），此前的 3.5% 差异确认为采样不足所致。


## 7. Phase 9–12 复核意见处理（2026-12-04）

复核结论：Phase 9 完全通过；Phase 10 有条件通过；Phase 11 单测通过；Phase 12
接口通过。按其意见完成了两项收尾：

1. **Phase 10 TDVP 切空间投影饥饿**（复核给出根因提示）：在 TDVP 之前先走
   `mps_tdvp_warmup=2` 步 gate 撑开键维，再切 TDVP。周期 N=8 环与 gate 的差从
   **3.2e-2 降到 1.9e-5**；开边界链 2e-6–9e-6；`e2e/verify_tdvp.py` 现对该项
   断言通过（≤1e-3）。
2. **Phase 11 非立方晶格倒格矢变换**：新增 `reciprocal_basis(lattice_vectors)`
   与 `transverse_projector/transverse_spectrum(..., reciprocal_lattice=...)`，
   `finite_temperature_ins` 自动从模型 `lattice_structure.lattice_vectors` 推导
   倒格基并在输出记录；六角晶格单测中 `S_perp` 由错误的 5.0 修正为 4.75；
   立方 SrMnO3 数值不变。`scripts/tests` 在 studio2 上 **27 passed**。
