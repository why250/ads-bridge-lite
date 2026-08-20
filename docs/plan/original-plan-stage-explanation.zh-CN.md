# 原计划各阶段的白话说明

> 本文解释的是重定向前的长期计划，不维护当前任务状态。原文见
> [2026-08-15 raw bridge 重定向前计划](archive/plan-before-raw-bridge-2026-08-15.md)。
> 当前任务、checkbox 和 backlog 只看根目录 [PLAN.md](../../PLAN.md)。
> 文中的 R0 raw 脚本路线不是当前工作。

## 一句话结论

原计划并不只是“让远端脚本控制已运行的 ADS GUI”。它把项目定位成一个长期的、受限的、可审计的 ADS
自动化平台：先搭远程桥，再把读设计、改原理图、版图、仿真、长期作业、窗口恢复和产品发布分别做成
typed API。

因此它参考了 `virtuoso-bridge-lite` 的能力范围，但没有照搬其任意脚本执行能力；原计划反而明确禁止在
生产 Bridge 中执行 raw Python/AEL。这就是它看上去“从头造了很多轮子”的根本原因。

## 阶段解释

| 原阶段 | 白话解释 | 与“远程脚本执行桥”的关系 |
| --- | --- | --- |
| F0 | 可行性调研。确认 ADS 2025 能否从 Python Addon、GUI 主线程、AEL Process、仿真器、dataset、X11 等官方入口调用，并明确哪些只是猜测。 | 必需的前期验证。 |
| M0 | 最小实验闭环。本地经 SSH 调到已经运行的 ADS GUI，并在 GUI 主线程执行几个只读操作，验证通信、线程和错误恢复。 | 核心必需，已完成。 |
| H0 | 为换电脑、换服务器、交接维护者准备文档、环境清单和复现步骤。 | 运维辅助，不直接增加功能。 |
| M1 | 把 M0 原型变成正式的进程内通信底座：Qt local socket、严格请求/响应协议、队列、超时、重放和 GUI 主线程调度。 | 大部分必需；它提供可靠地进入 ADS GUI 的通道。 |
| M2 | 处理真正的远程调用：SSH tunnel、profile、部署、私有状态、端口转发、启动/停止和 stale recovery。 | 如果调用方在本地而 ADS 在远端，则基本必需。 |
| M3 | 把 ADS 的 session、workspace、library、schematic、instances/nets/pins/parameters 变成稳定的结构化只读结果。 | 对 Agent 理解当前设计很有用，但不是提交脚本本身的必要条件。 |
| M4 | 原计划的第一个“安全写”能力：只允许修改一个白名单参数，要求目标校验、preview、保存、回读、失败边界和恢复证据。 | 这是受限 typed 编辑器的开始，不是 raw 脚本执行。 |
| M4A | 把 library、cell、schematic、symbol、netlist 的创建和编辑都做成 typed API。 | 长期原理图 authoring 平台能力，应后置。 |
| M4B | 把 layout、geometry、layer、technology、GDSII/OASIS 等版图与 stream interchange 做成 typed API。 | 长期版图能力，应后置。 |
| M5 | 做 netlist 生成、`hpeesofsim` 运行、dataset 读取和基本数据闭环。 | 长期仿真自动化能力，应后置。 |
| M5A | 做 ADS-native 的 analysis、sweep、corner、optimization、waveform 和 metric 模型，作为 Maestro/ADE 的 ADS 等价方案。 | 长期仿真计划能力，应后置。 |
| M6 | 做长时间 job、artifact、日志、超时、取消、恢复、传输和多服务器 fleet。 | 长期作业平台能力，应后置。 |
| M7 | 做 ADS/X11 窗口发现、截图和模态框恢复。 | GUI 运维增强，应后置。 |
| M8 | 做身份/审计、稳定 CLI/API、Agent skills、文档、打包发布、自动 attach 等产品化工作。原计划仅在这里评估隔离的 raw Python/AEL break-glass。 | 产品化收尾；原计划没有把 raw execution 作为正常功能交付。 |

## 已经完成的部分实际提供了什么

F0–M3 已经完成了远程脚本桥的大部分基础设施：

- 本地客户端可经 SSH 到达远端已运行的 ADS；
- ADS 进程可经一次手工 bootstrap 启动 owner-only endpoint；
- 请求会排队进入 ADS GUI thread；
- 有 profile、tunnel、部署、生命周期和错误恢复基础；
- Agent 可先结构化读取当前 session、workspace 和 schematic。

所以新路线并不是推翻已有实现。它是在 M0–M3 的基础上，将原 M4 的“单参数安全写”替换为优先交付
Python/AEL 原生脚本执行。

## 原计划与当前路线的关键差异

| 主题 | 原计划 | 当前 R0 路线 |
| --- | --- | --- |
| 首要目标 | 逐能力开放的 ADS 自动化产品 | 已运行 ADS GUI 的远程原生脚本执行桥 |
| Python/AEL | 生产通道关闭；只在后期隔离评估 | 当前 MVP 的主要交付 |
| 写设计方式 | typed、allowlisted、preview、审计后才允许 | 调用方显式提交脚本；仅在 disposable workspace 做 live 写验收 |
| M4A–M8 | 长期路线图中的连续阶段 | 全部后置，不阻塞 R0 |
| 成功标准 | 广泛、稳定、可审计的设计/仿真/作业平台 | Python/AEL 脚本经 SSH 在 ADS GUI 上下文可执行并返回可诊断结果 |

当前路线保留少量开发期底线：私有 local socket、SSH loopback、每个 ADS 进程一次手工 attach、GUI thread
串行调用，以及不通过键鼠自动化向 Console 粘贴代码。这些不是完整安全产品策略，但能避免把开发期任意代码
执行接口意外暴露为网络服务。

## 如何使用这份说明

- 想知道旧编号 M4A、M5A 或 M8 为什么存在时，读本文和旧计划归档。
- 想决定下一步做什么时，只读当前 [PLAN.md](../../PLAN.md)。
- 想重新启用原 M4–M8 的某一项时，先确认 R0 已可用且确有用户工作流需求，再从归档中选择对应能力重新排期；
  不需要恢复整条原来的串行依赖链。
