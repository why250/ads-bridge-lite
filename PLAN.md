# ads-bridge-lite 任务状态计划

> 本文件是当前任务状态的唯一来源。历史的受限 typed-API 路线已原样归档为
> [2026-08-15 raw bridge 重定向前计划](docs/plan/archive/plan-before-raw-bridge-2026-08-15.md)。
> 本计划以“先跑通远程原生脚本执行桥”为主线；长期产品化能力不阻塞当前交付。
> 最后更新：2026-08-15

## 项目目标

让本地 Python 程序或 AI Agent 通过 SSH，调用一个已经运行的 ADS GUI 进程，并在该进程的现有 GUI/
设计上下文中执行 ADS 原生 Python 脚本，取得可诊断的执行结果。AEL 只在官方进程内入口得到验证后加入；
入口不足时明确报告 `unsupported`，不阻塞 Python 主路径。

本项目参考 `virtuoso-bridge-lite` 的架构和能力分类，但不复制其模块、API 或 ADS 未验证的语义。ADS
入口必须由 ADS 2025 Help、安装源码或隔离 live fixture 证实。

## 当前交付：Python Raw Bridge Demo（D0）

### 当前状态

| 字段 | 当前值 |
| --- | --- |
| 当前阶段 | R0：远程原生脚本执行闭环 |
| 当前任务 | R0：Raw Script Bridge MVP 已交付 |
| 状态 | `COMPLETE`；R0-01..R0-06、最终回归、live evidence 与 endpoint cleanup 全部完成 |
| 已有基线 | 已可 SSH 到已运行 ADS，经 owner-only Qt local socket 在 ADS GUI thread 执行五个只读 operation；已具备 manual attach、profile、tunnel、部署和结构化读取 |
| 已知阻塞 | 无；R1 及安全策略产品化均为后续任务，不属于本次 demo 交付 |
| 不做 | D0 不做 AEL、CLI、完整 facade、stdout/stderr 捕获、context selector、设计写入、restart 验收或完整安全产品能力 |

### D0 完成定义

在用户手工 attach 且显式启用 raw demo 的 ADS GUI 进程中，本地 Python 经现有 SSH tunnel 提交一段
Python source；source 在既有 Qt GUI-thread dispatcher 中执行，通过约定的 `bridge_result` 返回
JSON-compatible 值，语法错误或运行异常以结构化错误返回。真实 live smoke 只读取当前 ADS/workspace，
不修改或保存设计。

### 开发期不可省略的底线

- 这是单用户、受控开发模式的任意代码执行能力，不承诺多用户、生产隔离或无人值守安全性。
- endpoint 仍只绑定 ADS 用户私有 local socket；远程访问仍只经已验证的 SSH loopback forwarding。
- 每个新 ADS 进程由用户执行一次固定 manual bootstrap；不通过键鼠向 ADS Console 自动粘贴脚本。自举与
  远程执行的边界见 [说明](docs/notes/ads-gui-bridge-bootstrap-vs-remote-execution.zh-CN.md)。
- 现有只读 manual attach 默认不注册 raw operation；D0 使用名称和行为都明确的独立 opt-in bootstrap。
- `script.execute` 标记为 `RUN`。D0 验收脚本虽然只读，但该 operation 本质上仍可执行任意 ADS 内嵌 Python，
  不能把“只读 smoke”误解为技术沙箱。
- 脚本必须由调用方显式提交；不在后台自动执行、重放或从未声明路径自动加载。
- GUI 调用仍串行进入 ADS GUI thread。客户端超时只表示结果未知，不宣称 ADS 已取消脚本。
- D0 复用现有 request/response、UTF-8 和 deadline 上限；CLI、持久日志、审计以及 stdout/stderr 捕获后置。
- live 写入只用专用 disposable workspace，不修改用户设计；这是 MVP 验收约束，不是完整的 preview/rollback 产品。
- 若 AEL 没有可证实的官方进程内入口，返回明确 `unsupported`；不得以模拟键盘、Console 粘贴或猜测 API 替代。

## 阶段总览

- [x] F0：ADS 2025 可行性调查
- [x] M0：现有 ADS GUI 的只读 RPC 闭环
- [x] H0：M0 交接与环境迁移准备
- [x] M1：协议、结果模型与本地 Bridge
- [x] M2：SSH tunnel、部署、profile 与生命周期
- [x] M3：session/workspace/schematic 结构化读取
- [x] D0：Python Raw Bridge Demo
- [x] R0：Raw Script Bridge MVP
- [ ] R1：将重复脚本工作流按需封装为 typed ADS 操作（远期）
- [ ] R2：仿真、数据、artifact 与作业恢复（远期）
- [ ] R3：layout、窗口恢复与产品化（远期）

已完成阶段的证据见 [M0–M3 摘要](docs/plan/completed-m0-m3.md)。当前重定向前的所有 M4–M8
任务、规格和研究实现均保留在归档计划及仓库中，未删除；它们不再是当前主线的前置条件。

## D0：Python-only 远程执行最小闭环

### D0-01：最小协议与 ADS Python adapter

- [x] 在开发模式 registry 增加 `script.execute`，D0 只接受 `language="python"` 和显式 `source`，风险为
  `RUN`；不改变默认只读 manual registry。
- [x] 只通过独立、显式 opt-in 的 raw demo bootstrap 注册 handler，使正常 manual attach 继续保持五个只读
  operation。
- [x] 复用现有 request identity、UTF-8、request/response byte limit、deadline 和 GUI-thread dispatcher；
  不增加后台线程、shell 或第二套传输。
- [x] 在每次请求的独立 namespace 中 `compile`/`exec`；脚本显式导入 ADS 模块，并把返回值写入
  `bridge_result`。
- [x] 复用正式 `ExecutionResult` envelope：外层保留 `request_id`、status/execution state 和 `error`；成功
  `data` 固定包含 schema、`language` 和 `result`。`bridge_result` 不是 JSON-compatible 值时明确失败。
- [x] D0 不捕获 stdout/stderr，不承诺持久日志；timeout 延续 `completion_unknown`，不声称已取消宿主代码。

验收：daemon-free tests 覆盖成功、语法错误、运行异常和 source 超限；response 可稳定 JSON 编码。已通过
380 个 unit tests（7 skipped）、M0 46 tests、M1-00 12 tests、Ruff 90 files 和 strict mypy 87 files。

### D0-02：本地 Python 与 SSH live smoke

- [x] 复用现有 `AdsClient`、profile 和 SSH tunnel，从本地 Python 直接提交请求；D0 不以新增 CLI 或完整
  facade 为前置条件。
- [x] 创建并完整复验隔离 release：bundle SHA-256
  `aa588749f81263eb1d2e4f04d781a1a3c533d4ef81044fc13bf044905f884d97`，45 files，未让 ADS 加载。
- [x] 将固定 bootstrap 部署到 owner-only 目录并复验：目录 UID 1000/mode `0700`，文件 UID 1000/mode
  `0600`，SHA-256 `a20ac44fa164ef7a741a1e42d6e3096c39f7bc01e5b62af76aa7a1243dc162bd`。
- [x] 用户在一个已运行 ADS 进程中执行一次 raw demo bootstrap；agent 不控制或粘贴 Console。
- [x] 提交只读 source，读取 `de.is_pde_app()`、workspace 是否打开及 active workspace path，并通过
  `bridge_result` 返回。
- [x] 证明 source 实际运行于当前 ADS GUI 进程的既有 Qt GUI thread，结果或异常能回到本地调用方。

验收：本地 Python 经 SSH 完成一次真实 ADS 只读调用，返回当前 ADS/workspace 的可解析结构化结果。

### D0-03：回归与证据

- [x] 复核默认 manual attach 仍只注册 `health`、`session.inspect`、`catalog.list`、
  `schematic.inspect_active`、`schematic.inspect`。
- [x] 运行现有五个只读 operation 的针对性回归，确认结果和错误语义不变。
- [x] 记录 ADS/Python 版本、request identity、source digest、GUI thread 证据和脱敏结果。
- [x] 在 live smoke 后关闭 raw demo endpoint 或随 ADS 正常退出，不把 D0 误标为生产安全能力。

验收：D0 live evidence 可复现；默认只读路径无回归；未修改、保存或生成 ADS 设计数据。

Live evidence（2026-08-15）：ADS `ADS2025`、内嵌 Python `3.12.2`；workspace 只读结果为
`/home/userone/Desktop/MyWorkspace_wrk`。主 smoke request ID 为
`9ca3dd15-bbd4-42e9-9727-15226c9203df`，source SHA-256 为
`8ca89eb7c4d6aa728a32c3f37ea06b0edb7957c671d53e12da9e7926384a14b9`；script、dispatcher GUI 与
Qt slot thread ID 均为 `140200546966976`。版本取证 request ID 为
`9d941651-cda6-438f-9373-d3b189d8314f`，source SHA-256 为
`bf497bc7b79f8e23a7db7778c6575fda9d733fab96cc32dc07906b4e9c04b2b0`。两次临时 SSH forwarding
均已取消，ControlMaster 已关闭，本地 `127.0.0.1:48766` 无 listener。
用户随后在 ADS GUI thread 调用正式 `stop_addon()`，返回 `running=false`、`already_stopped=false`、
`response_count=2`；只读 SSH 复验确认远端 socket 不存在。

## R0：远程原生脚本执行闭环

### R0 完成定义

在 D0 Python-only 闭环之上，本地 Python facade 和 CLI 能经 SSH 提交 Python source，并获得固定 schema 的
成功/失败、输出、异常和执行状态。Python 路径能够读取当前设计、修改 disposable workspace 中的一个参数、
保存并回读。AEL 若有经验证的官方进程内 source 入口则加入；否则以稳定 `unsupported` 和可复现证据完成，
不阻塞 R0 交付。

### R0-01：补全 Python 语义并判定 AEL 能力

- [x] 在 ADS 2025 Help、安装源码和隔离 live ADS 中分别确认：
  - 内嵌 Python 的官方调用入口、所在线程、可用全局对象和异常行为；
  - AEL 的官方进程内执行入口、当前 design/window 上下文、返回值/输出/异常行为；
  - 两种语言能否安全捕获 stdout/stderr，以及不支持时的准确限制。
- [x] 写入简短 capability matrix 与版本/证据链接。
- [x] 结论只陈述已验证语义；未知项标记 `unsupported` 或待验证。

验收：D0 Python live evidence 足以确认当前上下文；AEL 完成无写入 live probe，或保留官方入口不足的可复现
证据并将其 API 语义固定为 `unsupported`。

当前证据：`mcp_servers.ads2025-help` 已确认公开 AEL `execute(string, context, local_scope)`、
`evaluate(string, context, local_scope)`、`check_syntax()`、`on_error()` 与 `geterror()`；Python API 文档确认
`ael.call` 可调用已加载 AEL function。安装源码与官方 `ex_calling_ael_and_python.py` 交叉核验一致。
固定 probe 部署于
`/home/userone/.local/share/ads-bridge/spikes/r0-01-475276a13a0d/live_raw_script_capability_probe.py`，目录
UID 1000/mode `0700`、文件 UID 1000/mode `0600`，SHA-256
`475276a13a0ddcbc91b93abb7b7cbbac2d0fef3766b9701c71d0cb7544ca9e0c`；本地运行、Ruff lint/format 与
strict mypy（忽略本机缺失的 Keysight 专有 import）通过。
Live probe 返回 ADS `ADS2025`、Python `3.12.2`，Python capture/exception、AEL named call、syntax check、
`execute()` 与 `evaluate()` 全部通过；AEL device 输出未进入 Python redirect。完整脱敏 JSON 见
[R0-01 live evidence](docs/r0-01-live-capability-evidence-2026-08-15.json)。

### R0-02：扩展 raw execution 协议与 ADS adapter

- [x] 从 D0 `script.execute` 扩展完整开发模式请求；保留 `language`、`source`、`deadline_ms`，按实际工作流
  决定是否增加显式 context selector。raw source 可以绕过 selector，因此不得把它描述为安全边界。
- [x] 固定 response schema：request identity、language、host execution state、stdout、stderr、
  result summary、exception type/message/traceback（可用时）及开始/结束时间。
- [x] 完善 Python adapter；AEL adapter 只使用 R0-01 已证明的官方入口，不让 AEL 阻塞 Python 路径。
- [x] 在既有 Qt queued GUI dispatch 中串行执行；不引入另一条后台执行线程或 shell。
- [x] 明确 source 和 response 的大小上限、UTF-8 规则、非法 language/payload、异常和
  `completion_unknown` 语义。

验收：离线协议/schema/异常测试通过；现有五个只读 operation 的行为不变。

离线证据（2026-08-15）：`ads-bridge-script-execution/2` 已固定 Python/AEL、输出/截断、digest、时间、异常与
`CmdOp` 语义；契约见 [R0 raw script 执行契约](docs/r0-raw-script-contract.zh-CN.md)。387 项 unit tests
（7 skipped）、M0 46、M1-00 12、strict mypy、scoped Ruff/format 与 `git diff --check` 全部通过。

### R0-03：本地 Python facade、CLI 与远程调用

- [x] 在现有 `AdsClient` 上提供清晰的 Python facade，而非要求调用方手写 RPC envelope。
- [x] 提供最小 CLI：从显式文件或 stdin 提交 Python/AEL source，并以稳定 JSON 输出结果。
- [x] 复用 M2 的 profile、SSH tunnel 和部署路径；不另建 HTTP 服务、daemon 或第二套传输协议。
- [x] 文档明确该模式可执行任意 ADS 内嵌代码、其适用范围和恢复方式。

验收：本地 Python 程序与 CLI 都能经已建立 tunnel 提交只读 Python smoke，结果可解析且错误可诊断。

当前离线/部署证据：`AdsClient`/`ForwardedAdsClient` 已提供 `execute_python()`、`execute_ael()` 与
`execute_script()`；CLI 已支持显式 UTF-8 file/stdin 并输出正式 JSON。隔离 release 已完整部署并验证，bundle SHA-256
为 `e390dc33ad7d39375b7d47b8aa7c52b5dc9f8138f15fc4ae6286a91ba43f4de5`（45 files）；固定 bootstrap 位于
`/home/userone/.local/share/ads-bridge/spikes/r0-03-1da40bc1df43/manual_attach_raw_script.py`，目录 UID 1000/mode
`0700`、文件 UID 1000/mode `0600`，文件 SHA-256 为
`1da40bc1df434b44121fee25923c848d6cc350ae619689520d53035a3a7d8d6e`。等待 clean ADS process attach 后执行
Python facade、CLI、AEL 与五个只读 operation 的真实 SSH smoke。

Live evidence（2026-08-15）：Python facade、正式 CLI 和 AEL 均经同一临时 SSH loopback forwarding 成功；Python
与 CLI source thread 均匹配 ADS GUI/Qt slot thread `140266280095168`；workspace 为
`/home/userone/Desktop/MyWorkspace_wrk`。`health`、`session.inspect`、`catalog.list`、
`schematic.inspect_active`、`schematic.inspect` 全部 completed/succeeded，forwarding 和 ControlMaster 已撤销。
完整 request/response digest 见 [R0-03 live evidence](docs/r0-03-live-smoke-evidence-2026-08-15.json)。

### R0-04：Python end-to-end live 闭环

- [x] 建立或确认一个专用 disposable ADS workspace 和可恢复副本。
- [x] 运行 Python 脚本：读取 session/active design，修改一个精确目标参数，保存，重新读取确认。
- [x] 重新启动或重新 attach ADS 后再次执行只读 Python 脚本，确认 endpoint 与 GUI dispatch 可恢复。
- [x] 记录 ADS 版本、脚本 digest、目标、结果和 workspace 恢复证据。

验收：脚本确实运行在当前 ADS GUI 进程上下文；修改只发生于 disposable workspace；save/re-read 一致；
失败不会被报告为成功。

当前 live evidence（2026-08-15）：专用 target 与 baseline 创建于
`/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1{,-baseline}_wrk`。最终脚本在 GUI thread
`140266280095168` 将 baseline 的 `R0Disposable_lib:ParameterMutation:schematic/R1.R=1 kOhm` 内存修改后，
以公开 `save_design_as()` 保存到 `ParameterMutationResult:schematic`，关闭/重开回读为 `2 kOhm`；原 baseline
cell 仍为 `1 kOhm`，baseline/backup digest 均为 `d060520e...e44de`，mutated workspace digest 为
`76636397...cdfb`，原 `MyWorkspace_wrk` 已恢复。四次前置/API 语义失败均返回正式 `SCRIPT_RUNTIME_ERROR`，且未误报
成功、未改变 verified baseline。完整证据见
[R0-04 live mutation evidence](docs/r0-04-live-mutation-evidence-2026-08-15.json)。

Restart recovery（2026-08-15）：ADS 完整重启后，以同一固化 bundle 重新 attach 到新 GUI thread
`140156055625152`；只读 Python facade、正式 CLI、AEL 与五个原始 operation 全部 completed/succeeded，workspace
保持 `/home/userone/Desktop/MyWorkspace_wrk`，所有临时 forwarding/ControlMaster 均已撤销。另录制一份真实
`script.execute` response fixture 并加入离线 round-trip 回归。完整 request/response digest 与 attach identity 已并入
[R0-04 live mutation evidence](docs/r0-04-live-mutation-evidence-2026-08-15.json)。

### R0-05：AEL end-to-end live 闭环

- [x] 以 R0-01 证实的入口运行 AEL 只读 context smoke。
- [x] 若官方 API 支持且语义明确，在 disposable workspace 运行一个最小 AEL 修改/保存/回读 smoke。
  本项按条件关闭：R0 已证明 AEL source 执行，但未建立足以授权第二条持久参数写路径的明确 AEL mutation fixture；
  Python disposable save/reopen 已覆盖当前 MVP 的持久写验收，不扩大 live 写范围。
- [x] 固定 AEL 输出、错误、超时和不支持情形的 response 映射。

验收：有真实 ADS AEL 成功证据，或有可复现的官方入口不足证据并稳定返回 `unsupported`；两种结果都
视为 R0-05 的有效闭环，后者不得阻塞 Python bridge 交付。

当前结论（2026-08-15）：AEL 经公开 `ael.call.check_syntax/execute(..., "CmdOp")` 在首次和 restart smoke 中均
成功；success result 固定为 `null`，AEL device 输出明确不可由 Python redirect 捕获。syntax/runtime/deadline/
非法 language 映射已由 daemon-free tests 固定，并写入
[R0 contract](docs/r0-raw-script-contract.zh-CN.md) 与
[live smoke runbook](docs/r0-live-smoke-runbook.zh-CN.md)。ADS2025 已存在公开入口，因此不启用入口缺失的
`unsupported` 替代分支；其他 ADS 版本属于未验证兼容范围并结构化失败，不模拟 Console。

### R0-06：MVP 文档、回归与交付判定

- [x] 提供 Python、AEL、CLI 与 SSH/profile 的最小使用示例。
- [x] 增加 daemon-free 单元测试、recorded response fixture 和一次 live smoke 操作手册。
- [x] 复核 M0–M3 的 health、session、catalog、schematic 读取仍可用。
- [x] 写明已验证 ADS 版本、已知限制、不能取消的长脚本和恢复方法。

验收：新维护者按文档能 attach、经 SSH 执行 Python；AEL 状态清晰；测试和 live evidence 均可追溯。

交付证据（2026-08-15）：最小复现、profile/SSH、Python/AEL/CLI、停止与恢复步骤见
[R0 live smoke runbook](docs/r0-live-smoke-runbook.zh-CN.md)；真实 ADS 2025 response 已录制为
`tests/fixtures/ads2025/r0_script_execute_live_response.json` 并通过严格 round-trip 测试。Restart live smoke 再次确认
health、session、catalog 与两个 schematic read operation 全部成功。最终门禁为：388 unit（7 skipped）、M0 46、
M1-00 12、strict mypy 88 files、Ruff/format 100 files，全部通过；`git diff --check` 在 endpoint cleanup 前复核。

Cleanup（2026-08-15）：用户在 ADS Console 调用正式 `stop_addon()`，返回 `running=false`、
`already_stopped=false`、`response_count=9`；随后独立只读 SSH 检查确认
`/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock` 不存在。本次 raw endpoint 与全部临时 SSH
forwarding/ControlMaster 均已撤销，R0 完成。

## 当前不进入主线的保留工作

下列代码、研究和旧计划均保留，但不应为 R0 修改正式 registry 或阻塞 R0：

- 原 M4 的 risk policy、typed 参数校验、preview、transaction/save boundary、reconciliation 与单参数
  handler：作为未来 R1 typed wrapper 的候选实现；不再要求先完成。
- 原 M4A：library/schematic/symbol/netlist typed authoring。
- 原 M4B：layout、technology、geometry 与 GDSII/OASIS interchange。
- 原 M5/M5A：netlist、`hpeesofsim`、dataset、sweep/corner/optimization/waveform。
- 原 M6：job、artifact、日志、取消、恢复和 fleet。
- 原 M7：X11 window、screenshot、modal recovery。
- 原 M8：身份审计、接口冻结、Agent skills、发布、自动 attach 和完整安全治理。

这些工作只有在 R0 可用、且有明确用户工作流需求时才重新排期。原任务编号、完整依赖、历史工作记录及
验收规则见归档计划；不要从该归档判断当前任务状态。

## 远期阶段（不阻塞 R0）

### R1：常用工作流的 typed wrapper

当 raw script 已稳定且某些脚本被反复使用时，才从原 M4/M4A 按需抽取：参数修改、library/cell/view、
schematic instance/pin/wire/net、symbol 与 netlist interchange。每个 wrapper 单独证明 ADS 语义，再增加
preview、目标校验、save/re-read、审计或恢复；不追求一次覆盖全部 Virtuoso 能力。

### R2：仿真、数据与长期任务

按需从原 M5/M5A/M6 抽取独立的 headless simulator、netlist staging、dataset/waveform、job/artifact 与
恢复能力。GUI Bridge 不承担长时间 headless job 生命周期；许可、并行度和 owned workdir 在启动真实 workload
前另行设计。

### R3：layout、GUI 恢复与产品化

在确有需求且 ADS 官方入口可验证时，从原 M4B/M7/M8 选择 layout/stream、窗口观察恢复、认证审计、
Agent skills、发布与可选自动 attach。多用户、无人值守或生产环境的 raw execution 必须在本阶段重新设计
安全模型，不由 R0 默认承担。

## 工作状态约定

- `- [ ]`：未完成、进行中或等待 live 环境；以“当前状态”说明为准。
- `- [x]`：验收已通过且有证据。
- `READY`：可开始；`BLOCKED`：必须记录解除条件；`DEFERRED`：不进入当前主线。
- 实现任务开始前先检查 `git status --short`，保留其他人的未提交改动；不用 restore/reset 覆盖既有工作。
- 每次 live mutation 只在 disposable workspace 中进行；结束时记录目标、脚本 digest、结果和恢复情况。
- 任务完成才更新 checkbox；代码写完但没有所需 live evidence 时保持未完成。
