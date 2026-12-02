# Agent 驱动的研究流程

本入口把已有输入规范化、完整 Hamiltonian 对称性检查、可读表达、数值求解与报告接在同一个可恢复任务中。宿主 agent 负责理解研究问题、解释诊断和选择下一步。项目不启动新的 LLM 服务，也不需要文献登记表才能研究新模型。

阶段一的简化是保真整理。小系数项仍进入完整求解；未测量的重建误差为 null，assessment 为 not_assessed。第二阶段增加独立的物理简化候选和对照验证，见 [物理简化协议](physical-reductions.md)。第三阶段用相互作用干预、观测量响应和假设检验支持物理解释，见 [机制研究协议](mechanism-workflow.md)。完整模型单独保留，结论限定于实际计算范围。

## 公开入口

从项目根目录执行，使用装有 NumPy、SciPy 的 Python：

~~~sh
python scripts/cli/research_workflow.py prepare --request request.json --run-dir RUN
python scripts/cli/research_workflow.py status --run-dir RUN
python scripts/cli/research_workflow.py step --run-dir RUN --action action.json
python scripts/cli/research_workflow.py report --run-dir RUN --output-dir REPORT
~~~

step 默认返回后台 worker 标识；追加 --wait 可等本次动作结束。宿主退出后 worker 继续运行，后续进程用同一 RUN 查询或接续。这个接口使用 Linux /proc、文件锁和进程组；它不是集群调度器。宿主应遵守机器的运行政策，较大计算在计算节点上执行。

Python 对应接口位于 scripts/research/workflow.py 与 scripts/research/report.py：

~~~python
prepare_research_task(request, run_dir)
inspect_research_task(run_dir)
execute_research_action(run_dir, action, wait=False)
render_research_report(run_dir, output_dir)
~~~

## 研究请求

~~~json
{
  "question": "寻找一个有限周期超胞参考态，并检查指定波矢处的谐波稳定性。",
  "model": {"schema_version": "lattice-term-contract/v1"},
  "requested_tasks": ["classical_ground_state", "harmonic_spectrum"],
  "budget": {
    "max_solver_runs": 8,
    "max_wall_time_seconds": 180,
    "max_memory_mb": 2048
  }
}
~~~

示例中的 model 要替换为完整 lattice-term-contract/v1 或 canonical-hamiltonian/v1；不能只保留 schema 字段。也可使用 source.path 读结构化模型，或 source.kind=text/document/latex 配合 source.text/source.path 输入 UTF-8 原文。dft2model 导出的 schema_version=1、model_bond_label=cpn_pair_model 可直接放入 model 或通过 source.kind=model_file、source.path 读取；onsite、pair matrix 和 energy_unit 都进入规范模型。原始资料单独保存，不把预期答案放进数值输入。

完整模型要求结构、局域空间、相互作用和声明的结构对称操作。缺少关键物理约定时返回 needs_input。宿主读取问题，结合原始材料提取模型；需要研究者作出的选择必须得到明确答复。宿主可以通过 provide_input.model 送入提取的完整模型，或通过 request_updates.agent_normalized_document 使用已有受约束文档归一化接口。用户不需要手写内部 JSON。

输入文本的现有归一化器可能首先询问 ordinary spin / retained multiplet 路线。宿主可直接从已有明确上下文填写；无法确定时才询问研究者。不能把需要文档提取误报为已经理解了全部模型。

## 五类动作

每个动作必须有唯一 action_id 和非空 reason。ID 可包含字母、数字、点、下划线和连字符，最多 96 字符。

### provide_input：补充或修订

~~~json
{
  "action_id": "clarify-symmetry",
  "type": "provide_input",
  "reason": "研究者确认了结构对称性。",
  "model_patch": {"symmetry": {"operations": []}}
}
~~~

这里的空 operations 只是字段示意，实际必须填写明确的对称操作。model 可提供完整替代版本；model_patch 是递归合并。answers 可记录研究者的自然语言回复。request_updates 可更新 normalization、agent_normalized_document、physics_policy、budget、requested_tasks、question。每次生成新模型版本，原始版本保留。对称性修复仅在用户授权的 physics_policy.symmetry_repair=true 时执行。

接续新的研究问题可通过 request_updates 更新 question 和 requested_tasks；模型内容与约定相同的已有参考态仍可复用。

### propose_reduction：提出独立物理简化候选

使用 transformation.kind=drop_terms 选择完整 term_ref，或 project_local_space 提供明确的局域子空间 isometry。候选绑定当前完整模型，重新接受完整结构对称性检查。准备成功只意味着候选可以进入计算，不能据此声称物理近似成立。使用 calculate/task=reduction_validation 指定经典态、低能谱和逐项容差进行对照；详见 [输入示例与判据](physical-reductions.md)。

### propose_mechanism：设计机制研究

声明完整 term_ref 的分组、各组乘因子以及一个全为 1 的完整模型对照。每个干预点重新检查原结构对称性。随后用 calculate/task=mechanism_test 指定数值实验、标量观测量和可被反驳的机制假设。结论包含支持、反驳或不确定，以及原始响应、证据路径、固定态和重新优化态的能量变化。使用细节见 [机制研究协议](mechanism-workflow.md)。

### calculate：明确的数值动作

普通自旋经典搜索：

~~~json
{
  "action_id": "ground",
  "type": "calculate",
  "task": "classical_ground_state",
  "reason": "先在指定有限周期超胞上搜索满足定长约束的参考态。",
  "settings": {
    "supercell_shape": [2, 2, 2],
    "spin_length": 0.5,
    "starts": 4,
    "seed": 31
  }
}
~~~

复用它计算谱：

~~~json
{
  "action_id": "spectrum",
  "type": "calculate",
  "task": "harmonic_spectrum",
  "reason": "检查已有参考态在指定波矢处的驻点与谐波稳定性。",
  "reference_result": "ground",
  "settings": {"spin": 0.5, "reduced_momenta": [[0,0,0],[0.5,0,0]]}
}
~~~

谱必须引用已有合格经典态，继承其磁超胞；不重新搜索经典态。波矢统一使用原胞倒格矢约化坐标。显式提供的 spin 必须与参考态 spin_length 一致。

返回的谱支包含参考磁超胞引起的折叠。若参考超胞大于实际磁周期，不应直接把最小折叠频率解释为对应原胞波矢的单一激发；当前入口没有计算谱的展开权重。

普通自旋经典搜索现在保存 `ground_state_evidence`，分别说明驻点、有限周期胞和无限晶格的证据范围：

- `stationary`：是否满足已声明的切向梯度容差。
- `finite_cell_status=bound_saturated`：实际定长态在声明的数值分辨率内达到该周期胞的 LT 下界，支持该胞中的经典最小能量结论。
- `finite_cell_status=not_certified`：缺少这样的认证。正的 LT 差距本身不能证明搜索失败，松弛下界可能无法满足每个站点的定长约束。
- `finite_cell_status=inconsistent_bound`：实际能量低于数值下界且超过容差，结果保持 inconclusive，先检查实现和约定。
- `infinite_lattice_status=not_certified`：有限胞饱和不升级为热力学极限证明。

比较容差为 `ground_state_absolute_tolerance + ground_state_relative_tolerance * max(abs(energy_per_cell), abs(bound_per_cell))`，两个参数默认均为 1e-9，必须为有限非负数。能量按每原胞输入单位解释；这不是严格区间算术证明。

默认 `fourier_seed_recovery=true`。当初次搜索尚未认证时，程序从本模型、本周期胞的最低 Fourier 模尝试构造一个补充初态。各向同性交换允许正交的余弦／正弦自旋平面；一般张量使用其实际本征模。只有所有站点同时满足定长约束、完整模型能量符合下界且驻点残差合格时，才额外执行一次优化。不能通过分别归一化明显不等幅的 LT 模来宣称认证，也不因单模构造失败而否定真实基态。

`initial_search` 保留初次搜索的态、能量、残差与各初态记录；`recovery` 保存是否尝试、是否采用、候选构造和额外初态数。每个动作最多增加一个这样的优化初态，仍受同一动作预算约束；`max_solver_runs` 的单位仍是后端调用，不是内部初态数量。可设置 `fourier_seed_recovery=false` 重现原来的纯初态搜索。

保留局域多能级的路线继续提供驻定变分参考，当前没有接入相同的有限胞下界认证，`finite_cell_status` 为 `not_assessed`。

保留 N 能级的 classical_ground_state 使用 starts、seed、max_linear_size、max_sweeps 等既有局域射线参数；不能把任意 supercell_shape 当成已支持参数。它在结构维度决定的有限尺寸序列上搜索，max_linear_size 必须有限。对应谱动作也引用参考结果，并给 reduced_momenta；不用 spin 字段，不推断物理自旋表示。

可通过 wall_time_seconds 对单次动作设更小时间限额；整个任务的总计算时间、实际调用数和每次进程地址空间内存均受 budget 约束。记录的计算时间包括 worker 启动与运行，不包含两次动作之间的等待。地址空间限制是保守的内存上限，可能先于物理内存耗尽触发。

### assess：解释已有证据

~~~json
{
  "action_id": "interpret",
  "type": "assess",
  "reason": "参考态和谱的诊断满足本次有限范围问题。",
  "answer_status": "answered_within_scope",
  "conclusion": "找到了所检验周期超胞中的稳定参考态。",
  "scope": "指定超胞与已采样波矢。",
  "limitations": ["未证明热力学极限的基态。"],
  "evidence": [
    {"result_id": "ground", "path": "calculation.energy_per_cell"},
    {"result_id": "spectrum", "path": "calculation.stability"}
  ]
}
~~~

answered_within_scope 必须有覆盖 requested_tasks 的当前模型结果、存在的证据路径和明确范围。partial、inconclusive 用于尚未完成的问题。程序检查证据引用、结果状态和任务覆盖；结论的物理解释仍是宿主 agent 的责任，不是自动证明。

`assess` 可显式声明 `claim_level`：

| claim_level | 完成结论所需证据 |
| --- | --- |
| `within_recorded_scope` | 默认兼容原协议，仅回答已记录的有限数值问题，不构成新增基态认证 |
| `stationary_reference` | 所引用的经典参考必须有已记录的驻点证据 |
| `finite_cell_ground_state` | 所引用的经典结果必须有 `finite_cell_status=bound_saturated`，不接受仅驻定或无认证字段的历史结果 |
| `thermodynamic_ground_state` | 当前有限计算路线不能据此设置 answered_within_scope，可保留为 partial/inconclusive 的待解决问题 |

宿主在明确回答“该周期胞的基态已找到”时应使用 `finite_cell_ground_state`。报告同时显示声明层级、初次能量与最终能量、有限胞证据和补充搜索；读报告不启动补算。

## 当前接通的范围

| 模型/任务 | 当前能力与限制 |
| --- | --- |
| 普通自旋 | 完整双线性交换张量；有限周期定长经典搜索、谐波谱、MC、尺寸比较、有限簇量子低能谱、Fourier 诊断 |
| 保留 N 能级 | 同一局域维数、完整 Hermitian onsite 矩阵和一般 pair matrix；CP 局域射线优化与 Python GSWT，保留全部 N-1 激发；quantum_low_energy 接通完整局域算符的有限周期簇 ED |
| 单独偶极任务 | model.kind=dipolar_geometry，显式 lattice_vectors、fractional_positions、moments；task=dipolar_ewald |
| 不支持项 | 完整模型含当前求解器不支持的项时停止，保存原项；不截断为双线性模型 |
| Sunny（CPN） | settings.backend=sunny 时接通 `sunny-cpn-minimize`（task=classical_ground_state）与 Sunny 有限温采样（task=classical_monte_carlo，temperatures/pt_temperatures/wl_bounds）。仅限保留 N 能级 CPN 模型；Julia 环境探测失败时返回 `backend-not-connected: julia-unavailable`，不回退到 Python 后端 |
| 量子 ED | task=quantum_low_energy：支持 eigenvalues="all" 全谱与 eigenvalues_only；局域能级可指定整数 charge_sectors 与有限单项式群的不可约表示/行分块，不从维数推断 spin。没有默认 N 或 Hilbert 维数硬上限；1024 是自动稠密/迭代选择阈值，全谱仍走稠密分块，并按实际块和输出预检内存。max_dimension 仅作为用户显式约束 |
| 其它量子后端 | ITensor DMRG、NetKet VMC 接受一般 retained-local onsite/pair 算符，支持有限周期链、二维与三维几何及自定义排序。quantum_thermodynamics 接通任意局域维数的完整复 Hermitian 模型，可用精确热迹、随机热态、MPS 或通过检查的二能级/多能级 SSE；详见 [通用有限温接口](quantum-thermal.md) |
| 显式指定其它后端 | 除上述已接通路由外，未连接到此入口的请求返回 backend-not-connected，适配层不自动替换后端 |

矩阵单位基的对称作用用 dimension² × dimension² 的显式 symmetry_actions 表示；它对局域算符矩阵按 row-major 的 (bra,ket) 索引作用。pair_matrix 存储为 (left_bra,right_bra;left_ket,right_ket)，换端是交换两个 Hilbert 因子，不是 Hermitian 转置。

历史接口也用 pair_matrix 名称存储算符基上的系数张量。规范化会记录 coefficient_representation，区分 full_pair_operator 与 operator_coefficient_tensor；只有前者进入新的保留能级求解器。原有系数张量的对称变换语义保持兼容。

保留能级量子动作示例：

~~~json
{
  "action_id": "retained-ed",
  "type": "calculate",
  "task": "quantum_low_energy",
  "reason": "在指定有限周期簇上直接求解完整局域算符。",
  "settings": {
    "supercell_shape": [2, 2, 1],
    "eigenvalues": 4,
    "boundary": "periodic",
    "observables": ["gaps", "entanglement", "local_density_matrices"]
  }
}
~~~

supercell_shape 按实际键连接选择；上例适合方格模型，不能让一条键的两端映到同一 Hilbert 因子。只支持周期边界、同一局域维数和完整的一体/二体算符。自旋与动量扇区、物理算符不会由局域维数自动推断，不支持的请求在 worker 启动前拒绝。默认纠缠切分为站点序列的前一半，可用 entanglement_cut 指定非空真子集；站点按 cell-major (x,y,z) 后 basis-site 排列。简并基态的密度矩阵与纠缠描述返回的一个纯态，不是简并系综。结果保存本征残差、正交误差、各 canonical term 的周期实例数和工作内存估计。

物理算符通过模型顶层 physical_observables 传递，schema_version=local-observables/v1。operators 中每项必须指定 observable_id、site、basis_ref、components、units、coordinate_frame、matrices；矩阵维数及基必须与该站点一致，必须 Hermitian 且有限。相同 observable_id 在不同站点需使用同样的分量、单位和坐标约定；不补造未声明站点上的算符。dft2model 导出的磁矩保留 mu_B 单位，不能随 Hamiltonian 的 eV→meV 换算。投影元数据明确记录直接子空间投影及未包含的虚电荷修正。

ED/DMRG/VMC/CP 经典态动作的 observables 可包含 physical_observables（局域期望）和 physical_correlations（完整两点张量）；后者可配 observable_momenta，生成静态结构因子。结果在 calculation.physical_observables。关联张量顺序为 site,component,site,component；同站点分量保持矩阵乘法顺序，并保留非对易产生的虚数。Fourier 算符使用负相位，结构因子按该算符明确覆盖的站点数归一化，并同时提供原始及连通结果。observables=true 在有显式算符时自动测量局域期望。VMC 对每个 Hermitian 估计量独立检查链混合与有效样本数；采样错误、变分偏差与投影近似分开说明。结构因子的联合采样误差不由单查询误差直接相加推断。

propose_reduction 的 project_local_space 同时投影 Hamiltonian、物理算符与对称表示；change_local_basis 使用 unitary 字段进行同维幺正基变换，物理矩阵与 Hamiltonian 共同变换。物理算符内容进入 model_id，改变测量定义会使旧测量缓存失效。

自动推导结构对称性时同时验证 onsite 与键矩阵；输入已经显式声明的非平凡对称操作仍必须通过完整 Hamiltonian 的严格检查。预检和 worker 使用同一个有效内存上限，即 action.settings.max_memory_mb 与任务 budget.max_memory_mb 中较小者；未指定动作上限时继承任务预算。

同一保留能级输入可使用 task=quantum_ground_state_dmrg，设置 dmrg_sweeps、dmrg_maxdim、dmrg_cutoff、seed 和 supercell_shape；observables 支持 entanglement、local_density_matrices。它直接编译完整矩阵，不赋予局域态自旋解释。2D 条带按蛇形 MPS 排序，输出 mps_order 与原站点的对应关系。内存预检根据 MPO/MPS 工作区估计，不采用 ED 的指数维数限制。能量声明为 variational_upper_bound；最终态的能量、方差、sweep 能量变化和截断误差共同描述收敛，不能据此证明全局基态。任务和 backend 必须一致；不能把 DMRG 结果当作 quantum_low_energy 的精确本征对。

task=quantum_ground_state_vmc 使用 NetKet 的通用离散局域空间和复数多值 RBM，保持完整 onsite/pair 矩阵及输入基顺序。vmc_sampler=full_sum 对当前变分态精确求和，不对角化求基态；metropolis 进行实际采样，auto 在维数不超过 vmc_exact_threshold（默认 20000）时选 full_sum，否则选 metropolis。另有 exact 模式，从枚举得到的概率分布独立抽样，仍有采样误差。优化由 vmc_n_iter、rbm_alpha、vmc_learning_rate 控制；采样设置包括 vmc_n_samples、vmc_final_samples、vmc_n_chains 和 seed。observables 支持 local_density_matrices；crosscheck=true 在 ED 资源范围内比较能量。方差阈值 vmc_variance_tol 按站点计，未满足时为 inconclusive。输出误差对应总能量，并单独给出每站点误差；不包含 ansatz 偏差。低方差也可能来自激发态，不能据此证明全局基态。

task=quantum_thermodynamics 配合 quantum_method=sse 可进行真实 SSE 有限温采样。
完整二能级矩阵先接受 XXZ／横场 Ising 顶点和有限周期图的符号检查；多能级矩阵还需通过非简并可加整数荷认证及局域实符号规范检查。普通自旋需明确 spin，允许适用的更高自旋；详见 [SSE](quantum-sse.md)。
物理磁矩必须提供 observable_id、component 及对应的对角矩阵。能量、热容、Kubo 磁化率、关联和 Binder 累积量带独立链诊断与分块误差；短采样或冻结链给出 inconclusive。
接口、限制与可重采样的数据格式见 [quantum-sse.md](quantum-sse.md)。

task=classical_finite_size 和 task=quantum_finite_size 可接收 supercell_shapes 与显式 scaling 设置。
经典 MC 与量子 SSE 输出可比较的独立链分块数据；指定临界指数、尺寸与温度窗口后，可拟合 Binder 累积量及交点漂移，传播共享尺寸的误差相关性，并检验拟合质量和窗口稳定性。
数据不足或诊断失败时返回 inconclusive；通过也仅支持所选标度假设下的估计。
详见 [finite-size-scaling.md](finite-size-scaling.md)。

VMC 的 full_sum 输出 variational_upper_bound，采样输出 variational_energy_estimate。采样还需通过能量链的一致性（R_hat 不超过 1.1）和有效样本数（至少 128）检查；方差低但采样检查失败仍返回 inconclusive。exact 枚举抽样使用一个 dummy chain，vmc_n_chains 对它不适用。统计诊断不证明所有可观测量的遍历性。

MC 接口保留温度、误差、相关时间和有效样本数。已有采样器没有证实平衡性，因此单次 MC 输出为 inconclusive，不能据此宣布临界温度或临界指数。有限簇量子谱要求有限 Hilbert 空间、内存上限与本征残差；周期映像落到同一个自旋的量子配置会明确拒绝。

Ewald 必须提供 alpha、real_cutoff、reciprocal_cutoff、boundary（tin_foil 或 vacuum_sphere），以及需要通过的 cutoff_tolerance。它只计算显式偶极几何，不会混入短程 Hamiltonian 或其它求解器；截断比较不是严格误差界。

## 诊断与继续

- 驻点残差大：加强收敛，或把已有状态作为新经典搜索的 seed。不能直接用于谐波谱。
- 独立初态能量不同：增加初态并记录竞争解；向量不同本身不证明不同相。
- 有限尺寸或波矢采样不足：扩大相应检查范围，保留原范围限制。
- 谱不稳定：返回参考态搜索，保留软模和复频诊断。
- MC 统计不足或平衡性未证实：增加独立运行、热化和采样，并解释仍欠缺的证据。
- 预算不足：保存结果并作 partial/inconclusive 评估；不把计算完成等同于问题解决。

## 保存与恢复

RUN 保留 request.json、source-provenance.json、state.json、decisions.jsonl、
models/model-NNNN 的原始/规范/可读模型，以及 steps/ACTION 的动作、输入、执行记录、日志与结果。
状态索引原子写入，输入和完成结果可独立读取。状态检查不启动新 worker。

同一 action_id 的相同提交幂等；同 ID 不同内容拒绝。不同 ID 但完整模型、设置、参考结果和代码/环境身份均相同的已完成计算会被复用。模型或单位/基底标签改变、相关代码或环境改变，旧参考不能当作兼容参考。代码身份按任务作用域分组哈希（`research/contracts.py` 的 TASK_CODE_GROUPS）：改动与本任务无关的后端代码不会使缓存和参考链失效；2026-11-18 之前的旧记录按全树身份比较。活动 worker 的 PID、主机和进程开始时间一起检查，不能只靠 PID 判断；无 /proc 的平台（如 macOS）优先用 psutil 的 create_time，psutil 不可用时退回 ps 的启动时间；两者都不可用时记为身份未知，不臆断存活。

每个新 worker 定期将单调时钟测得的耗时写入 `timing.json`，完成或受控失败时保存终止耗时。监督进程丢失而计算子进程已有完整结果时，耗时仍可从子结果恢复。确认进程已中断后，按最后计时检查点固定记账，不把之后的闲置时间计入预算；未观测到的故障尾段用 `time_accounting.uncertain=true` 保留，不伪装成精确耗时。旧的中断记录若无计时检查点，则保守计入原先已分配的 `timeout_seconds`，这个固定预留不是实测运行时间。原始执行记录不重写，报告展示每步记账来源。这里的进程预算适用于当前本地 worker，并非 Slurm 的 TimeLimit 设置。

报告只读取已有证据，输出 Markdown、谱 CSV 和采样数据。它不会补算缺失阶段；没有 assess 时明确显示研究问题尚未被评估。磁超胞、局域维数、统计限制、失败与建议动作随结果保留。

## 可复跑检查

~~~sh
PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
python -B -m pytest -q -p no:cacheprovider scripts/research/tests
PYTHONPATH=scripts python -B -m research.examples --output-dir NEW_INPUT_DIRECTORY
~~~

examples 只生成模型与请求，不携带预期物理答案。验收测试的期望值留在测试层。实际宿主操作与输出位置见 stage-one-acceptance.md。

## MPS/VMC 的空间、收敛和运行预算

普通自旋默认在完整 Hilbert 空间优化；只有显式设置 sz_total 才限制磁化，并先验证其守恒性。不能因为 Hamiltonian 有 U(1) 对称性就自动假定零磁化是基态。尚未实现的动量、一般 charge/irrep 限制与开边界请求会被拒绝。两位点 DMRG 至少需要两个站点；单站点可使用 ED。

有限周期链、二维和三维几何都可用蛇形 MPS 排序，也可用 mps_order 指定站点置换。不设置链长或条带宽度硬上限。ITensorMPS 的 dmrg_maxdim 是 MPS 键维数上限，dmrg_cutoff 是变分态的截断控制。Hamiltonian MPO 用 cutoff=0.0 编译以保留非零耦合。三维或宽二维截面通常需要更大的键维数；允许输入并不保证可负担或收敛。内存估计包含双 MPO 能量方差环境、关联矩阵、输出及 MPS/MPO 工作区。

NetKet 的复数 RBM 由 rbm_alpha 控制容量。误差有三种来源：有限网络的表达能力、优化未找到全局最小值、Monte Carlo 有限样本/混合不足。full_sum 消除采样误差，仍保留前两项。exact sampler 只是从当前变分态精确抽样，并不是精确求解基态。自旋大于 1/2 的固定磁化采样使用守恒的双站点再分配更新，可以改变各能级占据数；单纯交换更新会错误地额外固定占据数。输出分别报告变分能量、方差、采样诊断和可执行的同扇区 ED 对照。

不显式指定时，DMRG/VMC 子进程及 research 总预算均无墙钟截止时间。用户给出的 dmrg_timeout_seconds、vmc_timeout_seconds、wall_time_seconds 或 budget.max_wall_time_seconds 仍生效。max_memory_mb 是可调资源预算，不是 N 上限。环境可由 SPINFORGE_DMRG_PROJECT 和 SPINFORGE_NETKET_PYTHON 指定，记录在结果来源身份中。
