# M0–M3 已完成阶段摘要

> **HISTORICAL EVIDENCE:** 本文保留早期实现证据；其中“三通道”和“生产禁止 raw Python/AEL”等架构表述
> 已被当前 core execution 定位取代，不应用于推导当前产品边界。

> 本文件只保存已完成阶段的证据摘要，不维护任务状态。权威 checkbox 在 [`PLAN.md`](../../PLAN.md)。
> 逐任务原始记录见[拆分前完整计划快照](archive/full-plan-snapshot-2026-08-09.md)。

## F0：可行性调查

- 确认 ADS 2025 Python Addon、GUI 主线程调度、`keysight.ads.de`、AEL Process、`hpeesofsim`、dataset 和 X11 边界。
- 形成 [ADS 2025 远程控制桥可行性调查](../ads2025-remote-control-feasibility.zh-CN.md) 与
  [Virtuoso 参考项目迁移指南](../virtuoso-bridge-study-and-eda-adaptation-guide.zh-CN.md)。
- 选择 GUI Bridge、Automation Worker、Simulator Worker 三通道架构；生产不提供 raw Python/AEL。

## M0：现有 ADS GUI 的只读 RPC 闭环

- 证明本地客户端可经 SSH 到达当前 ADS GUI，在 GUI thread 执行有界只读 operation。
- 完成 health/capabilities、session 和 active schematic；真实读取 14 instances、5 nets 和参数摘要。
- 验证 loopback/token、deadline、并发串行、错误恢复、stop/restart 与设计文件哈希不变。
- 决定不生产化 M0 in-process HTTP background thread，改走 M1 的外部 bridge + Qt local IPC。
- 主要证据：[M0 结果与 dispatcher 决策](../m0-results-and-dispatcher-decision.zh-CN.md)、
  [M1-00 Qt IPC 结果](../m1-00-qt-ipc-results.zh-CN.md)。

## H0：交接与迁移

- 建立仓库入口、M0→M1 交接、新电脑/服务器迁移清单、配置示例和恢复口径。
- 在新电脑与 `IC_Server` 复现 ADS 2025 PDE、bundled Python、Qt/X11、license 和 M0 live workflow。
- 保留维护者现有个人配置和未提交工作树为可恢复基线；不要求 clean tree 或历史 tag。
- 迁移说明：[新电脑与服务器迁移](../new-pc-and-server-migration.zh-CN.md)。

## M1：正式协议、本地 Bridge 与 Addon runtime

- 建立 `ads-bridge/1` exact envelope、canonical request ID、strict schema、统一 result/report/error。
- 实现 user-only `QLocalServer`、`Qt.QueuedConnection` GUI slot、queue/admission limits 和 request replay cache。
- 实现 `AdsClient.local()`、endpoint owner/mode/peer UID 校验及 `ads-bridge local status`。
- 真实 ADS 验证 GUI thread 一致、异常后恢复、窗口切换、timeout/completion-unknown、并发和 clean stop。
- M1 关闭时双 Python、Ruff/format/strict mypy、M1-00/M0 与 workspace 七文件哈希门通过。

## M2：SSH、部署、profile 与生命周期

- 实现无副作用 config/profile、纯标准库 SSH runner、jump host、ControlMaster 和 loopback forwarding。
- 实现 profile/client/content 三层隔离的内容寻址 DeploymentManager；逐文件 SHA-256、owner/mode/type/link/entry set 回读。
- 实现私有原子 state、远端 PID/UID/start ticks、stale identity 和六命令 lifecycle CLI。
- 真实验证 `created→reused` 部署、跨 60 秒 tunnel/state 复用、restart/stop 和失败/stale 收敛。
- 文件传输策略：[M2 文件传输策略](../m2-file-transfer-policy.zh-CN.md)。

## M3：结构化读取

- 实现 session/window/workspace snapshot、三层 catalog、显式/focused target resolution。
- 实现 schematic instances/nets/pins/parameters reader、有界 filtering/pagination/summary 和稳定 JSON/Python facade。
- 建立 canonical ADS 2025 fixture 与 parser corruption 回归；保留合法空字符串和嵌套值。
- 真实 v2 Addon 提供 health、session.inspect、catalog.list、schematic.inspect_active、schematic.inspect。
- 最终 live probe 8/8；三类正式 CLI 重复 `data` 一致；missing target fail closed；workspace 七文件哈希不变。
- 双 Python unit 各 204/204，Ruff/format/strict mypy、M1-00/M0、diff/generated/秘密检查全部通过。

## 历史运行位置

以下路径只用于证据追溯，不是当前部署指令：

- 最新 M3 runtime：`/home/userone/.local/share/ads-bridge/runtimes-m3-07-20260809-1615`
- 历史 M3 socket：`/home/userone/.local/share/ads-bridge/runtimes-m3-07-20260809-1615/socket/endpoint.sock`
- 最新完整 M1 包：`/home/userone/ads-bridge-lite-m1-08-20260809-0040`

使用任何历史路径前必须按当前 profile/state、PID/UID/start ticks、release identity、owner/mode 和连接结果重新验证。
