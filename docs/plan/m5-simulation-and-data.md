# M5/M5A：仿真、simulation plan 与数据

> **HISTORICAL / PARTIALLY SUPERSEDED:** 固定 M5 design→netlist→simulation→dataset 闭环保留为已验证 proof/convenience。
> 本文的独立 headless job、M5A plan/sweep/optimization、manifest/digest/provenance 产品路线不是当前 backlog；
> 通用仿真编排默认通过 `AdsSdk.execute_python()` 表达。

> 本文件只定义范围和验收，不维护 checkbox、认领或动态依赖。权威任务状态与依赖只看 [`PLAN.md`](../../PLAN.md)。

## 总体模型

M5 将 netlist→`hpeesofsim`→dataset 建模为独立 headless job。M5A 在单 job 上建立 ADS-native controller/analysis、
sweep/corner/optimization 和 waveform 产品层。该接口不伪装成 Maestro/ADE，也不要求 GUI Bridge 参与 simulator 生命周期。

输入、环境、日志和结果必须显式绑定 design/netlist fingerprint、release/profile、ADS/PDK/model identity 和 digest；
任何代码都不得从目录 mtime、文件名或“最新结果”猜测成功产物。

## M5：单个 headless job

### M5-01：ADS runtime resolver

从 profile 的显式 ADS install root、可验证版本文件和已知启动脚本解析 executable、bundled Python、library/data tools。
`command -v` 只能作为辅助证据。解析结果包含 canonical path、regular-file/owner/mode、ADS version 和 capability；不执行未知脚本。

### M5-02：boot environment

每次 SSH 命令显式、可审计地加载 ADS boot environment，固定 shell/argv、环境 allowlist、输出上限和 timeout。
验证 `hpeesofsim`、dataset tool、dynamic library 和 license client 所需变量；不继承本地 secret 或任意用户 alias/function。

### M5-03：netlist generation/staging

复用 M4A-06 的设计导出或接受显式本地 netlist。验证 format、encoding、大小、include/model/PDK 路径和依赖闭包；
stage 到唯一 owned workdir，重写只允许已定义 path mapping，并生成逐输入 manifest/digest。

### M5-04：simulator runner

以 argv 形式启动 `hpeesofsim`，每次 job 使用 collision-free workdir、固定 cwd、环境 allowlist、process identity、deadline 和资源元数据。
stdout/stderr 有界捕获，正式 log/dataset 路径由请求和 manifest 决定。

### M5-05：终态判定

综合 launcher/return code、stdout/stderr、正式 simulator log、terminal success/failure marker、dataset existence/type/size/digest 和 job identity。
任一证据冲突返回 failure/partial，不因旧 dataset 存在而 success。

### M5-06/M5-07：dataset 与降级导出

首选 `keysight.ads.dataset` 读取 key、shape、axis 和有界 summary/DataFrame；不可用时使用经验证的 `ds_export`/`dsdump` 和 CSV。
所有后端输出归一到 typed result，并保留 backend、version、warning、truncation、source digest 和降级原因。

### M5-08：license 与资源

实现 license health、feature/mode、并行上限、CPU/memory/runtime 元数据。license 不可用与 simulator failure 分开；
并行默认保守且 profile-scoped，不以无限重试冲击 license server。

### M5-09：provenance

每次结果记录 source design/netlist fingerprint、release/profile、ADS/PDK/model、input manifest、simulator argv/environment allowlist、
job/log/dataset/artifact digest 和时间。可从 dataset 追到输入，也可从请求枚举所有输出。

## M5A：ADS-native simulation plan

### M5A-01：capability/schema

通过 ADS2025 Help RAG、安装源码、官方示例和 disposable fixture 建立 controller/analysis、variable/parameter、sweep、corner、
optimization goal/constraint/options、output expression 和 dataset 的 canonical typed schema。逐 controller/analysis 给 GO/受限/NO-GO。

### M5A-02：plan inspect/snapshot

只读取显式 target design，输出 controller type、analysis、变量依赖、sweep tree、corner/model/PDK、outputs 和 unsupported fragments。
不隐式打开设计、不读取 GUI selection、不因无法表达某 fragment 而静默丢弃。

### M5A-03：validate/dry-run/materialize

canonical plan 验证引用、类型、单位、范围、依赖 DAG 和 capability，生成可摘要 netlist/input bundle。保存设计与仅生成临时输入是
两个显式 operation；materialize 不隐藏 mutation。相同 plan/environment identity 应生成相同 canonical manifest。

### M5A-04：sweep/corner orchestration

每个 point/corner 有独立 identity、input/workdir/job/result/provenance。支持 bounded concurrency、partial failure、cancel/status/resume，
聚合表明确 missing/failed/cancelled point，不复制旧结果填洞。

### M5A-05：optimization

typed 请求包含 objective/constraint、variable bounds/unit、strategy、budget、seed 和 termination。支持 checkpoint/resume、best-so-far、
evaluated point 和终止原因。expression 仅来自 allowlisted parser/evaluator，不允许 arbitrary code 或 shell hook。

### M5A-06：waveform/metric schema

表达 independent/dependent axes、name/unit、real/complex、multidimensional shape、sweep/corner coordinates、missing/NaN policy。
实现 bounded slice、scalar metric 和来源明确的 expression evaluation；metric 记录输入 slice/digest、evaluator/version 和单位。

### M5A-07：export 与大数据

至少支持 CSV 与一种保留结构/元数据的格式；评估 Touchstone、MDIF、Parquet 等 ADS 相关格式。大数据使用 page/slice/chunk/stream、
临时 artifact 和 digest，不能强制将完整 dataset 装入内存或单个 JSON；所有上限和 truncation 显式。

### M5A-08：golden workflows

建立 DC/AC/S 参数/瞬态中 ADS 可证明子集、nested sweep、corner、complex waveform 和失败点 fixtures。
optimization 使用小预算 deterministic fixture，覆盖 checkpoint/resume、best point 和 metric provenance。

## 阶段门判定

M5：相同 netlist 可重复得到可验证 dataset；错误仿真不混旧产物；GUI Bridge 不参与；完整 provenance 可双向追溯。

M5A：plan canonicalization/materialization 可重复；unsupported 不静默丢失；sweep/corner/optimization 子任务独立可恢复；
waveform axis/unit/complex/shape 保真；在用户完成正式 manual attach 后，至少一条
design→plan→simulation→metric/export live workflow 不再需要 Console 操作。
