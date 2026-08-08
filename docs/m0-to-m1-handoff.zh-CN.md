# M0 到 M1 的任务交接

> 更新日期：2026-08-08
>
> 适用范围：M0 已验收完成后，在新本地电脑和新 ADS 服务器上接续 M1。
>
> 任务状态的唯一事实源仍是 [`PLAN.md`](../PLAN.md)。

## 1. 交接结论

M0 已证明 ADS 2025 远程只读控制在技术上可行，但 M0 runtime 是一次性 spike，不应直接整理成
生产包。新环境接续时，先恢复工具链和 ADS 能力基线，再执行 M1-00：验证 ADS 外部 bridge 与
GUI-thread Qt adapter 之间的 event-loop IPC/queued slot。

M0 最终验收包括：

- 本地客户端经 SSH local forwarding 到达 ADS 内仅监听 `127.0.0.1` 的 listener；
- bearer token、固定操作注册表、payload/deadline 上限和结构化错误均生效；
- `health`、`capabilities`、`session.inspect` 和 `schematic.inspect_active` 形成闭环；
- GUI/DE 操作在同一个 ADS GUI thread 中串行执行；
- 最终 schematic 只读结果为 14 instances、5 nets、322 parameters，并正确触发摘要截断；
- resilience live checks 6/6 通过，Python 3.11/3.13 单元测试各 46/46 通过；
- 验收前后设计和 dataset 文件的 SHA-256 一致。

完整证据见 [M0 验收结果与 dispatcher 决策](m0-results-and-dispatcher-decision.zh-CN.md)。

## 2. 可以复用与不能直接复用的内容

| 类别 | 内容 | M1 处理方式 |
| --- | --- | --- |
| 可复用 | M0 协议边界、操作白名单、安全禁项、typed result/error 语义 | 生产化并增加 schema 校验 |
| 可复用 | loopback + SSH tunnel、token、请求/响应大小和 deadline 约束 | 参数化、profile 化、增加身份校验 |
| 可复用 | ADS 只读 adapter 的保守目标选择与有界摘要 | 放入稳定 adapter 层并补真实 fixture |
| 可复用 | fake server/dispatcher 与 46 个 M0 回归测试 | 迁入正式测试结构，保持无 ADS 可运行 |
| 仅作证据 | `spikes/m0/` 的 live probe 和动态 `sys.modules` bootstrap | 保留历史，不作为安装接口 |
| 不生产化 | ADS embedded Python 中的后台 `HTTPServer`/listener | 改为 ADS 外部 bridge + Qt thin adapter |
| 版本锁定 fallback | `_pde_app.ui.execute_in_main_thread()` | 集中隔离、capability probe、版本 allowlist、fail closed |
| 不迁移 | 旧服务器 runtime 目录、旧 token、旧 PID/instance ID | 新服务器重新部署、重新生成凭据 |

历史文档中的 `IC_Server_Local`、`/home/userone`、`48765` 和带时间戳 runtime 路径都是 M0
证据，不是新机器的默认配置。

## 3. M0 的已知限制

### R-010：embedded Python 后台线程调度暂停

M0 曾观察到 listener/dispatcher 线程仍存活但请求暂时不响应，稍后可自动恢复。它说明在 ADS
embedded Python 中长期运行后台 HTTP listener 的稳定性不足。因此 M1 不延续这一生产架构。

### R-011：pre-dispatch validation error identity 不完整

M0 server 的部分认证后、dispatch 前校验错误没有完整回显请求 identity，严格 client 会拒绝该
响应。M1 必须在解析层统一构造响应 envelope，并增加端到端测试；不得通过放宽 client 校验规避。

### R-012：机器相关配置尚未产品化

M0 client、live probe 和 Help MCP 配置中仍有 SSH alias、用户目录、端口和 Windows 绝对路径。
迁移手册将这些值显式盘点，但正式 profile/config loader 属于 M2。M1 阶段不得继续新增散落的
绝对路径或秘密值。

## 4. 交付物地图

| 目的 | 位置 |
| --- | --- |
| 跨窗口任务状态、决策、风险和验收记录 | [`PLAN.md`](../PLAN.md) |
| M0 冻结协议与安全合同 | [`m0-protocol-and-safety.zh-CN.md`](m0-protocol-and-safety.zh-CN.md) |
| M0 最终证据和 dispatcher 决策 | [`m0-results-and-dispatcher-decision.zh-CN.md`](m0-results-and-dispatcher-decision.zh-CN.md) |
| 可行性与 Virtuoso/ADS 能力映射 | [`ads2025-remote-control-feasibility.zh-CN.md`](ads2025-remote-control-feasibility.zh-CN.md) |
| M0 disposable source 与人工 probe | [`../spikes/m0/`](../spikes/m0/) |
| M0 标准库回归测试 | [`../tests/m0/`](../tests/m0/) |
| 新电脑和服务器恢复流程 | [`new-pc-and-server-migration.zh-CN.md`](new-pc-and-server-migration.zh-CN.md) |

## 5. M1-00 的输入和边界

M1-00 只验证 dispatcher 的生产化方向，不建立完整 M1 包，也不执行设计写入。建议最小结构：

```text
local/remote external bridge process
        │  loopback-only bounded IPC
        ▼
ADS Addon: PySide2 QObject + Qt endpoint
        │  queued signal/slot
        ▼
ADS GUI thread: fixed read-only probe handler
```

必须继续满足：

- IPC endpoint 只在同一主机的受限边界内可达；若使用 TCP，只绑定 `127.0.0.1`；
- ADS GUI slot 只执行固定、短时、只读 probe，不运行任意 Python/AEL；
- 每项请求有 request ID、大小上限、deadline、typed result 和异常边界；
- GUI task 开始后不宣称可以强制取消，超时按 `completion_unknown` 处理；
- Qt 或 private adapter capability 不满足时停止 GUI 操作，不偷偷换执行通道。

## 6. M1-00 验收条件

- [ ] Console 空闲、main window/schematic 切换后 endpoint 都能持续响应。
- [ ] queued slot 的 thread ID 始终等于 ADS GUI thread ID。
- [ ] intentional exception 在 slot 内转换为 typed error，下一请求仍成功。
- [ ] 4 个并发 caller 最终全部完成，GUI handler 的并发度始终为 1。
- [ ] 100 ms、5 s 和 30 s deadline 的结果语义可重复。
- [ ] endpoint stop/restart 可重复，不留下 stale socket、线程或 session 状态。
- [ ] ADS 退出时外部 bridge 能识别 stale session。
- [ ] probe 前后测试 workspace 文件摘要一致。
- [ ] Qt 路径失败时 GUI capability 为 unavailable，未回退到 raw Python/AEL。

所有条件有命令、结构化输出和文件摘要证据后，才在 `PLAN.md` 勾选 M1-00。

## 7. 接续工作时的第一轮动作

1. 从已推送的 M0 最终提交或标签 clone；记录 `git rev-parse HEAD`。
2. 按迁移手册完成本地测试、SSH、ADS GUI、许可、Python/Qt 和 Help MCP 检查。
3. 在 `PLAN.md` 的“活跃认领”中认领 M1-00，并写明新电脑/服务器标识和修改范围。
4. 只建立 M1-00 spike 与证据，不顺手启动 M1-01 包结构工作。
5. 验收失败时记录环境、错误和解除条件，保持任务未勾选。

## 8. 交接完成定义

迁移不是“文件已经复制”，而是以下条件同时成立：

- Git commit/tag、文档、测试和实际运行代码对应同一基线；
- 新电脑可以独立执行 M0 单元测试；
- 新服务器可以合法启动 ADS GUI 并通过只读 capability probe；
- 旧 token 和机器路径未被当作新环境配置复用；
- `PLAN.md` 已记录新环境和下一项认领；
- 旧环境保留到新环境验收完成，出现问题时可以对照但不会双写同一设计。
