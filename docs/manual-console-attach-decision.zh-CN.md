# 手工 Console attach 作为正式启动基线

> 决策日期：2026-08-10。任务状态仍只以仓库根目录的 `PLAN.md` 为准。

## 决策

现阶段把“用户在每个新 ADS 进程中手工执行一次固定 Python bootstrap”定义为
`ads-bridge-lite` 的正式支持启动方式。

ADS user Addon 自动加载、verified release activation、进程内 rollback、原子 loader
升级和自动恢复不再阻塞 Bridge 的功能开发。它们保留为以后可选的产品化增强，只有
重新评估收益、复杂度和可诊断性后才继续。

生产 RPC 仍只开放 typed、allowlisted operations；远程任意 Python、AEL 或 shell
继续永久关闭。手工 attach 只允许用户在 ADS Interactive Python Console 中执行经过
审查的固定 bootstrap，agent 不控制 Console，也不通过键鼠自动化输入代码。

## 为什么调整顺序

Bridge 可用、Addon 自启动、release 信任链和原子升级是四个可以独立验收的问题。
此前把它们放入同一 M4 阶段门，导致启动路径同时包含：

```text
Addon 发现
  -> setup_addon()
  -> loader/config 校验
  -> activation/release 校验
  -> release 导入
  -> GUI callback 排队
  -> QLocalServer endpoint
```

任何一层失败都会阻止 endpoint 建立，而 ADS 启动弹窗通常只保留最外层错误，令诊断
成本超过当前功能收益。先跑通最小手工 attach，再按实际需要逐层加固，更符合当前
项目阶段。

以下能力可以以后逐步增加：

- release 摘要、权限和 activation state 的进程内复验；
- 自动 Addon attach；
- A/B activation、rollback 和 generation CAS；
- loader/release 原子升级；
- fresh-start 失败恢复和持久化诊断。

allowlist 与禁止远程任意代码执行不推迟，因为它们是协议安全边界，不是启动便利性。

## 对正常使用的影响

手工 attach 不改变 Bridge 启动后的协议、操作集合、GUI 主线程调度、性能或返回模型。
每个 ADS 进程只需执行一次 bootstrap：

```text
ADS 启动
  -> 用户执行一次固定 bootstrap
  -> owner-only endpoint ready
  -> agent 经 SSH tunnel 调用现有 allowlisted operations
```

只要该 ADS 进程持续运行，用户不需要为每个请求或每个 agent 会话重复执行。

接受的限制是：

- ADS 退出、崩溃或重启后，需要再次手工 attach；
- attach 完成前 agent 无法连接当前 ADS GUI；
- endpoint 在 ADS 内失效时，agent 不能通过同一失效通道自恢复；
- 不支持完全无人值守的 ADS fresh-start 工作流。

这些限制只影响可用性和无人值守程度，不影响 attach 后的 Bridge 正常功能。Console
还能直接保留启动 traceback，当前阶段反而更容易诊断。

## 当前正式启动契约

M4-00 的最小目标收缩为：

1. 提供一个固定、文档化、可审查的 bootstrap 入口；上传后回读 owner、mode、size 和 SHA-256。
2. agent 可通过 SSH/CLI 完成代码部署、离线校验和 endpoint 检查，但不能控制 Console。
3. 用户只需在每个新 ADS 进程中执行一条固定命令。
4. bootstrap 必须幂等；重复执行不得创建重复 endpoint 或破坏已有 runtime。
5. 成功时输出结构化 ready 结果；失败时在 Console 保留足以诊断的异常信息。
6. endpoint ready 后，health、session、catalog 和 schematic read smoke 必须通过。
7. ADS 正常退出后 endpoint 消失；新 ADS 进程可再次用同一路径 attach。
8. 当前服务器上未验收成功的自动 Addon 注册必须在 ADS 停止时被精确停用或移除，避免每次启动继续弹错；
   只能处理本工具所有且完整复验的注册，不覆盖其他 Addon 或未知配置。

当前阶段不要求：

- ADS fresh start 自动加载 Bridge；
- 无 Console 的 restart recovery；
- 同进程 A/B activation 或 rollback；
- 把原子升级、恢复和完整 trust-root 验证作为功能开发前置门。

## 后续可选增强

未来只有在手工 attach 已稳定、确有无人值守需求且启动诊断完备时，才重新评估自动
Addon。若恢复该方向，应按以下顺序独立验收：

1. 最小自动 attach，不携带 activation/rollback。
2. owner-only、bounded 的启动阶段与 traceback 诊断。
3. release 摘要和权限复验。
4. activation/CAS/rollback。
5. 原子升级、失败恢复和 fresh-start/restart 验收。

已有 loader、activation 和迁移源码/证据作为研究资产保留，不宣称生产验收通过，也不再阻塞当前 M4 与后续
typed Bridge operations。服务器上的启用注册不属于必须保留的研究资产；它应按上述精确边界退出当前启动链。
