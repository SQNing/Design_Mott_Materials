---
name: 06-crosscheck-report
description: 为每个材料级结论生成可复现的交叉核验报告：独立方法/尺寸 ≤2σ、误差拆分、有限尺寸与单位说明、validation 目录存档与索引更新。
---

# 06 — 交叉核验与报告

**阶段**: S5（收口）
**触发**: 任何将进入结论/论文/交付的数值结果。

## 报告模板（Markdown，存到
`spinforge/docs/superpowers/validation/<YYYY-MM-DD>-<slug>/README.md`）

```markdown
# <标题>

日期 / 主机 / python / 关键后端版本 / git commit
## 模型与来源
- intake_spec / effective_model path、U、J_H、订单 observable_order
- 单位（meV 或输入单位）、g 因子、常数项处理（pair 常数/onsite 丢弃）
## 方法
| 方法 | 尺寸/L | 温度/参数 | seed | 代码路径 |
## 结果
| 量 | 主方法 | 独立对照 | Δ/σ | 备注 |
## 交叉核验
- 独立方法对照（ED/TPQ/SSE/MPS/QMC）每个量 ≤2σ 或相对误差 <5%
- 尺寸/收敛：L 序列、误差棒、有限尺寸外推
## 已知限制与边界
- 阻挫/DMI/维度/温度/符号问题/GPU 依赖
## 复现
```bash
命令 + 环境变量
```
## 产物
- JSON/CSV/图路径
```

## 工作流

1. 收集主结果与至少一个独立对照（不同算法或不同尺寸族）。
2. 计算 σ 或相对误差；超过阈值 → 诊断（常数项、g 因子、单位、尺寸、
   sign problem、收敛）后再决定是否发布。
3. 写报告并更新 `docs/superpowers/validation/SUMMARY-2026-12-04.md` 与
   索引 README 行。
4. 报告必须能由"复现"段落的命令在干净环境重跑。

## Fail-closed / 状态定义

| 状态 | 条件 |
| --- | --- |
| `usable_within_scope` | 有独立对照且 ≤2σ；限制已写清 |
| `inconclusive` | 无独立对照、误差不可信、或尺寸明显不足 |
| `unsupported` | 后端/模型超出能力（DMI→DSQSS、GPU 缺失等） |

禁止：只报一个方法的结果就写"已验证"；隐藏体系性误差；把 MC 统计误差
当成系统误差；不写温度/尺寸/seed。

## 验收清单

- [ ] 单位与常数项约定（pair 常数、onsite、g²）写明
- [ ] 每个数值量有误差（统计+系统/尺寸）
- [ ] 至少一个独立方法/尺寸对照 ≤2σ 或相对误差 <5%
- [ ] 有限尺寸/收敛说明
- [ ] 复现命令可直接运行（环境变量、seed、路径齐全）
- [ ] validation README + 总索引已更新

## 参考样例

- `docs/superpowers/validation/2026-12-04-phase13-dsqss/README.md`
  （DSQSS 部署 + Lρ_s T_N + 单离子各向异性交叉验证）
- `docs/superpowers/validation/2026-12-04-phase14-sac-ins/README.md`
  （DSQSS S(q,τ) + SAC/MaxEnt + 协方差/等温线）
