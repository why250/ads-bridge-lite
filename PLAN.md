# ads-bridge-lite 计划

> 本文件只回答三件事：项目要做什么、现在做到哪里、下一步做什么。
> 实现细节、测试记录和历史调查放在代码、测试或专题文档中，不在这里重复。
> 任务只看本文件。R0 路线说明和能力对照表不是当前 backlog。
> 最后更新：2026-08-20

## 项目目标

ads-bridge-lite 是让 Agent 使用 ADS 的薄桥接层，不是 ADS 远程控制基础设施平台。

让本地 Python 程序或 AI Agent 通过 SSH 调用已经运行的 ADS GUI。当前只做两件事：

1. 一个真实可用的参数读写 SDK。
2. 用同一个 SDK 跑通一次最小真实仿真并读取结果。

主 workflow：

```text
connect → inspect schematic → read/change parameter → save → simulate → read result
```

## 当前状态

| 项目 | 状态 |
| --- | --- |
| 当前阶段 | M4 减法重构已完成 |
| 已经可用 | 连接 ADS、读取 workspace/原理图、读取参数、写入、保存和重新读取 |
| 真实验证 | 已在用户指定的 `MyWorkspace_wrk` 完成 `SRC3.Vac: 1 mV → 2 mV → 1 mV` |
| 重启验证 | ADS 重启后仍读取到 `SRC3.Vac = 1 mV` |
| 当前任务 | 无；用户 API 为 inspect / 可选 preview / set，不再携带 fingerprint/CAS |
| 下一阶段 | M5 最小真实仿真 |

用户的 workspace 和原理图目前没有遗留修改，ADS 已退出。

## 已完成

- [x] 建立本地 Python 到 ADS GUI 的通信。
- [x] 通过 SSH 安全访问远端 ADS。
- [x] 在 ADS GUI 线程中执行固定操作。
- [x] 提供 workspace、library 和 schematic 的结构化读取。
- [x] 完成参数写入、保存、恢复和 ADS 重启后的真实验证。

## 当前工作：M4 减法重构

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

## 下一步：M5 最小真实仿真

减法完成前不要开始 M5。完成后只做一个最小闭环：

1. 从用户指定的一个原理图生成 netlist。
2. 启动一次 ADS headless simulation。
3. 确认仿真成功或返回清楚的失败信息。
4. 读取一个标量或一小段波形，并通过 Python SDK 返回类型化结果。

开始真实仿真前，需要用户指定用于测试的 workspace、原理图和期望读取的结果。

## 暂不做

- 通用 schematic/layout 编辑器。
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
- [M5 规格](docs/plan/m5-simulation-and-data.md)：开始最小真实仿真时按需查看。
- [M0–M3 摘要](docs/plan/completed-m0-m3.md)：早期阶段的简要记录。
