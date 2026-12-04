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

## 4. 由核验驱动的改动

- 新增回归测试 `scripts/tests/test_sse_exact_consistency.py`（N=8、β=1，
  要求 SSE 与精确 ED 差不超过 3σ；studio2 实测 4.9 s 通过）；
- Phase 7 validation 与总览中的 SSE 结论已按核验结果更正；
- N=24 链的 MPS vs SSE 用充分采样重算：`−0.204651` vs `−0.202687 ±
  0.001508`（≈1.3σ），此前的 3.5% 差异确认为采样不足所致。
