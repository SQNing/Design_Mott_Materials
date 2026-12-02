# SSE 参考精度、4096站点及文献表格对照

从本地main `8454804` 继续；计算全部在studio2，无运行时间截止。
本目录属于benchmark/审计层。产品接收完整局域矩阵及显式物理算符，求解器不读取
论文参考值，也没有按文献名称选择或返回答案。

## 审计入口与来源

benchmark CLI新增 `--sse-memory-mb`（默认仍4096MiB）和 `--order-momentum`
（默认仍原来的零动量）。两者仅对SSE有效；不兼容方法明确拒绝。数值求解内核未改。
远端根目录 `/Users/zhanghuanli/.codex-validation/scalable-quantum-runtime-cFzyIs`：

| 计算 | 冻结源码 | 输出 / 检查点目录 | 状态 |
| --- | --- | --- | --- |
| N64加长SSE参考 | sse-reference-r1 | sse64-reference-r1.json / sse64-reference-r1-checkpoints | 完成，ok |
| 4096站点方格 | sse-reference-r1 | sse4096-runtime.json / sse4096-runtime-checkpoints | 完成，ok；4worker恢复完全一致 |
| 文献L30方格 | sse-reference-r2 | harada30.json / harada30-checkpoints | 运行中 |
| 独立N64 MPS精化 | candidate-mps-r1 | mps64-runtime.json / mps64-runtime-checkpoints | 运行中，见上一phase |

r1源自已验收的combined2f82f04，仅增加SSE预算CLI；r2再增加动量CLI及相应错误提示。
每个原始结果记录启动时源码哈希。活跃快照和检查点保持原样，后续CLI编辑不覆盖它们。

## N64独立加长参考

同一自旋1周期链、J=1、完整Gibbs系综，温度2和1。预先固定8条独立链，每条4000次
预热、128000次生产扫描，seed41033，8worker。原来的4链×8000样本、seed41031结果
继续保留。此次样本数在新MPS最终结果产生之前确定。

| 温度 | 每站点能量及标准误 | 每站点热容及标准误 |
| --- | --- | --- |
| 2 | -0.652707672 ± 0.000431908 | 0.280776739 ± 0.002355688 |
| 1 | -1.052604828 ± 0.000316200 | 0.534066087 ± 0.005060352 |

两个温度均通过采样诊断，所有链trace检查通过。最大split-Rhat1.0000194，最小每链
有效样本约30254，每链64个用于误差估计的分块、每块2000个样本。这里的诊断是经验检查，
不作为严格的平衡或误差界证明。能量标准误比原运行缩小约5.5倍；原、新热容在T=2
相差约1.96个合并标准误，完整保留这项波动。详见 `sse64-reference-summary.json`。

实测墙钟631.077秒，主进程峰值约0.54GiB，最大单个子进程峰值约1.10GiB；后者
不是8个worker的同时总和。CPU累计5034.91秒。N64 MPS同时运行，不能据此作受控
串并行加速比。原4GiB预算在采样前被拒绝，保留 `sse64-reference.log`；此次16GiB
预算通过的保守工作区为12,244,994,496字节，未缩短采样或放宽判据。

`sse64-reference-prior-mps-comparison.json`只对照此前已完成的bond128/256 MPS，
其T=1仍为inconclusive。新的bond512/1024结果尚未完成，不能用旧对照代替新精化。

## 4096站点规模案例

自旋1最近邻反铁磁方格，64×64周期边界、J=1、T=2；8链各1000次预热、8000次
生产扫描，seed41034，8worker，每500完整扫描保存检查点。16GiB预检拒绝，32GiB
通过，保守工作区32,958,339,912字节，8192个局域键核。原预检结果均保留。
计算完成，状态ok。每站点能量-1.398071388 ± 0.000277721，热容
0.644719229 ± 0.018258232；全部trace及采样诊断通过，最大split-Rhat1.0003314，
最小每链有效样本约3198，最大展开阶数11180，预分配上限16241。每条链64个分块，
每块125个样本。详见 `sse4096-runtime.json` 和 `sse-scale-summary.json`。

实测墙钟2116.491秒，累计CPU16850.134秒。主进程峰值263,634,944字节，最大单个
子进程峰值211,042,304字节；没有测得worker的同时总RSS。预检的32GiB预算是保守
容量上界，不是实测内存使用。随后从全部完成的检查点恢复，将worker数8改为4，
2.126秒返回ok，完整scientific grid（含重采样数据、误差和诊断）逐项完全一致，
检查点身份相同；见 `sse4096-resume-comparison.json`。

此规模没有完整谱参考。其正确性依据是此前小体系独立QuSpin对照及逐项采样/trace
诊断，有限尺寸结果不直接标为热力学极限。这是实际完成的规模案例，未设置4096
站点的产品上限，也不保证任意同尺寸Hamiltonian有同样成本或可通过SSE符号检查。

## 文献的同尺寸、同温度对照

采用 [Harada、Troyer、Kawashima，JPSJ67,1130(1998)](https://arxiv.org/abs/cond-mat/9712292)
v3的TableI，打印页3、第一列J/(kBT)=0.50、L=30一行。它给出均匀磁化率
0.104000(8)和交错结构因子4.776(1)。参考值与限制独立存于 `harada-table-i.json`。

本次明确输入周期30×30方格、Sz矩阵、reciprocal-lattice动量[0.5,0.5,0]，
8链各10000预热、64000生产扫描、seed41035、8worker，16GiB预算；保守工作区
13,046,909,328字节。数据产生前固定采样设置；参考数字只由 `compare_harada.py`
在结果完成后读取。

独立约定核查确认，产品 `order_parameter_squared` 是Fourier总矩模方除以N²，
故结构因子及其标准误均乘900；`uniform_susceptibility_per_site` 直接比较，不另乘
N、beta或3。单分量约定由论文高温数据及式(9)识别；原文未明确写出微观求和定义
或空间边界。我们使用周期边界，并保留这个未核实条件。原文按L≥7xi_L判断尺寸
收敛，本次不独立验证其相关长度或热力学极限。

## 审查与复现工具

预检只编译相同CLI输入，不开始采样。初版 `preflight.py` 只拦截SSE回调，错误的
非SSE参数仍可能进入其它后端；独立哨兵复现后，修复为在数值import之前通过
argparse拒绝全部非SSE方法，包括重复和缩写形式。六个CLI负例以及独立哨兵复验
均提前拒绝；红/绿证据在 `review/`。实际预算预检始终使用SSE参数。
最终预算/动量错误路由另有5个检查，见 `sse-cli-r2-checks.json`。

`summarize.py`仅摘要结果并比较同一有限Hamiltonian、不同seed的SSE误差；
`compare_harada.py`核对尺寸、温度、动量和物理分量后进行文献后处理。
所有结果均保留原采样状态及双方标准误，后处理不反向选择seed或调整求解器。

实际输入见 `commands.md`。`source_audit.py` 将每个完成结果的88个记录哈希与冻结
快照逐项核对，并检查其中87个数值Python/Julia文件与本次合并候选一致；benchmark
CLI的r1/r2差异单独保留。`candidate-source-hashes.json`记录候选工作树的精确哈希，
不把基础提交号冒称为已包含CLI改动。来源核查不代替依赖环境验证。

独立审查发现初版源码审计对任意benchmark差异都使用了“已审查”的措辞，已修复
为只允许明确记录的r1/r2哈希组合。其它CLI差异、数值源码变化及伪造冻结记录均
在写出合格报告之前拒绝；三项实际负例见 `source-audit-guards.json`，当前结果的
复验见 `sse-scale-source-audit-r2.json`。此前版本的报告保留以交代修订过程。
复现命令也已明确为恢复运行选用新的结果及日志文件名，避免覆盖原始证据。
