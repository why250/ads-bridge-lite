# M0 验收结果与 GUI dispatcher 生产化决策

日期：2026-08-08

适用版本：ADS 2025 / Design Environment 610

结论状态：M0 通过；M0 spike 不直接进入生产代码

## 1. 结论

M0 已证明核心链路可行：本地 Python 客户端能够通过仅绑定 loopback 的 SSH local
forwarding，到达当前 ADS GUI 进程；固定的只读操作能够在 ADS GUI 主线程中读取 PDE、
workspace、window 和 schematic，并返回有界、结构化结果。

这证明 ADS 可以采用与 `virtuoso-bridge-lite` 类似的 AI-native bridge 分层思路，但不能把
M0 的“ADS 进程内 Python `HTTPServer` 后台线程”原样生产化。ADS embedded Python 的后台
线程调度存在可复现的突发暂停：短 deadline 的并发请求曾 transport timeout，随后相同实例
又能自动恢复。生产实现必须改为 Qt event-loop 驱动的薄 GUI adapter，并把网络、认证、重试、
审计和 artifact 管理放到 ADS 进程外。

## 2. 已验证能力

### 2.1 传输与安全边界

- ADS listener 只监听远端 `127.0.0.1:48765`；SSH forwarding 两端也固定为
  `127.0.0.1`，SSH target 固定为 `IC_Server_Local`。
- bearer token 必需；未认证请求返回 401，且不泄露 request、operation、PID、UID 或
  server instance identity。
- operation registry 固定为 `health`、`capabilities`、`session.inspect` 和
  `schematic.inspect_active`。
- capabilities 明确报告 raw Python、raw AEL 和 write operation 全部不可用。
- 请求、响应、deadline、queue 和 schematic 摘要均有硬上限。

### 2.2 ADS GUI 主线程与只读结构

- dispatcher live probe 的三个值均在同一 ADS GUI thread 返回；后台 caller/worker 与 GUI
  thread 不同，GUI concurrency 固定为 1。
- `health` 返回 `is_pde_app=true`、ADS 2025、PID/UID/user、active workspace 和 server
  identity。
- 最终 live `session.inspect` 返回当前 `SCHEMATIC_WINDOW` 和
  `MyLibrary1_lib:BJT_IV_Gm_PowerCalcs:schematic`。
- 最终 live `schematic.inspect_active` 返回 14 个 instance、5 个 net、322 个 parameter；
  参数摘要按 200 项上限截断并设置 `parameters.truncated=true`。
- Python Console 占据 current window 时，适配层使用 ADS 公开
  `app.find_windows_by_type(WindowType.SCHEMATIC_WINDOW)`：仅当恰好一个 schematic 已打开
  才读取；零个或多个均 fail closed，不切换窗口、不打开设计。
- `pin_count` 在 ADS 2025 已确认入口不足时返回 `null`，符合 M0 协议的非关键字段降级规则。

### 2.3 错误、deadline、串行和生命周期

- live resilience 的六项检查全部通过：401 鉴权拒绝、409 `TARGET_MISMATCH`、400
  `INVALID_REQUEST`、deadline 有界、deadline 后恢复、四个并发 caller 完成。
- 四个并发 `session.inspect` 均由同一 server instance 返回；本地 dispatcher 测试同时证明
  GUI callback 最大并发为 1。
- 100 ms live deadline 本次在 19 ms 内完成；确定性的 queued/running timeout、
  `not_started`/`completion_unknown` 和 timeout 后恢复由本地测试覆盖。
- 旧 instance `089dffd7-1747-4a21-a5f3-a1d8365ccfbe` 已 clean stop；同端口启动新
  instance `fab2b651-eba0-449a-a8cf-e66007155a69`，证明 stop/restart 生命周期闭环。
- Python 3.11 和 3.13 均在 `-W error` 下通过 46/46 个 M0 测试。

## 3. 无副作用证据

最终 live RPC 前后，下列设计/数据文件 SHA-256 完全一致：

| 文件 | SHA-256 |
| --- | --- |
| `BJT_IV_Gm_PowerCalcs.dds` | `eb72c7c684da013818ffbc23546978d07b8bd5727df0be89189fb939c60a1067` |
| `MyLibrary1_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/schematic/sch.oa` | `414612c895aa407e2e1abf3789d00f8326ea2136ac621ebfe8c5ededf2397abd` |
| `MyLibrary1_lib/cell_1/schematic/sch.oa` | `b3be79850e18958be70a4c9fa73e17aaf0ef8948afcc3a5b53ef2e0d4e96db30` |
| `data/BJT_IV_Gm_PowerCalcs.ds` | `30cee0619c84284454f62958d8d97dc68922f3238b8493f52a7e6a8e6321ad7a` |

实现没有调用 workspace/design open、save、update、close、simulation 或 dataset write API。

## 4. 已发现问题

### 4.1 embedded Python 后台线程延迟突发

M0 多次观察到 listener socket 仍监听、Python thread 仍 alive，但短 deadline 请求暂停接收；
Linux thread wait point 为 `futex_wait_queue`。现象与 ADS Console/GUI callback 时序相关，可能
自动恢复；30 秒预算的最终并发测试全部通过，但 5 秒预算曾失败。因此它不是可接受的生产
latency 模型。

M0 已把已知 `NO_ACTIVE_SCHEMATIC` 领域错误改为 GUI callback 内的非抛出 typed result，
避免让预期异常跨越 host callback 边界，但这只能降低风险，不能证明任意 Python 后台线程在
ADS 中长期稳定。

### 4.2 M0 validation error identity 不完整

server 在完整 request 对象赋值前拒绝 target/payload 时，错误 envelope 目前不带
`request_id`/`operation`；严格 `M0Client` 会正确拒绝该 identity mismatch。M0 live 验收使用
单独的有界原始 HTTP helper 读取这两个预期 policy error，没有放宽生产客户端。

M1 必须调整解析层：完成认证并验证 request identity 后，所有后续错误都应回显 identity；并
增加 server/client 端到端测试。此缺陷不影响 M0 的 ADS GUI 可行性结论，但不得进入发布版。

## 5. Dispatcher 生产化决策

### 5.1 `_pde_app` 的定位

`_pde_app.ui.execute_in_main_thread()` 只接受为 ADS 2025 的版本锁定兼容 fallback，不作为稳定
公共契约。适配器必须集中在一个模块、启动时 capability probe、核对实际 GUI thread，并在
任何不匹配时 fail closed。

`_pde_app.get_design_from_window()` 同样集中隔离；能使用公开 API 的部分继续优先使用
`keysight.ads.de`/`keysight.ads.de.app`。

### 5.2 M1 推荐路径

采用“两进程 + Qt GUI adapter”结构：

1. ADS 外部 bridge 进程负责 HTTP/RPC、token、SSH tunnel、schema、deadline、重试、审计和
   artifact；不让这些职责依赖 ADS embedded Python thread。
2. ADS Addon 在 GUI thread 创建 PySide2 `QObject` 和 Qt IPC endpoint；候选为
   `QLocalServer`，若需 TCP 则严格使用 loopback `QTcpServer`。
3. 请求通过 Qt queued signal/slot 或 endpoint event 进入 GUI thread；slot 内只执行固定、
   有界的 ADS adapter，不运行阻塞网络循环。
4. 所有异常必须在 GUI slot 内转换为 typed result；异常对象和 traceback 不跨 Qt/IPC 边界。
5. GUI task 开始后仍禁止通用强制取消；deadline 返回 `completion_unknown` 时，adapter 必须等
   真实 callback 完成后才能接受下一项 GUI work。

### 5.3 M1 前置 spike

在搬迁 M0 代码前，先验证：

- Qt endpoint 在 Console 空闲、schematic/main window 切换和 4 个并发 caller 下持续响应；
- queued slot 的 thread ID 始终等于 ADS GUI thread；
- intentional exception 被 slot 内转换后，下一请求仍正常；
- 100 ms、5 s、30 s deadline 行为和 stop/restart 可重复；
- ADS 退出时 Addon 能关闭 IPC，外部 bridge 能识别 stale session。

只有这些检查通过，才把 Qt 路径定为 M1 的正式 `MainThreadDispatcher`。

### 5.4 降级策略

- Qt probe 失败：GUI operations 标记 unavailable，不回退到任意 Python/AEL 执行。
- `_pde_app` 不存在或 thread identity 不符：拒绝 GUI 请求，保留外部 health、SSH 和
  hpeesofsim/batch 能力。
- 多个 schematic 无唯一目标：返回领域错误，要求显式 target（在 M3 设计），不猜测。
- ADS 版本不在 allowlist：只报告 capability，不自动启用 private adapter。

## 6. M0 到 M1 的交接

M0 的协议边界、安全禁项、客户端、SSH tunnel、结构化结果和 ADS 只读 adapter 可以作为 M1
输入；M0 的 in-process `HTTPServer`、手工 `sys.modules` bootstrap 和后台 Python listener
明确标记为 disposable spike。M1 首项技术验证应是 Qt event-loop IPC，而不是直接整理包结构。
