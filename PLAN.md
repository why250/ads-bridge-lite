# ads-bridge-lite 计划

> 本文件只回答三件事：项目要做什么、现在做到哪里、下一步做什么。
> 实现细节、测试记录和历史调查放在代码、测试或专题文档中，不在这里重复。
> 任务只看本文件。R0 路线说明和能力对照表不是当前 backlog。
> 最后更新：2026-08-23

## 项目目标

ads-bridge-lite 是让 Agent 使用 ADS 的薄桥接层，不是 ADS 远程控制基础设施平台。

让本地 Python 程序或 AI Agent 通过 SSH，把 Python source 送入已经运行的 ADS GUI 进程，
在 ADS Python runtime / GUI context 中执行并返回结构化结果。

核心能力只有一条：

```text
local Python / AI Agent
→ SSH forwarding
→ running ADS GUI process
→ Python compile/exec on GUI thread
→ keysight.ads.*
→ bridge_result
→ local Python
```

M4 参数读写和 M5 真实仿真是 READ、WRITE、SAVE、SIMULATE、DATA READ 的 vertical proofs，
不是继续扩展 typed RPC、sweep 或 optimization 的产品路线。

## 当前状态

| 项目 | 状态 |
| --- | --- |
| 当前阶段 | Core Bridge 已收敛；`AdsSdk.execute_python()` 复用既有 `script.execute` |
| 已经可用 | 本地发送 Python source，在 ADS GUI thread 访问 `keysight.ads.*`，返回 `bridge_result` 或结构化错误 |
| M4 真实验证 | 已用当前 bundle 在 `MyWorkspace_wrk` 完成 `SRC3.Vac: 1 mV → 2 mV → 1 mV` |
| M5 真实验证 | `BJT_IV_Gm_PowerCalcs` 仿真成功；在 `IBB=20 µA, VCE=0 V` 读得 `IC.i=-6.263984142660266e-05 A` |
| 重启验证 | ADS 重启后仍读取到 `SRC3.Vac = 1 mV` |
| 当前任务 | 无；Core Bridge 收敛完成 |
| 下一阶段 | 未安排；Bridge 停止增长，除非出现新的明确核心执行问题 |

用户的 workspace 和原理图没有遗留修改。

## 已完成

- [x] 建立本地 Python 到 ADS GUI 的通信。
- [x] 通过 SSH 安全访问远端 ADS。
- [x] 在 ADS GUI 线程中执行固定操作。
- [x] 提供 workspace、library 和 schematic 的结构化读取。
- [x] 完成参数写入、保存、恢复和 ADS 重启后的真实验证。
- [x] 从 Python 触发一次真实 ADS 仿真，并从新生成的 dataset 读取明确结果。
- [x] 稳定公开 `AdsSdk.execute_python()`，复用同一 `script.execute` executor。
- [x] 每次请求使用独立 Python namespace，并通过 `bridge_result` 返回有界 JSON 值。
- [x] Python exception 返回 type、message、traceback；不增加 persistent session 或 observability framework。

## Core Bridge 冻结交付

- [x] local Python source → SSH → ADS GUI runtime → `keysight.ads.*` → `bridge_result` → local Python。
- [x] 不建立 function registry、reflection RPC、ADS API whitelist 或第二套 executor。
- [x] 不自动序列化 Workspace、Design、Qt、Dataset、Instance 等 ADS 对象。
- [x] M4/M5 typed API 保留为 convenience 和 vertical proof，不作为未来扩展方向。

完成标准：

- `sdk.execute_python(source)` 直接复用现有 `script.execute` transport 和 ADS-side handler。
- Python 临时 namespace 不跨请求持久；ADS application/design state 可以持久。
- runtime error 的 type、message、traceback 可在本地结构化读取。
- 相关单元测试、Ruff 和严格 mypy 通过后立即停止。

## M4 冻结交付

- [x] 公共 SDK 支持 connect → inspect → set（写、save、回读），不必理解哈希。
- [x] 写路径用值比较：读 → 写 → save → 回读；回读不等于目标值则失败。
- [x] 删除参数 fingerprint、preview digest、CAS、reconciliation 占坑。
- [x] 公共包只导出用户需要的类型。
- [x] README 只展示安装、连接和最小示例。
- [x] 相关单元测试和类型检查通过后立即停止。

完成标准：

- 用户只需要理解连接、读取和写入。
- `MyWorkspace` 上 `SRC3.Vac: 1 mV → 2 mV → 1 mV` 的语义仍成立。
- 非法目标/值、save 失败、回读不一致、timeout/完成未知不得报成功。
- 不得换 request ID 自动重试。
- 不为臆想的多用户/并发故障补机制或测试。

## M5 冻结交付

- [x] 固定使用 `/home/userone/Desktop/MyWorkspace_wrk` 中已打开的
  `MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic`。
- [x] `sdk.simulation.run()` 生成 netlist，同步运行仿真并定位新生成的 `m5_minimal.ds`。
- [x] 从 `Sweep1.DC1.DC` 读取 `IBB=20 µA, VCE=0 V` 处的
  `IC.i=-6.263984142660266e-05 A`。
- [x] 真实 ADS smoke、相关单元测试、Ruff 和严格 mypy 均通过。

当前没有下一阶段。除非出现新的明确核心执行问题，不开始 M5A、sweep 或 optimization。

## 暂不做

- 通用 schematic/layout 编辑器。
- 为每个 ADS Python API 创建 typed RPC。
- sweep、corner、optimization 等高级仿真。
- 多用户、并发、CAS、fingerprint、reconciliation、通用 policy 引擎。
- 多用户服务、任务集群和复杂调度。
- 自动控制 ADS 窗口或代替用户启动 ADS。
- 生产级审计、持久故障恢复和大规模安全治理。
- loader 自动启动与 release CAS（M8 可选，本次不动）。

这些能力只有在出现明确使用需求时才加入计划。

## 工作原则

- 优先完成用户能直接使用的功能。
- 能复用现有代码就不新增抽象层。至少两个真实已有用例需要，才允许抽象。
- 没有明确需求，不新增模块、持久状态或复杂验证流程。
- 不自行创建、复制或切换用户的 ADS workspace。
- 开发时只检查本次修改文件；功能完成时只运行相关测试。
- 完整门禁只在 release、PR、正式交付或用户明确要求时运行。
- 用户可见 workflow 可用且相关测试通过后立即停止。

## 文档入口

- [README](README.md)：安装、连接和最小 SDK 示例。
- [M4 操作手册](docs/m4-typed-sdk-live-runbook.zh-CN.md)：需要真实 ADS 操作时使用。
- [M4 规格](docs/plan/m4-loader-and-safe-write.md)：内部设计背景，不作为日常任务清单。
- [M5 规格](docs/plan/m5-simulation-and-data.md)：已冻结交付的设计背景，不作为当前 backlog。
- [M0–M3 摘要](docs/plan/completed-m0-m3.md)：早期阶段的简要记录。
