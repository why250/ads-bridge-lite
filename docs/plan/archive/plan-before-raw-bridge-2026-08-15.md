# ads-bridge-lite 任务状态计划

> 本文件是跨对话、跨窗口协作的**唯一任务状态源**。所有任务 checkbox、当前/下一任务、活跃认领、依赖和阶段门只在这里维护。
> 分域文档只定义范围与验收，不得维护任务状态；冻结归档只用于追溯，不得作为当前状态依据。
> 最后更新：2026-08-13

## 接管时的最小阅读顺序

1. 完整读取本文件。
2. 完整读取“当前任务”链接的一个分域规格文档。
3. 仅在该规格明确引用时读取相关决策、风险、历史证据或参考对照。
4. `README.md` 仅在安装、迁移、公开 CLI/Python API、示例或用户文档任务中完整重读。
5. 历史归档默认不读；只有回归调查、证据审计或恢复旧环境时才按链接读取相关段落。

## 当前接力状态

| 字段 | 当前值 |
| --- | --- |
| 当前阶段 | M4：正式手工 attach 与第一个安全写闭环 |
| 当前任务 | M4-05：接入 ADS 2025 typed adapter、持久 reconciliation 与单参数 handler |
| 当前规格 | [M4 手工 attach 与第一个安全写闭环](docs/plan/m4-loader-and-safe-write.md) |
| 当前状态 | `IN PROGRESS`；M4-05 的离线 executor、ADS 2025 ordinary-scalar typed adapter、持久 reconciliation store 和未注册四字段 handler 已完成；正式 registry 仍只有五个只读 operation，尚未通过 disposable ADS live 写验收 |
| 下一任务 | 建立 M4-07 disposable workspace，固定一个服务端 V_DC/Vdc constraint 和恢复副本；再接入隔离 write registry，完成 modify/rollback/save/re-read/ADS restart 验收后才评估生产注册 |
| 阻塞 | 无离线阻塞；2026-08-13 最近两次 IC_Server SSH 在 TCP connect 阶段超时，M4-07 远端准备需网络恢复；此时仍禁止在 live ADS 用户设计上执行写入，也尚不需要用户操作 Console |
| 活跃认领 | M4-05/M4-07 主线集成；2026-08-13；并行实现已全部回收，`PLAN.md`/公共 API/README/正式 registry/部署/live ADS 继续由主线独占 |
| 可并行预备支线 | M4A-01、M4B-01 research 和 M5-01/02/06 foundation 已完成；M5-04/05/07/08 可继续，但不得启动未授权 licensed workload 或越过 production gate |
| 最近完成 | M4 typed adapter、persistent WAL/reconciliation、严格未注册 handler 和扩展失败矩阵；M5-02 隔离 boot environment 与 M5-06 recorded/owned dataset foundation |
| 最近验证 | unit 369/369（7 platform skip）、M0 46/46、M1-00 12/12；Ruff lint/format、strict mypy 85 source files、diff check 通过；正式 operation registry 未增加写操作 |

## 协作与状态协议

### 开始任务前

1. 按最小阅读顺序确认当前状态、依赖和规格。
2. 运行 `git status --short`；保留现有个人配置、删除项、`.gitignore`、`prompt/*` 和其他未归属改动。
3. 只选择第一个依赖已满足、未完成、未被认领的任务。
4. 先在“活跃认领”登记任务、窗口、时间和修改范围，再实现；一个窗口默认只认领一个任务。
5. 不使用 restore/reset 覆盖既有修改，不使用 `git add .`，不修改其他窗口声明的范围。

### 完成任务时

1. 运行任务规格定义的离线、静态和必要 live 验收。
2. 将简短证据或证据文档链接写入本文件的“最近工作记录”。
3. 只有验收通过才将 `- [ ]` 改为 `- [x]`；编码完成不等于任务完成。
4. 清除认领，更新当前/下一任务和阶段进度；失败保持未勾选并记录解除条件。

### 状态约定

| 表示 | 含义 |
| --- | --- |
| `- [ ]` | 未开始、进行中或阻塞；结合当前状态/认领判断 |
| `- [x]` | 验收通过，证据已记录 |
| `PLAN REVIEW` | 只允许评审或重构计划；用户确认前不得实现 |
| `IN PROGRESS` | 已在活跃认领登记并执行 |
| `BLOCKED` | 无法继续，必须写明原因和解除条件 |
| `READY` | 依赖已满足且可认领 |
| `DEFERRED` | 不进入当前依赖链，到指定阶段才评估 |

## 全局安全与行为不变量

- `PLAN.md` 是唯一任务状态源；分域规格不得出现任务 checkbox、活跃认领或“当前任务”副本。
- 生产 Bridge、loader、Automation Worker 和 Simulator Worker 永久不提供 raw Python/AEL、任意模块/路径导入或任意 shell。
- Agent 不控制生产 ADS Interactive Python Console，也不通过键鼠自动化向 Console 粘贴代码。
- 正式手工 attach 由用户在每个新 ADS 进程中执行一次固定、文档化 bootstrap；这不是远程 raw execution 通道。
- 新生产能力只能通过 typed、allowlisted、bounded、auditable、fail-closed operation 增加。
- GUI DE/UI 调用串行进入 ADS GUI thread；client timeout 不得宣称 running host task 已取消。
- RPC 只绑定 user-owned endpoint/loopback，远程统一经受验证 SSH/profile 通道。
- 设计 write/save/destructive 操作必须有明确 target、risk class、preview/precondition、save boundary、审计和恢复证据。
- 不在用户当前设计上做破坏性测试；live mutation 只使用 disposable、专用测试 workspace。
- M8-08 只能评估完全隔离的 break-glass 通道，允许 `NO-GO`，不得复用生产 endpoint、ADS 进程、身份、凭据或用户设计。
- ADS 行为以 ADS2025 Help RAG、ADS 2025 安装源码和隔离 live fixture 为证据；不得未经验证复制 Virtuoso 语义。

详细决策与风险：[决策、知识来源与风险](docs/plan/decisions-and-risks.md)。

## 活跃认领

| 任务 | 窗口/负责人 | 开始时间 | 修改范围 | 备注 |
| --- | --- | --- | --- | --- |
| M4-05/M4-07 | 主线 Codex | 2026-08-13 | 集成、`PLAN.md`/公共 API/README、disposable workspace、部署与 live ADS | 离线 adapter/WAL/handler 已完成；正式 registry 在 disposable live gate 通过前保持五个只读 operation |

## 阶段总览

- [x] F0：ADS 2025 可行性调查
- [x] M0：现有 ADS GUI 的只读 RPC 闭环
- [x] H0：M0 交接与新环境迁移准备
- [x] M1：协议、结果模型与本地 Bridge
- [x] M2：SSH tunnel、部署、profile 与生命周期
- [x] M3：session/workspace/schematic 结构化读取
- [ ] M4：正式手工 attach 与第一个安全写闭环
- [ ] M4A：ADS design authoring、library/symbol 与 netlist interchange
- [ ] M4B：ADS layout authoring 与 stream interchange
- [ ] M5：hpeesofsim、netlist 与 dataset 闭环
- [ ] M5A：ADS-native simulation plan、sweep/corner/optimization 与 waveform
- [ ] M6：artifact、日志、timeout、取消与作业恢复
- [ ] M7：X11 窗口观察、截图与模态框恢复
- [ ] M8：安全加固、CLI、Agent skills、文档与发布

最终能力边界和参考差距：[与 `virtuoso-bridge-lite` 的最终能力对照](docs/plan/reference-parity.md)。

### 当前交付策略

- 当前只承诺最近一个可运行闭环：先完成 M4-00 manual attach，再按顺序完成 M4 的单参数安全写。
- M4A..M8 的生产集成和阶段门保留为长期 backlog，不反向成为当前 Bridge 可用性的前置条件；但下节明确标为
  `RESEARCH`/`FOUNDATION` 的独立任务可在用户确认后并行认领。
- 未来阶段先实现一个可验收的最小 capability slice，再决定是否扩展；不为追求参考项目“大而全”而一次性实现整域。

### 主线门与可并行预备支线

- `MAINLINE`：当前唯一交付主线。M4 完成前，只有 M4 可以注册新的生产 handler、修改正式 operation registry，
  或在 disposable ADS workspace 中执行 GUI design mutation。
- `RESEARCH`：可提前查 Help/安装源码、建立 capability matrix、schema/fixture 设计和 `GO/NO-GO` 证据；不得注册
  handler、写设计、保存设计或把研究结论宣称为已支持能力。
- `FOUNDATION`：可提前实现与 ADS GUI design mutation 解耦的 typed 模型、安装/环境解析、owned workdir、headless runner、
  结果解析和 recorded-fixture 测试。IC_Server smoke 只能使用显式 owned 临时/测试目录和合成或版本化输入，不接触用户设计。
- 某个 `RESEARCH`/`FOUNDATION` task 可按自身验收提前勾选，但不会自动勾选其阶段，也不会解除 production gate。
  production handler/integration、真实 design/layout 写入和各 `G*` gate 仍按主线依赖串行推进。
- 并行 agent 必须分别登记不重叠文件/任务所有权；`PLAN.md`、公共 API、README、正式 registry、部署和 live ADS
  始终由主线独占集成。ADS 单进程加载、licensed headless smoke 和所有 live mutation 仍串行执行。

## 任务状态账本

### 已完成：F0、M0、H0

详细证据：[M0–M3 已完成阶段摘要](docs/plan/completed-m0-m3.md)。

- [x] F0-01：分析参考项目的执行、传输、产物和知识面
- [x] F0-02：通过 Virtuoso/ADS Help 建立能力映射
- [x] F0-03：只读探测 ADS GUI、Python、仿真器、dataset 和 X11
- [x] F0-04：形成架构、接口、风险和 M0 验收建议
- [x] M0-01：冻结 M0 请求/响应与安全边界
- [x] M0-02：实现最小 ADS Python Addon server
- [x] M0-03：实现并隔离 `MainThreadDispatcher`
- [x] M0-04：实现最小客户端和临时 SSH tunnel
- [x] M0-05：完成 `health`/`capabilities` live test
- [x] M0-06：完成 session 与 active schematic 只读检查
- [x] M0-07：验证错误、deadline、串行和 clean shutdown
- [x] M0-08：记录 M0 结论并决定生产 dispatcher 路径
- [x] G0-01：ADS GUI 返回结构化 health
- [x] G0-02：只读读取 workspace/window/schematic 摘要
- [x] G0-03：listener 仅绑定 loopback
- [x] G0-04：错误、deadline、串行、stop/restart 有证据
- [x] G0-05：确认没有修改设计和数据文件
- [x] H0-01：建立仓库入口和阅读顺序
- [x] H0-02：建立 M0→M1 任务交接
- [x] H0-03：建立新电脑/服务器迁移和配置清单
- [x] H0-04：验收交接包
- [x] H0-05：冻结 Git 基线并完成新环境联合验收
- [x] GH0-01：交接、环境、配置和恢复步骤形成版本化文档
- [x] GH0-02：交接包通过回归、链接和秘密检查
- [x] GH0-03：维护者接受现存 Git/个人配置为可恢复基线
- [x] GH0-04：新 ADS 服务器通过迁移手册 D-01..D-09

### 已完成：M1、M2、M3

- [x] M1-00：验证 Qt event-loop IPC 与 queued GUI slot
- [x] M1-01：建立正式包、测试目录和开发配置
- [x] M1-02：实现 protocol、request ID、registry 和 schema
- [x] M1-03：实现统一结果、报告和错误分类
- [x] M1-04：生产化 Addon lifecycle 与 dispatcher
- [x] M1-05：实现 `AdsClient.local()`
- [x] M1-06：实现 payload、deadline、队列和并发上限
- [x] M1-07：覆盖协议、异常、timeout 和重复请求
- [x] M1-08：提供 `ads-bridge local status`
- [x] G1-01：daemon-free tests 覆盖核心协议和状态机
- [x] G1-02：真实 ADS local smoke 可重复通过
- [x] G1-03：导入包无网络、进程和文件写入副作用
- [x] M2-01：实现配置发现、环境变量和大小写敏感 profile
- [x] M2-02：实现 SSH runner、jump host 和 ControlMaster
- [x] M2-03：实现隔离部署与远端 client/profile 目录
- [x] M2-04：实现 local forwarding 和端口冲突处理
- [x] M2-05：实现私有 state、stale 与远端身份校验
- [x] M2-06：实现 lifecycle CLI
- [x] M2-07：验证失败、断线和 stale state
- [x] M2-08：记录并验证 IC_Server 文件传输策略
- [x] G2-01：新本地进程可复用现有 tunnel/state
- [x] G2-02：多 profile 的目录、端口和身份隔离
- [x] G2-03：daemon/RPC 永不暴露到非 loopback
- [x] M3-01：实现 session/window/workspace snapshot schema
- [x] M3-02：实现 library/cell/view catalog 与精确引用
- [x] M3-03：实现 schematic instances/nets/pins/parameters reader
- [x] M3-04：实现 target 解析和歧义拒绝
- [x] M3-05：实现过滤、分页、大小上限和摘要
- [x] M3-06：实现稳定 JSON CLI 和 Python facade
- [x] M3-07：建立真实 ADS fixture 与 parser tests
- [x] G3-01：重复读取和正式 CLI 结果稳定可比较
- [x] G3-02：结构化读取不依赖 GUI 视觉状态
- [x] G3-03：不明确/不存在目标 fail closed 并返回有界候选

### M4：正式手工 attach 与第一个安全写闭环

规格：[M4 手工 attach 与安全写](docs/plan/m4-loader-and-safe-write.md)。前置：M3/G3 已完成。

- [x] M4-00：正式化每个 ADS 进程一次的手工 Console attach
  - [x] M4-00A：完成 Addon autoload/lifecycle 与 threat-model 调查，证据保留供未来可选增强
  - [x] M4-00B：完成 loader trust-root/install/check 离线实现，保留但移出当前生产 gate
  - [x] M4-00C：完成 activate/status/rollback 离线实现，保留但移出当前生产 gate
  - [x] M4-00D：固定幂等 manual bootstrap，精确停用未验收自动注册，并完成 clean start、manual attach、health/M3 read smoke 与退出后再 attach 验收
- [x] M4-01：定义风险分类和 policy hook
- [x] M4-02：实现参数类型、单位、范围和目标校验
- [x] M4-03：实现显式 transaction/save boundary
- [x] M4-04：实现 dry-run/change preview
- [ ] M4-05：实现单参数 modify/save/re-read
- [ ] M4-06：验证失败不保存并记录 undo/rollback 边界
- [ ] M4-07：建立专用 mutation 测试 workspace
- [x] G4-00：ADS 不再触发未验收自动 loader；每个新进程执行一次固定 bootstrap 后 endpoint/health/M3 read smoke 稳定，raw execution 关闭
- [ ] G4-01：只修改精确目标和白名单字段
- [ ] G4-02：保存后回读一致，失败不误报成功
- [ ] G4-03：产物与变更可审计、可恢复

### M4A：logical design authoring

规格：[M4A design authoring](docs/plan/m4a-design-authoring.md)。production 前置：M4/G4 全部通过；M4A-01 是
`RESEARCH`，可提前只读完成，不解锁 M4A-02..07 或 G4A。

- [x] M4A-01：锁定 library/schematic/symbol/netlist capability matrix — `RESEARCH` 证据已固化，不解锁 production
- [ ] M4A-02：实现 library/cell/view/category/technology typed lifecycle
- [ ] M4A-03：实现 schematic instance/pin/wire/net/label/parameter authoring
- [ ] M4A-04：实现 batch change set、preview、CAS 与 save boundary
- [ ] M4A-05：实现 symbol schema、编辑和 schematic→symbol
- [ ] M4A-06：实现 schematic netlist import/export facade
- [ ] M4A-07：建立 authoring golden workspace 与 round-trip fixtures
- [ ] G4A-01：所有 authoring 接口 typed/allowlisted，raw/Console/隐式 selection 关闭
- [ ] G4A-02：dry-run、执行、重放与冲突/timeout/partial 语义稳定
- [ ] G4A-03：create/modify/save/reopen 一致，destructive 操作可预览/恢复
- [ ] G4A-04：声明能力均有 fixture/live 证据，未支持项明确 NO-GO

### M4B：layout authoring 与 stream interchange

规格：[M4B layout 与 stream](docs/plan/m4b-layout-and-stream.md)。production 前置：M4A/G4A 全部通过；M4B-01 是
`RESEARCH`，可提前只读完成，不解锁 M4B-02..06 或 G4B。

- [x] M4B-01：调查 layout/db/technology/connectivity/stream capability — `RESEARCH` 证据已固化，不解锁 production
- [ ] M4B-02：实现有界 hierarchy/geometry/layer/net layout reader
- [ ] M4B-03：实现 technology-aware typed geometry mutation
- [ ] M4B-04：实现 layout preview、CAS、save/re-read 与 preflight
- [ ] M4B-05：实现 ADS 支持格式的 stream import/export job
- [ ] M4B-06：建立层级 layout golden round-trip fixture
- [ ] G4B-01：layout schema 的单位、层级和 identity 稳定
- [ ] G4B-02：非法/stale mutation 在保存前失败
- [ ] G4B-03：stream 日志/digest/identity/round-trip 一致且失败不覆盖
- [ ] G4B-04：证据不足能力显式 unsupported/NO-GO，不用 raw execution 补洞

### M5/M5A：仿真计划、执行与数据

规格：[M5/M5A 仿真与数据](docs/plan/m5-simulation-and-data.md)。design→netlist production integration、M5-03/09、
全部 G5 和 M5A 的前置仍为 M4B/G4B 全部通过。M5-01/02 与 M5-04..08 可先在 `FOUNDATION` 范围实现；提前完成
不代表 design-driven simulation 闭环可用。M5-04/05 的提前 smoke 只接受 owned workdir 中的合成或版本化 netlist，
M5-06/07 只接受 recorded/owned dataset，M5-08 不启动未获授权的 license workload。

- [x] M5-01：实现 ADS install/runtime resolver — `FOUNDATION`，不解锁 design-driven simulation
- [x] M5-02：实现每次 SSH 命令的 ADS boot environment — `FOUNDATION`，不解锁或执行 licensed workload
- [ ] M5-03：实现 netlist generation/staging 与 include/PDK 校验
- [ ] M5-04：实现唯一 owned workdir 的 `hpeesofsim` runner — `FOUNDATION`，前置 M5-01/02
- [ ] M5-05：解析 return code、输出、正式日志和 terminal failure — `FOUNDATION`，前置 M5-04
- [x] M5-06：实现 dataset reader 与 DataFrame/summary schema — `FOUNDATION` recorded/owned fixture，不代表 ADS backend 已接入
- [ ] M5-07：实现 `ds_export`/`dsdump` 降级和 CSV — `FOUNDATION`，前置 M5-06
- [ ] M5-08：实现 license health、并行上限和资源元数据 — `FOUNDATION`，前置 M5-01/02
- [ ] M5-09：建立 design→netlist→job→dataset provenance
- [ ] G5-01：同一 netlist 可重复产生可验证 dataset
- [ ] G5-02：旧产物不会令错误仿真误报成功
- [ ] G5-03：GUI Bridge 不参与 headless job lifecycle
- [ ] G5-04：netlist/job/log/dataset 可双向追溯
- [ ] M5A-01：建立 ADS controller/analysis/sweep/corner/optimization schema
- [ ] M5A-02：实现显式 target simulation-plan inspect/snapshot
- [ ] M5A-03：实现 plan validate/dry-run/materialize
- [ ] M5A-04：实现 sweep/corner batch orchestration
- [ ] M5A-05：实现 typed optimization/checkpoint/resume
- [ ] M5A-06：实现 axis/unit/complex/multidimensional waveform schema 与 metric
- [ ] M5A-07：实现有界 waveform/table export 和大数据策略
- [ ] M5A-08：建立 simulation/optimization golden workflows
- [ ] G5A-01：plan round-trip 可重复，unsupported 不静默丢失
- [ ] G5A-02：子任务独立可追溯且 cancel/resume 不混旧结果
- [ ] G5A-03：waveform 语义保真且大数据有硬上限
- [ ] G5A-04：design→plan→netlist→simulation→metric/export live 可复现

### M6：jobs、artifacts 与 fleet

规格：[M6 jobs 与 artifacts](docs/plan/m6-jobs-and-artifacts.md)。前置：M5A/G5A 全部通过。

- [ ] M6-01：实现 owned remote workdir 和 retention
- [ ] M6-02：实现 staging、digest、输出验证和原子发布
- [ ] M6-03：实现完整 job 状态机
- [ ] M6-04：实现 job status、log tail 和 artifact manifest
- [ ] M6-05：验证 graceful/forced cancel 边界
- [ ] M6-06：定义 GUI timeout/completion-unknown 语义
- [ ] M6-07：实现失败保留、成功清理和 stale recovery
- [ ] M6-08：实现安全 artifact upload/download/list/verify facade
- [ ] M6-09：实现可过滤 snapshot bundle
- [ ] M6-10：实现 raw/sanitized artifact policy 与 redactor
- [ ] M6-11：实现跨 profile/server fleet scheduler
- [ ] M6-12：贯通 request/job/subtask/artifact/audit trace
- [ ] G6-01：失败不覆盖上一次成功产物
- [ ] G6-02：清理只作用于 owned 目录
- [ ] G6-03：客户端重启后仍可判定 job 状态
- [ ] G6-04：transfer/snapshot digest、角色和 provenance 可验证
- [ ] G6-05：fleet 遵守环境/license/resource 约束并可恢复
- [ ] G6-06：结果可追溯且不泄漏 secret

### M7/M8：观察恢复、产品化与发布

规格：[M7/M8 产品化](docs/plan/m7-m8-productization.md)。前置：M6/G6 全部通过。

- [ ] M7-01：适配 ADS/X11 window discovery
- [ ] M7-02：实现 `windows --json` 和明确 window ID
- [ ] M7-03：验证 ADS/PySide2 或 X11 screenshot
- [ ] M7-04：实现显式 `dismiss-window ID --action ...`
- [ ] M7-05：建立模态框安全动作策略
- [ ] M7-06：默认只观察；auto-dismiss 显式启用并审计
- [ ] G7-01：主 RPC 阻塞时仍能列出窗口
- [ ] G7-02：只操作用户指定 window ID/action
- [ ] G7-03：截图和恢复不依赖未声明系统包
- [ ] M8-01：实现身份、审计、脱敏和安全默认值
- [ ] M8-02：完成 capability/version compatibility matrix
- [ ] M8-03：冻结 CLI、Python API 和 JSON schema
- [ ] M8-04：补齐 examples、故障排查、安装和升级文档
- [ ] M8-05：创建公共 Agent skill 安全/read-first 基础
- [ ] M8-06：建立 daemon-free、recorded fixture 和 live smoke suites
- [ ] M8-07：完成版本、license、打包和发布检查
- [ ] M8-08：评估隔离 break-glass Python/AEL 并形成 GO/NO-GO — `DEFERRED`
- [ ] M8-09：拆分 design/simulator/netlist-data/optimizer 分域 skills
- [ ] M8-10：实现内置 docs/API finder 与 capability catalog
- [ ] M8-11：建立端到端 golden examples 与 prompt templates
- [ ] M8-12：实现本地 client/tunnel 登录自启与重连
- [ ] M8-13：建立公开 capability/compatibility/coverage manifest
- [ ] M8-14：形成 Visio/digital import/Verilog-A/viewer 等 optional GO/NO-GO 矩阵
- [ ] M8-15：重新评估可选 ADS Addon autostart、verified activation、原子升级/rollback 与启动诊断 — `DEFERRED`
- [ ] G8-01：新环境从零安装并通过 smoke
- [ ] G8-02：Agent 默认 inspect/preview 后修改，危险动作不隐式执行
- [ ] G8-03：公开接口有稳定 schema、示例和失败语义
- [ ] G8-04：生产 raw execution 永久关闭；M8-08 不污染生产边界
- [ ] G8-05：登录/断线可恢复；ADS restart 后正式手工 attach 可重复，自动 Addon 仅在 M8-15 GO 时另行验收
- [ ] G8-06：分域 skills、finder 和 golden workflows 可引导到可验证结果
- [ ] G8-07：参考能力每项都有证据、受限说明或 NO-GO
- [ ] G8-08：design/layout/simulation/artifact-fleet 新环境工作流可复现

## 最近工作记录

详细历史索引：[2026-08 工作记录](docs/plan/worklog-2026-08.md)；完整冻结证据：
[拆分前完整计划快照](docs/plan/archive/full-plan-snapshot-2026-08-09.md)。

### 2026-08-13 — M4-02/03/04 完成，M4-05 离线执行与 M4-06 失败矩阵通过

- M4-02 独立审计 remediation 已完成：约束绑定精确 view/instance master/instance/parameter identity，超大
  Decimal 指数、合法空文本以及公开 state/change 可信构造均 fail closed 并有回归。当前 CAS 按归一化语义比较；
  `1000 mV` 与 `1 V` 等价时暂不绑定 ADS 原始属性文本，raw lexeme CAS 明确延期为非阻塞 hardening。
- M4-03 固定 transaction open/commit、mutation/update/save/re-read 的 started/returned 边界与
  `succeeded/failed_no_change/partial/completion_unknown`；始终 `atomic=false`，save 失败或未知不能被进程内
  rollback 清成 no-change。M4-04 preview 绑定 server-owned constraint/policy digest、精确 target、current/proposed、
  risk/preconditions/save impact/CAS，并明确 `authorizes_execution=false`。
- M4-05 离线 executor 使用 fresh read 重建真实 preview digest，再串行执行 transaction→mutation→update→commit→
  save return→independent re-read；不信任 public preview、不自动重试。transaction open 状态不明或 mutation started
  后的 partial/unknown 锁定精确 target；fresh read/preview unknown 尚未开始副作用，不错误锁定。
- M4-06 新增离线失败矩阵，覆盖 invalid target/type/unit/range/CAS/preview，以及 mutation/update/commit/save/re-read
  的 returned failure、completion unknown、unexpected exception、re-read mismatch 和二次请求锁止。完整 unit 294/294、
  M0 46/46、M1-00 12/12、Ruff lint/format、strict mypy 73 source files 与 diff check 通过。正式 manual registry 仍只有
  五个只读 operation；真实 ADS adapter、持久 reconciliation、handler、disposable workspace 与 live 验收尚未完成。

### 2026-08-13 — 将串行阶段依赖改为主线门与可并行预备支线

- 用户确认 M4 继续作为唯一安全交付主线，同时允许提前开展 M4A/M4B 只读能力研究和 M5 headless foundation。
- M4A-01/M4B-01 标为 `RESEARCH`：只允许 Help/安装源码调查、capability matrix、schema/fixture 和 GO/NO-GO，
  不注册 handler、不写或保存设计。M5-01/02、M5-04..08 标为有明确 owned-input 边界的 `FOUNDATION`；M5-03/09、
  design-driven integration、全部 G5 和 M5A 仍等待 M4B/G4B。
- 提前完成的 task 可以单独勾选，但不会提前勾选阶段或解除 production gate；`PLAN.md`/公共 API/正式 registry/部署/
  live ADS 仍由主线独占，ADS GUI mutation 和 licensed headless smoke 仍串行。

### 2026-08-13 — M4A-01/M4B-01 research 与 M5-01 foundation 完成

- ADS 2025 logical/layout 只读能力矩阵已固化在
  [ADS 2025 authoring capability matrix](docs/ads2025-authoring-capability-matrix.md)：library/schematic/manual-symbol 与
  structured layout/typed geometry 有 public GO 子集；LCV rename、category、netlist import、public DRC 与 OASIS 暂 NO-GO；
  GDS 仅保留固定 typed wrapper 的受限研究方向，生产通用 AEL 仍禁止。两项 research 已勾选，但不解锁 M4A/M4B production。
- M5-01 新增纯离线 ADS 2025 runtime resolver，只接受显式 absolute/canonical/non-symlink install root，按固定布局验证
  regular executable `hpeesofsim`、bundled Python、`ds_export`/`dsdump`、boot scripts 与有界 semver evidence；不执行脚本、
  不加载环境、不检查或占用 license、不网络/写文件。IC_Server 只读实证路径存在且 `bin/semver.txt=2025.0.0`；
  定向 unit 12/12，Windows 无 symlink privilege 的 2 项按平台 skip，Ruff/format/strict mypy 通过。

### 2026-08-13 — M4-05 离线接入收敛，M5-02/M5-06 foundation 完成

- M4-05 新增 ADS 2025 ordinary-scalar typed adapter，只使用 public `de.db.Transaction`、`db.Param.value`、
  `Design.save_design()` 和 bounded schematic reader；默认 setter 后精确回读，typed callback 只能服务端固定注入。
  新增严格四字段 handler factory，但未加入正式 registry、manual attach 或 client，当前 endpoint 仍只有五个只读 operation。
- reconciliation 改为持久 WAL：Linux stable lock inode/`flock`、request ID 与完整写意图 SHA-256、generation journal、
  owner/mode/link/symlink/device/inode 检查和 atomic replace/fsync。扩展失败矩阵覆盖 reserve/finalize、rollback failed/unknown、
  rollback 后旧值 read failure/unknown/mismatch；所有失败均不误报 success。
- M5-02 foundation 固定 `env -i`、无 profile shell、供应商脚本 identity/digest、空 0700 HOME/cwd、environment allowlist
  和 license secret 脱敏，只提取环境而不运行 workload。M5-06 foundation 实现 recorded/owned dataset reader，保留 axis/unit/
  shape/complex 与完整源 summary；未接入 ADS dataset backend、pandas 或 fallback 工具。
- 完整 unit 369/369（7 项平台 skip）、M0 46/46、M1-00 12/12、Ruff lint/format、strict mypy 85 source files、
  diff check 通过。M4-05 仍未勾选：必须先建 M4-07 disposable workspace，再完成真实 setter/rollback/save/re-read/
  ADS restart 验收。最近两次 IC_Server SSH 在 TCP connect 阶段超时，远端未执行命令或产生改动。

### 2026-08-13 — M4-02 完成，以隔离子 agent 并行推进 M4-03

- 新增纯离线 `ParameterValidator`：每个 `ParameterConstraint` 必须绑定精确 schematic view、instance 和 parameter，
  显式声明 writable、boolean/integer/decimal/enum/text 类型、单位换算、范围/枚举或文本上限；不猜测 ADS/PDK
  的通用单位或可写性。
- snapshot 当前值与完整 constraint 共同生成 SHA-256 fingerprint；proposal 必须携带匹配 CAS。target、当前值、
  单位表、范围或 writable 变化都会 fail closed。数值使用有界 Decimal 精确换算，拒绝 float、非有限值、超长整数/
  指数和静默精度舍入。
- 公开 `ads-bridge-parameter-state/1` 与 `ads-bridge-validated-parameter-change/1` 结果只证明离线 precondition，
  不调用 handler、不修改 ADS 内存设计、不 update/save；具体 constraint 仍须由后续 ADS/PDK fixture 证实。
- 完整 unit 249/249、M0 46/46、M1-00 12/12、Ruff lint/format 77 files、strict mypy 66 files 与
  diff check 通过。M4-02 已勾选；M4-03 采用独占文件实现 agent + 只读语义/安全审查并行，`PLAN.md` 仍由主线独占。

### 2026-08-13 — M4-01 完成，推进 M4-02

- 新增独立于传输 `RiskLevel(read/write/run)` 的设计风险模型 `read/modify/replace/destructive`，以及不可变、
  default-deny 的 `DesignPolicyHook`。每个规则固定 exact operation、target kind、preconditions、preview/save/
  confirmation 和 audit fields；未知 operation、risk/target 不匹配或任一可信证据缺失均在 handler 前返回版本化 deny。
- mutation 规则构造时强制 exact target、existence、current fingerprint、preview 和显式 save boundary；replace/destructive
  额外强制已验证且可审计的 confirmation。请求中的裸布尔值不直接作为可信证据。
- `DEFAULT_DESIGN_POLICY` 预置后续 `schematic.parameter.set` 的 modify 契约，但能力投影只公开调用方实际注册的
  operation；当前正式 manual registry 因此仍精确只有五个只读 operation，不开放写入。
- 公开 API、README 和 package boundary 已更新。完整 unit 242/242、M0 46/46、M1-00 12/12、Ruff lint/format
  75 files、strict mypy 64 files 与 diff check 通过；M4-01 已勾选，当前转入纯离线 M4-02。

### 2026-08-12 — M4-00D/G4-00/M4-00 完成，推进 M4-01

- 第三 ADS 进程执行同一固定 bootstrap 返回 `already_running=false`；旧 stale inode 1086680902 在没有人工预删的
  情况下，经正式排他锁、私有目录/owner/mode/link/device/inode 和无 listener 验证后被替换为新 inode
  1618128177，目录 identity 1086680898 保持不变，证明真实 safe-recovery 路径通过。
- 正式 health 为 PID 48917、UID 1000、instance `814d6436-876d-447b-833b-d7262b435a24`、ready，GUI
  slot/thread 均为 140104245079488。session/catalog/schematic 各重复稳定；显式 schematic 在当前窗口为
  `MAIN_WINDOW` 时仍精确读取 14 instances / 5 nets / 14 pins / 322 parameters，catalog/schematic 摘要与前一进程一致。
- recovery 后再次独立回读七个 workspace 文件 SHA-256，仍与冻结 fixture 逐项一致；没有修改、update 或保存设计。
  自动 Addon 保持停用，manual registry 仍精确只有五个只读 operation，生产 raw Python/AEL/shell 关闭。
- 最终本地 unit 234/234、Ruff lint/format 73 files、strict mypy 62 files 通过。M4-00D、G4-00 和 M4-00
  已勾选，旧认领已清除；当前转入纯离线 M4-01 policy 契约，不要求 Console 操作。

### 2026-08-12 — 第二进程正式 read gate 通过，等待退出清理

- 用户在第二个新 ADS 进程中打开固定测试 schematic `MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic`；无需重复
  bootstrap。正式 session、catalog 和显式 schematic 各重复两次且结果稳定，canonical data SHA-256 分别为
  `989809e1321d429920a1d21f6a8ac0622a331f9dcb3976ae279764cc9ce039ee`、
  `ede14e048fa011ef3b752bd2376a080d6ea9183648e44a4c09e52996c1a22943` 与
  `96513cdfd01f42318020a413270123d4c7ff5e84262c5821fd5f7f86a1dc8324`；schematic 精确目标及
  14 instances / 5 nets / 14 pins / 322 parameters 均符合 fixture。
- 正式 `local status` 精确返回 ADS PID 47745、UID 1000、server instance
  `a8f51daf-57a4-4d5b-b4e2-850e4d575d5b`、`ready`、workspace 和相同 GUI slot/thread。socket 目录为
  userone/0700/device 64770/inode 1086680898；endpoint 为 userone/0600/link=1/device 64770/inode 1086680902。
- read smoke 后经独立 SSH `sha256sum` 回读，七个 workspace 文件仍与 M3 冻结 fixture 逐项一致，未修改、update
  或保存设计。M4-00D/G4-00 暂不勾选；仅剩用户正常退出 ADS/Data Display 后验证 PID、listener 和 socket 节点消失。

### 2026-08-12 — 第二进程退出关闭服务，但 ADS 宿主跳过进程内节点清理

- 用户从 GUI 正常退出 ADS/Data Display 后，PID 47745 已消失，`ss` 无 listener，正式 `local status` 返回
  `ENDPOINT_UNAVAILABLE`，且未发现 ADS/Data Display 或 endpoint 占用进程；Bridge 已停止服务、内核已释放锁。
- ADS 2025 再次没有执行 Qt `aboutToQuit` 或 Python `atexit` cleanup，因而私有目录仍为
  userone/0700/device 64770/inode 1086680898，旧 endpoint 仍为 userone/0600/link=1/device 64770/inode
  1086680902。未按路径名、连接失败或 PID 消失直接删除该节点。
- 这命中正式契约中“宿主跳过 Qt/Python cleanup”的 fallback，而不是 live listener 或数据泄露；不再叠加无法由
  该宿主保证执行的退出钩子。M4-00D/G4-00 保持未勾选，最后 gate 改为在下一新 ADS 进程由同一固定 bootstrap
  持排他锁、重验精确 identity 和无 listener 后自动恢复该 stale inode，并重新通过 health/M3 read。

### 2026-08-12 — manual endpoint 安全 stale recovery 已部署，等待第二进程 live gate

- 首个正式 manual attach ADS PID 33579 正常退出后，进程与 listener 均消失但 owner `userone`、0600、单链接、
  device 64770 / inode 1618128177 的 Unix socket 节点残留；因此暂停第二次启动，没有按路径名或仅凭连接失败盲删。
- endpoint 现在锁定 owner mode-0700 socket 目录；只有获得非阻塞排他 `flock`，并验证目录 identity、socket
  owner/mode/link/device/inode 且连接明确返回无 listener，才精确恢复 stale 节点。正常 `stop`、Qt `aboutToQuit` 与
  Python `atexit` 均只删除本进程最初绑定的同一 socket identity；live listener、held lock、replacement inode 和未知类型
  全部 fail closed。
- 正式 `DeploymentManager` 发布 33-file `manual-readonly` release
  `1a4dea4c4515ab93aa4ef9906d2002dd01046f2a61212ad1092e6865bc572885`；ADS Python 3.12 在真实 POSIX 临时目录
  的 recovery probe 6/6、loader probe 42/42、activation probe 17/17 通过。自动 Addon XML 保持 `Enabled="0"`，SHA-256
  仍为 `2aa4fff233c389af0f3bb95b86563eabf3b21e0efa082c31c00c039b5e8828a6`。
- 固定 `/home/userone/.local/share/ads-bridge/manual/bootstrap.py` 已校验后原子切换到新 release；回读 owner 0600、
  link=1、1069 bytes，SHA-256 `211f86ab33a6aed7126c461b44157c4d344aff4aeff11bf55d775d2a2ba41150`。
  在 ADS/Data Display 保持停止、目录 device/inode 64770/1086680898 与 socket identity 均未变时，一次性固定恢复脚本
  精确删除旧 inode 1618128177，独立复验 socket 目录为空；该节点不含设计、配置或 release，删除不可恢复。
- 本地 unit 234/234；M0 的一次 Windows loopback `10053` 偶发中止随后单项通过且完整 M0 连续两次 46/46；
  M1-00 12/12、当前范围 Ruff/format 72 files、strict mypy 62 files、bootstrap AST 8/8 与 diff check 通过。
  M4-00D/G4-00 保持未勾选；下一步由用户启动第二个 ADS 进程并执行同一固定 bootstrap，agent 再完成新
  PID/instance、health/M3 read、七文件不变及退出后节点消失验收。

### 2026-08-12 — manual attach/精确停用离线门通过，等待 clean-start live gate

- 新增公开 `manual_attach_readonly()`：只注册 health、session、catalog、schematic 五个只读 operation；同一进程同一路径
  重复执行幂等，未知既有 endpoint 拒绝接管，失败不发布 session 状态。固定 Console bootstrap 还会校验已加载 package
  必须来自指定内容寻址 release，避免复用其他缓存模块。
- 新增正式 `runtime disable`：要求 ADS/Data Display 均停止，完整验证固定 loader、activation、release 与 canonical XML，
  再以可恢复精确替换把 `Enabled="1"` 改为 `Enabled="0"`；已停用幂等，未知/并发内容 fail closed。
- 正式 `manual-readonly` release 为 `43dcb416f6a7fb95e1c941d9071c0ffecd60e49d0309ef4cb34f9566231fb64e`，
  33 files；最终 bootstrap 为 owner 0600/link=1/1069 bytes，SHA-256
  `5fa9b2fbe6cea9225f9e92073f79711dddee81e679ac3f4b674ebda4290ac026`。
- ADS bundled Python 3.12 的 loader/install/disable/corruption/migration probe 42/42；v2 probe 位于
  `/home/userone/.local/share/ads-bridge/spikes/m4-00-manual-disable-v2-20260812-2231/`，SHA-256
  `9a7e4fa808346623e8b7f131f9d240d29fba4d8e2314048d43b36d3de10d52b0`。本地 unit 229/229、M0 46/46、
  M1-00 12/12、Ruff 65 files 与 strict mypy 32 source files 通过，bootstrap AST 8/8。
- stopped-ADS checkpoint 中，正式 `runtime disable` 与随后独立 `runtime check` 均返回 `state=disabled`；XML 保持原
  Name/FilePath，仅变为 `Enabled="0"`，owner 0600/link=1/247 bytes，SHA-256
  `2aa4fff233c389af0f3bb95b86563eabf3b21e0efa082c31c00c039b5e8828a6`，无 replacement/backup；manual socket 为空。
- M3 同一测试 workspace 七个关键文件的 fresh-start 前摘要与既有 fixture 完全一致。M4-00D/G4-00 尚未勾选；下一步
  必须由用户 clean start ADS、确认无 loader 错误并执行固定 Console bootstrap，随后完成 read smoke、幂等重复 attach、
  正常退出后再次启动/attach。

### 2026-08-12 — 首个 clean-start 进程 attach/read/幂等 gate 通过

- 自动 Addon 停用后的首次 ADS clean start 未再出现 loader 错误；用户执行正式固定 bootstrap 后返回
  `already_running=false`，ADS PID 33579，GUI/Qt thread 一致，operation set 精确为 health、session、catalog 与两个
  schematic read 入口。
- endpoint 父目录/socket 为 userone 0700/0600；health 为 ready 且 PID/UID/version/workspace 正确。session、catalog、
  schematic 各独立重复两次，data 分别稳定为 `989809e1…`、`78d8105d…`、`96513cdf…`；schematic 为
  14 instances / 5 nets / 14 pins / 322 parameters。七个 workspace 文件摘要与 attach 前及 M3 fixture 逐项一致。
- 用户在同一 Console 再执行相同 bootstrap，返回 `already_running=true`。前后 socket inode `1618128177`、server instance
  `76f22641-d451-4118-ac09-0d868d295ebe`、started_at、PID 和 socket identity 全部保持，health 继续在原 GUI thread
  成功执行，证明未替换 endpoint/runtime/handlers。
- M4-00D/G4-00 仍未勾选；剩余唯一 live gate 是正常退出后 endpoint 消失，并在第二个新 ADS 进程再次执行相同
  bootstrap 后恢复 health/M3 read 服务。

### 2026-08-10 — 手工 Console attach 成为正式基线，自动 Addon 降为可选增强

- 用户确认当前优先“先跑通”而非同时完成自动启动、verified activation、原子升级与恢复；每个新 ADS 进程由用户执行一次
  固定 bootstrap，endpoint ready 后 agent 继续通过 SSH/CLI 使用 allowlisted Bridge。
- M4-00D/G4-00 改为验收幂等 manual bootstrap、fresh ADS attach、health/M3 read smoke 和退出后再次 attach；不再要求
  fresh-start 自动加载或 A→B→A live activation/rollback。
- 现有 loader/activation/migration 实现和失败证据全部保留，但不宣称生产验收完成，也不阻塞 M4 写闭环；自动 Addon 与完整
  release lifecycle 进入 M8-15 `DEFERRED`。
- 现场未验收成功的自动 Addon 注册将在 ADS stopped checkpoint 只按本工具精确 identity 停用或移除，避免 clean start
  继续弹错；不得覆盖其他 Addon、未知 XML 或未知文件。
- 生产 raw Python/AEL/shell 继续永久关闭；用户手工执行固定 bootstrap 不构成远程任意代码执行。决策说明见
  [手工 Console attach 作为正式启动基线](docs/manual-console-attach-decision.zh-CN.md)。

### 2026-08-10 — 兼容 release 迁移实现与离线门通过，等待正常停机

- `runtime install` 新增可选 `--expected-current-release`；只有 allowlisted 旧 loader、旧 trust root 与新目标 release 全量复验、
  且 active 不同目标时 CAS 精确匹配，才把 activation generation 加一并迁移到新 release；旧不兼容 release 不进入 rollback 链。
- loader package、manifest、activation 共用恢复流程；新增 missing/stale CAS、activation publish failure 与已发布 replacement 的
  backup-cleanup failure 注入，均证明旧 source/manifest/activation bytes/mode 和临时 entry 完整恢复。
- Python 3.14 unit 224/224、M0 46/46、M1-00 12/12、strict mypy 60 files、Ruff 62 files 与 diff check 通过；ADS bundled
  Python 3.12 的 loader/installer/corruption/migration 38/38、activation/rollback/recovery 17/17。
- 最终 release `c7d2321608e17b1878ba4e6f206b4111a9db5cd086a3c1a8146d48f38712c550` 已由正式
  `DeploymentManager` 发布。现场 ADS/Data Display PID 仍为 69886/70335，activation 保持 generation 1 / active `f6ea421e…`；
  随后用户正常退出两进程，正式 CAS install 返回 `upgraded`：generation 2 / active `c7d23216…` / previous null。
- 独立 `runtime check` 返回 `checked`；loader SHA-256 `162ce60a…` 与本地最终 source 一致，package 0500、source/config/manifest/
  activation 均为 owner 0600/link=1，无 replacement/backup/tmp，ADS/Data Display 保持停止。下一步只需用户正常启动 ADS，
  不执行 Console bootstrap。

### 2026-08-10 — Console trace v1 安全拒绝，冻结路径 v2 已就绪

- 用户批准先利用当前 ADS 会话展开旧 loader 由 `raise ... from None` 隐藏的 `__context__`，避免第四次无信息重启。
- probe 只接受现场 loader SHA-256 `7f079f03…` 且 runtime/pending 全空；临时用内存 sentinel 替换 queue boundary，
  调用真实 setup 同步路径后无条件恢复。它不会 queue endpoint、修改 activation/XML/release/设计或开放生产 raw execution；
  为覆盖真实原子写路径，可能留下 bounded `startup.json=failed/GUI_DISPATCH_UNAVAILABLE`。
- v1 在用户 Console 中返回 `ModuleNotFoundError: ads_bridge_loader`，证明 ADS 在 Addon load failure 后清除了模块和导入路径；
  probe 在 setup 前安全拒绝，未写 startup state、未 queue endpoint。v1 不得重复执行。
- v2 固定从已回读 SHA 的 canonical trust-root source 以 probe-only module name 隔离加载，设置 no-bytecode，结束后只移除
  自己的精确 module object。本地 Python 3.12/3.14 的合成回归各 5/5；ADS bundled Python 3.12 也为 5/5。
- 真实 exact-loader preflight 另有 5/5：摘要正确、隔离模块已加载、原 `ads_bridge_loader` 确实 absent、runtime 全空、
  隔离模块已清理；该 preflight 不调用 setup。v2 三文件 owner 0600、单链接，上传回读 SHA 匹配且无 bytecode。
- 当前停在修正后的 v2 人工检查点；完整命令和结果判读见[第三次 fresh-start 失败复盘](docs/m4-00-third-fresh-start-failure-review.zh-CN.md)。

### 2026-08-10 — v2 精确定位 loader/release 兼容迁移缺口

- v2 返回 `status=startup_failure_reproduced`、`endpoint_queued=false`、`runtime_clear_after=true`；没有进入 queue 或留下进程内 runtime。
- 外层为 `RELEASE_INCOMPATIBLE`，底层精确语句是 `_LoaderRuntime.__init__` 获取 active release 的
  `queue_gui_callback` 失败；当前 active `f6ea421e…` 是 queued-start API 引入前的旧 release。
- 根因是先前 fixed loader upgrade 只替换 package/manifest，仍保留旧 activation；外部 release 文件复验能通过，但没有保证
  新 loader 所需 entry point 与持久 active release 同步迁移。
- 修复方向：只有 ADS 完全停止、旧 loader SHA 命中冻结 allowlist、新旧 trust root 全量复验、调用方显式给出
  `expected_current_release` 且目标 release 完整复验时，才把 loader package、manifest 和 activation 作为一个可恢复升级；
  activation 使用精确 bytes CAS，generation 加一，旧不兼容 release 不作为可 rollback previous。

### 2026-08-09 — 第三次 fresh-start 失败，暂停重试并进入诊断设计讨论

- ADS 已成功导入 Python startup file 并调用 `setup_addon()`，但固定 loader 再次返回脱敏 `INTERNAL_ERROR`；
  `startup.json` 和 endpoint 均未产生，因此本次失败发生在 queued GUI callback 之前。
- SSH 只读复核确认 ADS/Data Display 仍运行，Addon XML 仍为 `Enabled="1"`；现场 loader SHA-256 与本地正式
  `7f079f03…` 完全一致，activation 仍为 generation 1 / active `f6ea421e…`。
- ADS2025 Help RAG 再次确认 Python Addon 是正式支持类型；真正缺口是 setup 外层宽泛 `BaseException` 没有保留
  allowlisted startup stage，现有离线 probe 又以合成 release/callback 替代真实 ADS smart-package lifecycle。
- 已形成[第三次 fresh-start 失败复盘](docs/m4-00-third-fresh-start-failure-review.zh-CN.md)，比较 bounded stage code、
  raw traceback、二分 loader 与 Console 诊断；推荐只增加脱敏 stage code。用户确认前不部署、不安装、不重启。

### 2026-08-09 — 旧 CPython bytecode 已精确迁移，fixed loader 正式升级完成

- 只读现场复核确认旧 source SHA-256 为 `ed3c8ce…`，且 ADS 导入 Python startup file 后只生成精确
  `__pycache__/__init__.cpython-312.pyc`，SHA-256 为 `2685ff70…`；未恢复、覆盖或清理任何未知对象。
- 新安装器只接受冻结 source/cache 名称、摘要、UID、mode、link 与 entry set；以 package 原子 swap 和 manifest
  replace/restore 完成一次性迁移。canonical loader package 固定为 0500，从根源阻止 CPython 再写 bytecode。
- 最终候选 release `298a2396a2482d7d5aaa7a089b3a4eac996f9673ab50f452e4174ea6ee667780`；ADS Python 3.12
  loader/installer 31/31、activation/recovery 16/16。probes 位于
  `/home/userone/.local/share/ads-bridge/spikes/m4-00-pyc-migration-20260809-2245/`，SHA-256 分别为
  `ba820e4f7a8519eb9c6c9d85b13dd367bcbadb93e6c14eb6e50039f50a0be851` 与
  `bd8ece134c0400e76f620353bee48c4ff4cb1135a458850b5d2d78bba662da59`。
- 正式 `runtime check` 返回 `checked`，active `f6ea421e…`、generation 1 保持；loader package 为 owner 0500，
  仅含两个 0600 文件且无 `__pycache__`。Python 3.14 unit 219/219、M0 46/46、M1-00 12/12，当前范围
  Ruff 63 files 与 strict mypy 31 source files 通过。下一步只需用户正常启动 ADS，不执行 Console bootstrap。

### 2026-08-09 — fresh-start setup 时序反证已修复，等待 stopped-ADS loader upgrade

- corrected startup file 已被 ADS 导入，但同步 `setup_addon` 创建 Qt endpoint 返回脱敏 `INTERNAL_ERROR`；ADS Help 明确要求
  setup/shutdown 不直接操作 UI，且 endpoint 强制 GUI thread，故根因收敛为 Addon lifecycle 与 Qt event-loop 时序冲突。
- 新实现只在 setup 同步验证 loader/activation/release，随后用可取消 queued signal 在 GUI event loop 创建 endpoint；
  `runtime/startup.json` 以 `starting/ready/failed` 和 allowlisted error code 提供 owner-only 外部可观测状态。
- 安装器新增固定 loader 精确升级：只接受冻结旧 source SHA-256，重建旧 manifest 并完整复验后 publish；未知/部分/并发状态保持。
- 最终候选 release `5e13b4d1bba3c1a2a2f69519cef9bd19a17330a3dfedb4c1a9116f5f46d41cd9`；最终 probes 位于
  `/home/userone/.local/share/ads-bridge/spikes/m4-00-queued-start-20260809-212233/`，SHA-256 分别为
  `b074f6cc62a2e8559093f39db28196c9d1a41fcb1e0c3a9be082097d8aab2882` 与
  `c873a324a721d3c7344fbd7024a575d11ff6b82c17d5783323a004eedaed9da6`。
- ADS bundled Python 3.12 loader/installer 25/25、activation/recovery 16/16，Python 3.14 unit 219/219，针对性
  Ruff/format 与 strict mypy 31 files 通过。当前 ADS/Data Display 仍在运行，正式 loader 尚未升级；下一步必须正常退出两者。

### 2026-08-09 — 首次 fresh start 反证 startup path，修正与安全迁移已验证

- ADS 正常启动时在 import 前报告“Only AEL and Python Addons are supported”，未创建 endpoint；用户选择禁用后，
  ADS 只把本工具精确 XML 写为 `Enabled="0"`，没有加载 Bridge 或修改设计。
- ADS2025 Help RAG 与安装源码共同确认 `FilePath` 是 startup file 而非 package 目录；canonical 注册已修正为
  `ads_bridge_loader/__init__.py`。
- 安装器新增受限 repair：仅识别本工具精确 current/legacy 与 enabled/disabled 四种字节形式，在 ADS 停止且其余
  trust root 全部复验后，以保留精确旧文件的 publish/restore 流程修复；未知 XML 继续 fail closed。
- ADS bundled Python 3.12 隔离 loader/installer probe 22/22，覆盖 disabled/legacy repair、未知注册保留和 publish
  failure 恢复；双 Python unit 各 218/218，针对性 Ruff/format 与 strict mypy 通过。
- 修正版 A release 为 `9311c9601b235b6b4c2cc909319220ba3228f0893260d9089af3ac3da500e963`，无行为差异 B 为
  `dc3a3c2156059fd8cd9650631664d019f6cbd6a0115b6e2d25a1b47ac26c625d`。
- ADS 正常退出后，正式 `runtime install` 返回 `state=repaired`，随后只读 `runtime check` 返回 `state=checked`；
  activation generation 1 和 active `f6ea421e…` 均保持，证明修复只作用于精确 Addon 注册。下一步等待 corrected fresh start。

### 2026-08-09 — M4-00D loader 已安装，等待 ADS fresh start

- 用户正常退出 ADS 与 Data Display 后，进程复查为空；正式安装命令在本地等待上限处进入 completion unknown，未盲目重试。
- 随后的只读 `runtime check` 证明安装已完整提交：loader v1、generation 1、active release 为
  `f6ea421e6024fce183569daaaa37990eb459df2dd54caa959955b0b6975ce2b6`。
- 以同一最终源码仅增加无行为差异注释，经正式 DeploymentManager 发布 B release
  `d4be0dfd9c88f4f2f02690d52959dabd11284e01722ffc693a0b73aba55c9e83`；本地临时副本已精确清理。
- 下一步只需用户正常启动 ADS，不执行 Console bootstrap；随后自动完成 fresh-start、A→B、B→A、失败保持与 restart 验收。

### 2026-08-09 — M4-00B/C 离线验收通过，M4-00D 等待 ADS 正常退出

- 实现固定 loader trust root、canonical user Addon install/check/uninstall、派生短 socket、verified
  `runtime.status/activate/rollback`、隔离 release import、handler swap、generation/CAS 与原子 activation state。
- 修复真实服务器兼容边界：保留 owner-owned 且 group/other 不可写的 ADS 0755 `~/hpeesof`/`config` 目录，只对
  bridge trust root 强制 0700；live socket 不误删，精确 stale owner-only socket 可在 fresh start 安全回收。
- 修复 activation 后本地 tunnel state 误判 release stale，以及 `EndpointUnavailableError` 被 `OSError` 分支误报为
  configuration error；新增 runtime failure/request identity、activation replay/conflict 和 active-release identity 回归。
- 最终不可变候选 release 为 `f6ea421e6024fce183569daaaa37990eb459df2dd54caa959955b0b6975ce2b6`；
  ADS bundled Python 3.12 离线 loader/installer 17/17、activation/recovery 13/13 checks 全部通过。
- 双 Python unit 各 218/218，M0 各 46/46、M1-00 各 12/12；Ruff lint、63-file format、strict mypy
  60 files、diff、tracked/source generated、秘密模式、生产 raw-execution 和当前文档链接门通过。
- 尚未修改真实 `~/hpeesof/config`，也未要求 Console 操作。只读进程检查显示 ADS 与 Data Display 仍在运行；
  下一步必须由用户正常退出两者，再执行真实 install/check 和无需 Console 的 fresh-start live 验收。

### 2026-08-09 — M4-00A 完成，进入 M4-00B

- 以 ADS 2025 Help、安装源码和服务器只读检查确认 Python Addon 的 startup/shutdown 生命周期与 user Addon XML schema。
- 新增 `docs/m4-00-addon-loader-investigation.zh-CN.md`，冻结 loader threat model、install/activation 状态机、失败语义和 live 方案。
- 决定只由受控安装器生成完全 canonical 的单一注册文件；existing-but-different fail closed，不合并或覆盖未知 Addon。

### 2026-08-09 — 用户确认计划，认领 M4-00 并开始 M4-00A

- 用户要求继续执行到 M4 完成，仅在确需手动操作时停止；M4-00 已由当前窗口认领。
- 当前先以 ADS2025 Help RAG、ADS 2025 安装源码、SSH 与离线测试锁定 Addon autoload/lifecycle 和 threat model；
  G4-00 前不实现或 live 执行任何设计写操作，也不要求 Console 操作。

### 2026-08-09 — 拆分长计划，保持唯一状态源

- 将 1723 行完整计划冻结归档；根 `PLAN.md` 只保留状态、任务编号、依赖、安全不变量和最近记录。
- 新增分域规格、参考能力对照、决策/风险、已完成阶段摘要和工作记录索引；规格文档不维护 checkbox 或活跃认领。
- 本次仅重构文档，不改变任何任务完成状态、依赖或安全决策，不实现、部署或访问 ADS。

### 2026-08-09 — 对照 `virtuoso-bridge-lite` 扩展路线图

- 确认原计划缺完整 authoring、layout/stream、ADS simulation plan、waveform、fleet/artifact 和分域知识层。
- 新增 M4A/M4B/M5A，扩展 M6/M8；保持 M4-00 最小安全 loader，生产 raw execution 继续关闭。

### 2026-08-09 — M3 完成

- M3-07、G3-01..G3-03 真实 fixture/parser、live/CLI 和无设计变化验收通过；双 Python unit 各 204/204。
- 活跃认领释放；后续 M4-00 在用户确认计划前保持 `PLAN REVIEW`。
