# ads-bridge-lite 完整计划冻结快照（2026-08-09）

> **非状态源。** 本文件是拆分前 `PLAN.md` 的完整冻结快照，只用于追溯历史任务说明、验收证据和工作记录。
> 当前任务状态、checkbox、认领、依赖和下一任务一律以仓库根目录的 [`PLAN.md`](../../../PLAN.md) 为准；
> 不得编辑本文件中的历史 checkbox，也不得让 agent 在日常接管时完整读取本文件。

> 本文件是跨对话、跨窗口协作的单一事实源。
> 所有工作窗口开始前先读取本文件；完成任务后先补充验收证据，再打勾。
> 最后更新：2026-08-09

## 当前接力状态

| 字段 | 当前值 |
| --- | --- |
| 当前阶段 | M4 前置：持久、安全的 ADS user Addon loader（尚未开始） |
| 当前任务 | M4-00：消除日常 Console bootstrap，同时保持生产 Bridge 的 raw Python/AEL 永久关闭 |
| 当前状态 | PLAN REVIEW；已完成 `virtuoso-bridge-lite` 最终能力对照并扩展路线图，等待用户确认，不得认领或实现 |
| 下一任务 | 用户确认本计划后认领 M4-00；M4-00 通过前不得开始 M4-01 或任何设计写操作 |
| 阻塞 | 人工计划检查点：等待用户确认 M4-00 边界，以及新增 M4A/M4B/M5A 与扩展 M6/M8 的最终产品范围 |
| 活跃认领 | 无；M3-07 已释放 |
| 最近完成 | M3-07 真实 ADS 2025 adapter、fixture/parser 回归与重复 live/CLI 验收；M3 完成 |
| 最近验证 | 双 Python unit 各 204/204；Ruff/format/strict mypy、M1-00/M0、diff、tracked generated-file 与秘密模式检查通过；真实 8/8 checks 与 workspace 七文件哈希不变 |

## 协作协议

### 开始任务前

1. 读取本文件的“当前接力状态”“活跃认领”和目标阶段。
2. 只选择第一个依赖已满足、尚未完成、尚未被认领的任务。
3. 在“活跃认领”表登记任务编号、窗口标识、开始时间和预计修改范围。
4. 一个窗口默认只认领一个任务；需要拆分时先增加新的稳定任务编号。
5. 不同时修改另一个窗口已声明的文件范围；发现重叠时暂停并协调。

### 完成任务时

1. 运行任务定义的验收命令或 live test。
2. 将测试命令、关键结果、产物路径或文档链接写入“验收证据”。
3. 只有验收通过后，才将 `- [ ]` 改成 `- [x]`。
4. 清除对应认领，更新“当前接力状态”和阶段进度。
5. 未通过时保持未勾选，记录 `BLOCKED` 或失败原因；不得用“代码已写”代替验收。

### 状态约定

| 表示 | 含义 |
| --- | --- |
| `- [ ]` | 未开始、进行中或阻塞；以任务内“状态”字段区分 |
| `- [x]` | 验收通过，证据已记录 |
| `状态：IN PROGRESS` | 已被某个窗口认领并正在执行 |
| `状态：BLOCKED` | 当前无法继续，必须写明原因和解除条件 |
| `状态：READY` | 依赖已满足，可以认领 |
| `状态：PLAN REVIEW` | 只允许评审和修改计划；维护者明确确认前不得实现 |
| `状态：DEFERRED` | 已记录但不进入当前依赖链；到指定阶段才允许评估或认领 |

## 活跃认领

| 任务 | 窗口/负责人 | 开始时间 | 修改范围 | 备注 |
| --- | --- | --- | --- | --- |
| 无 | — | — | — | M3 已完成；M4-00 等待用户确认，尚未认领 |

## M2 接力快照

- 接力结论：M1 与 G1-01..G1-03 已全部通过；M2-01..M2-07 已完成并验收，M2-08 已由当前窗口认领。
- 2026-08-09 10:00 +08:00 只读复核发现 ADS 主进程仍在，但
  `/home/userone/ads-bridge-lite-m1-04-20260808-231927/socket/endpoint.sock` 仅剩 owner `userone`、mode
  0600 的 socket 节点，`ss -xlpn` 没有对应 listener，M1 local status 返回 `endpoint_unavailable`。未删除节点、
  未重启 ADS、未部署或加载代码；后续不得把该 stale 节点当成健康 endpoint。
- 最新完整 M1 包位于 `/home/userone/ads-bridge-lite-m1-08-20260809-0040`：runtime/package 0700、
  16 个文件 0600，逐文件 SHA-256 已与本地核对；它可作为 M2 部署输入，不得覆盖正在运行的旧 runtime。
- M1-08 验收时外部 local status 曾在 ADS bundled Python 3.12 上返回 `state=ready`、`ok=true`；该历史结果
  不覆盖上述当前 stale 状态。后续真正需要运行中 ADS 加载全新 Addon 代码时再请求人工操作；M2-02 不需要
  ADS Console。

  ```bash
  ssh IC_Server "PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/home/userone/ads-bridge-lite-m1-08-20260809-0040 \
  /opt/eda/agilent/ADS2025/tools/python/bin/python3.12 -m ads_bridge.cli local status \
  --socket /home/userone/ads-bridge-lite-m1-04-20260808-231927/socket/endpoint.sock \
  --timeout 5 --json"
  ```

- 测试 workspace `/home/userone/Desktop/MyWorkspace_wrk` 的七个关键文件最终 SHA-256 与 M1-00 基线逐项
  一致。M2 不得把 profile/state/runtime 产物写入该 workspace。
- 本地 M2-01 最终门：Python 3.12/3.14 正式 unit 各 84/84、M1-00 各 12/12、M0 各 46/46；正式范围
  ruff lint/format、strict mypy、diff、tracked generated-file 和秘密模式检查均通过。
- `HEAD=origin/master=f88bac5`（`m1 complete`）；M2-01 工作树尚未提交。新对话必须先运行
  `git status --short`，保留已有个人配置、删除项、`.gitignore` 与 `prompt/*` 改动，不得使用 `git add .`、
  restore、reset 或覆盖这些改动。
- M2-02 已新增纯标准库 SSH runner：构造零副作用、远端 argv 精确引用、固定安全 SSH 选项、组合输出上限、
  timeout 终止、jump host 与显式 ControlMaster 建立/检查/关闭。Win32 OpenSSH 10.0p2 普通直连通过，但其
  ControlMaster 为官方未实现功能；Git for Windows OpenSSH 10.2p1 已真实完成 master、两次命令复用和关闭。
- M2-03 只部署到新的 profile/client 隔离目录，不覆盖最新完整 M1 包或运行中旧 runtime；必须回读 digest、
  owner/mode 与 manifest。部署完成不等于运行中 ADS 已加载，真正需要加载时再请求人工操作。
- M2-03 离线实现已完成；用户已于 2026-08-09 11:04 +08:00 批准部署。部署前新增真实 stdin
  回归防护后，当前冻结 bundle 为 19 files、235520 archive bytes，bundle SHA-256
  `0ff661c4283bc02b1932e7fa2eef5feef8b71f853a50ff757d5ae2b6a5954b19`，目标 release 为
  `/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/codex-20260809/releases/`
  `sha256-0ff661c4283bc02b1932e7fa`。首次部署尝试因冻结摘要已变化而在本地前置条件处中止，未执行远端写入。
- M2-03 随后真实部署首次返回 `created`、第二次完整复验返回 `reused`；release/package 为 UID 1000、0700，
  manifest 与 19 个包文件均为 UID 1000、0600，精确 entry set、全部 SHA-256 和 manifest 回读一致，无 staging、
  `__pycache__`、`.pyc` 或 `.pyo` 残留。ADS bundled Python 3.12 在 `PYTHONDONTWRITEBYTECODE=1` 下可从该
  release 直接导入并输出 CLI help；未加载到运行中 ADS，未触碰旧 socket、最新完整 M1 包或测试 workspace。
- M2-04 使用同一 profile-isolated ControlMaster 的 `-O forward/-O cancel`，控制客户端以 `-F none` 排除用户
  forwarding 配置；正式 profile 优先将 `127.0.0.1:<local_port>` 转发到远端 owner-only Unix socket，保留远端
  loopback port 作为旧 M0 兼容目标。既有 TCP live listener 首次与重建均成功，同端口并发启动返回
  `local_port_in_use`，cancel 后端口可重新绑定；master、listener 与临时 control 目录均已清理。
- M2-05 以本地 profile/client 私有原子 `ads-bridge-state/1` 记录 master PID、loopback ports、远端
  PID/UID/`/proc` 启动时钟、Addon instance 与 release identity。真实 probe 绑定 Git master PID 1675 和远端
  `hpeesofde` PID 3366/UID 1000/start ticks 9157，依次命中 current、stale master PID、stale remote process、
  stale local port、恢复 current、stale ControlMaster；全程不清理未知资源，最终临时 state/tunnel/master 均清理。
- M2-06 已完成六命令 lifecycle 编排与真实 ADS 闭环。最终 Addon instance
  `18eee0d8-8a39-4734-a696-c00bd05558ec` 运行于 PID 3366/UID 1000/start ticks 9157；本地 CLI 部署 bundle
  `e9d84eb2776c984d7c9ba8dffc6a0b0ca7d85425c1fd6c83d1e6ea60181e128c`。发现通用 runner 的默认
  `ControlPersist=60` 不适用于跨进程 lifecycle，已使 lifecycle 显式使用 `ControlPersist=yes`，并跨 60 秒 live
  复验 `current`。最终 stop 后 48766、精确 master/ControlPath/state 均无残留，ADS owner-only socket 保持运行。

## 阶段总览

- [x] F0：ADS 2025 可行性调查
- [x] M0：现有 ADS GUI 的只读 RPC 闭环
- [x] H0：M0 交接与新环境迁移准备
- [x] M1：协议、结果模型与本地 Bridge
- [x] M2：SSH tunnel、部署、profile 与生命周期
- [x] M3：session/workspace/schematic 结构化读取
- [ ] M4：第一个安全写闭环
- [ ] M4A：ADS design authoring、library/symbol 与 netlist interchange
- [ ] M4B：ADS layout authoring 与 stream interchange
- [ ] M5：hpeesofsim、netlist 与 dataset 闭环
- [ ] M5A：ADS-native simulation plan、sweep/corner/optimization 与 waveform
- [ ] M6：artifact、日志、timeout、取消与作业恢复
- [ ] M7：X11 窗口观察、截图与模态框恢复
- [ ] M8：安全加固、CLI、Agent skill、文档与发布

### 与 `virtuoso-bridge-lite` 的最终能力对照

这里比较的是最终可完成的用户工作流，不追求复刻 Virtuoso 的模块名、SKILL API 或 Maestro 语义。任何 ADS 等价能力都必须先以
ADS2025 Help、安装源码或隔离 live fixture 证明；ADS 2025 没有可靠公开入口时，允许以有证据的 `NO-GO`/受限实现关闭任务，
不得用 raw Python/AEL、Console 自动化或虚假的兼容层填补差距。

| 参考能力域 | 当前基线 | 本计划最终处理 | 定位 |
| --- | --- | --- | --- |
| local/remote transport、SSH/profile、版本化部署 | M1/M2 已完成 | M4-00 补 ADS 端 autoload；M8-12 补本地登录自启、重连与端到端 restart | ADS 等价覆盖 |
| raw SKILL/`.il`/stdin 任意执行 | 生产通道明确关闭 | D-006 永久禁止；M8-08 只评估完全隔离的 break-glass，并允许 `NO-GO` | 有意不复制 |
| schematic 结构化读取 | M3 已完成 | M8 冻结 schema、兼容矩阵与公开接口 | 已覆盖 |
| schematic create/modify/delete/rename/wire/pin | M4 仅覆盖单参数安全写 | M4A 建立完整 typed authoring、batch change set、save/rollback 与冲突保护 | ADS 等价待实现 |
| symbol 读取、编辑和 schematic→symbol | 未规划 | M4A 增加 symbol schema、terminal order、生成与编辑的 GO/NO-GO | ADS 等价待实现/调查 |
| layout 结构化 geometry/layer/net 与编辑 | 未规划 | M4B 增加 reader、typed geometry mutation、technology/layer/via 验证 | ADS 等价待实现/调查 |
| GDS/XStream 等 stream import/export | 未规划 | M4B 以 ADS 支持的 GDSII/OASIS 能力、stream map、日志、摘要和原子发布实现 | ADS-native interchange |
| library/cell/view CRUD 与 technology binding | M3 只有 catalog 读取 | M4A 增加生命周期、copy/rename/delete、PDK/technology binding 和 overwrite policy | ADS 等价待实现 |
| schematic netlist import/export | M5 只有笼统 generation/staging | M4A 负责设计 interchange；M5 负责可仿真 netlist provenance/staging | ADS-native 分层实现 |
| Maestro/ADE 配置、run/wait、结果 | 未有 ADS 等价配置模型 | M5A 建立 ADS controller/analysis/sweep/corner/optimization typed plan；M5/M6 执行与恢复 | ADS-native，不复制 Maestro API |
| standalone simulator 与并行提交 | M5 已规划单机 `hpeesofsim` | M5/M5A 完成执行语义；M6-11 增加跨 profile/server 调度与 license quota | ADS 等价待实现 |
| dataset、waveform、scalar metric 与大数据 | M5 仅有 DataFrame/CSV summary | M5A 增加 axis/unit/complex/multidimensional schema、metric、slice/export 和大数据策略 | ADS 等价待实现 |
| upload/download、artifact/snapshot/log/provenance | M2 有受限部署传输，M6 有基础 job artifact | M6-08..M6-12 增加产品 facade、sanitization、snapshot bundle、fleet 与端到端 trace | 等价并强化安全 |
| window/screenshot/modal recovery | 参考项目有窗口和 focused snapshot | M7 为 ADS 建立独立观察/恢复通道 | ADS 侧增强 |
| CLI、文档查找、分域 Agent skills、examples | M8 原计划过于笼统 | M8-09..M8-14 增加分域 skills、内置 docs/API finder、golden workflows 和可选能力矩阵 | 产品层待补齐 |

**最终范围解释：** 走完扩展后的 M4..M8，目标是在 ADS 可公开验证的能力范围内达到或超过参考项目的工作流覆盖、可靠性与
Agent 可用性；不会承诺 API 数量逐项相等。生产 raw execution 是明确的安全差异；schematic→Visio、digital import、
Verilog-A 辅助流及其他参考项目特有能力先进入 M8-14 决策矩阵，只有 ADS 用户价值、公开入口和可测试边界同时成立才实施。

---

## F0：ADS 2025 可行性调查

**目标：** 确认 ADS 2025 是否具备实现 AI-native 远程控制桥的关键入口，并选择
GUI、无头设计和仿真三条执行通道。

- [x] F0-01：分析 `virtuoso-bridge-lite` 的执行面、传输面、产物面和知识面
  - 验收证据：
    [迁移指南](../../../docs/virtuoso-bridge-study-and-eda-adaptation-guide.zh-CN.md)
- [x] F0-02：通过 Virtuoso Help MCP 和 ADS 2025 Help MCP 建立能力映射
  - 验收证据：确认 ADS Python Addon、XML-RPC 示例、主线程约束、AEL Process API、
    `keysight.ads.de`、`hpeesofsim` 和 dataset API。
- [x] F0-03：只读探测 `IC_Server_Local` 的 ADS GUI、Python、仿真器、dataset 和 X11
  - 验收证据：ADS PDE 610、bundled Python 3.12、`DISPLAY=:1`、真实 `.ds` 两个
    varblock、首个 DataFrame 为 510×1；`hpeesofsim -o` 在正确环境下可运行。
- [x] F0-04：形成架构、接口矩阵、风险和 M0 验收建议
  - 验收证据：
    [ADS 2025 远程控制桥可行性调查](../../../docs/ads2025-remote-control-feasibility.zh-CN.md)

**阶段验收：** 已通过。

---

## M0：现有 ADS GUI 的只读 RPC 闭环

**目标：** 证明本地客户端可以经 SSH 到达当前 ADS 2025 GUI 进程，在 GUI 主线程中
执行只读操作并返回结构化结果。M0 不修改或保存任何设计。

**阶段约束：**

- server 只监听远端 `127.0.0.1`；
- 不提供任意 Python/AEL 执行；
- 所有 DE/UI 调用串行进入 GUI 主线程；
- 不修改当前 workspace、schematic、layout 或 dataset；
- 当前 ADS 会话的手工 Python Console 操作必须事先向用户明确说明。

- [x] M0-01：冻结 M0 请求/响应与安全边界
  - 状态：DONE
  - 依赖：F0
  - 交付：M0 protocol 草案、操作白名单、错误 schema、payload/deadline 上限。
  - 验收：至少定义 `health`、`capabilities`、`session.inspect`、
    `schematic.inspect_active` 四个只读操作。
  - 验收证据：
    [M0 只读 RPC 协议与安全边界](../../../docs/m0-protocol-and-safety.zh-CN.md)；8 个 JSON
    示例均通过 PowerShell `ConvertFrom-Json` 校验；四个操作、loopback/token、安全禁项、
    64 KiB 请求、512 KiB 响应和 30 秒 deadline 硬上限均已检查。
- [x] M0-02：实现最小 ADS Python Addon server
  - 状态：DONE
  - 依赖：M0-01
  - 交付：可在 ADS Python Console 临时加载的 server；后续可封装为 Addon。
  - 验收：启动后仅监听 loopback；重复启动不产生第二个 listener；stop 后端口消失。
  - 验收证据：
    [M0 server spike](../../../spikes/m0/ads_bridge_m0_server.py)、
    [临时 Console 加载说明](../../../spikes/m0/README.md)和
    [标准库测试](../../../tests/m0/test_addon_server.py)；Python 3.11/3.13 分别在
    `-W error` 下通过 11/11。测试确认仅绑定 `127.0.0.1`、同配置重复 start 复用同一
    instance、不同配置拒绝替换、stop 后端口关闭、同端口 restart 获得新 instance。
- [x] M0-03：实现并隔离 `MainThreadDispatcher`
  - 状态：DONE
  - 依赖：M0-02
  - 交付：对 `_pde_app.ui.execute_in_main_thread()` 的单点封装、能力探测和结果信箱。
  - 验收：连续调用返回结构化值；异常可回传；非 GUI thread 不直接调用 DE API。
  - 进行中证据：
    [dispatcher spike](../../../spikes/m0/main_thread_dispatcher.py)、
    [live probe](../../../spikes/m0/live_dispatcher_probe.py)和
    [dispatcher tests](../../../tests/m0/test_main_thread_dispatcher.py)；Python 3.11/3.13 下 M0
    全部测试各 18/18 通过，`_pde_app` 仅存在于 dispatcher 单点封装。
  - 解除记录：传输和文件权限问题均已解除；已将核对过 SHA-256 的三个 probe 文件放入
    `userone` 私有 runtime `/home/userone/ads-bridge-lite-m0-03-20260807-1702`。当前仅等待
    用户在已重启的 ADS Python Console 执行事先说明的只读启动片段。
  - 验收证据：ADS Python 3.12.2 live probe 返回 `ok=true`；三个结构化值 `[1,2,3]`
    均由 GUI thread `140502838799808` 执行，caller thread 为 `140501717771840`；预期
    `ValueError("m0-dispatcher-probe")` 被结构化为 `DispatcherTaskError`；四项 checks 全为
    `true`，`result_file_written=true`。
- [x] M0-04：实现最小客户端和临时 SSH tunnel
  - 状态：DONE
  - 依赖：M0-01、M0-02
  - 交付：本地只读 smoke client；此阶段不要求完整 SSH abstraction。
  - 验收：客户端只能通过 SSH local forwarding 访问远端 loopback listener。
  - 验收证据：[M0 client/tunnel](../../../spikes/m0/m0_client.py)、
    [smoke client](../../../spikes/m0/smoke_client.py)、
    [live SSH probe](../../../spikes/m0/live_ssh_tunnel_probe.py)和
    [tests](../../../tests/m0/test_m0_client.py)；Python 3.11/3.13 下 M0 各 30/30 通过。
    真实 probe 经本地 `127.0.0.1:54836` 到远端 `127.0.0.1:34837`，HTTP 200、
    `ok=true`；SSH target 固定为 `IC_Server_Local`，未写远端文件，临时进程已清理。
- [x] M0-05：在当前 ADS 会话完成 `health` 与 `capabilities` live test
  - 状态：DONE
  - 依赖：M0-03、M0-04
  - 验收：返回 `is_pde_app=True`、ADS version、PID、UID、active workspace、协议版本和能力集。
  - 进行中证据：[ADS runtime](../../../spikes/m0/ads_runtime.py)、更新后的
    [M0 server](../../../spikes/m0/ads_bridge_m0_server.py)、
    [live ADS smoke](../../../spikes/m0/live_ads_smoke.py)和
    [runtime tests](../../../tests/m0/test_ads_runtime.py)；ADS Help 确认 `is_pde_app()`、
    `workspace_is_open()`、`get_active_workspace()` 是当前 PDE 的只读入口；Python 3.11/3.13
    下 M0 各 36/36 通过。
  - 阻塞记录：已部署到
    `/home/userone/ads-bridge-lite-m0-05-20260807-172511`，并准备 mode `0600` 的远端
    ephemeral token。用户已成功 bootstrap；真实 tunnel、认证和 `capabilities` 均通过。
    首个 `health` 在 ADS 内返回结构化失败；Console 诊断确认 bridge/dispatcher 线程仍 alive，
    根因是运行时没有文档旧示例中的 `de.get_active_workspace()`。ADS Help 模块索引和官方
    2025 示例确认实际 API 为 `de.active_workspace()`；修正版已部署到新 runtime。等待 Console
    停止旧实例并从新 runtime 重启；用户已完成，agent 随后直接重新执行 live RPC。
  - 验收证据：修正版 server instance
    `b2253d34-66d4-4f9c-93dc-6e19a8b65ede`；连续 3 次独立 SSH tunnel smoke 均
    `ok=true`，返回 `is_pde_app=true`、ADS `2025`、PID 40087、UID 1000、用户
    `userone`、active workspace `MyWorkspace1_wrk`（`/home/userone/MyWorkspace1_wrk`）。
    dispatcher available、queue 8、GUI concurrency 1；两端 loopback、bearer required、
    raw Python/AEL/write 均 false。
- [x] M0-06：完成 session 与 active schematic 的只读检查
  - 状态：DONE
  - 依赖：M0-05
  - 验收：返回当前窗口类型、LCV 名称、instance/net/parameter 摘要；远端设计文件无变化。
  - 进行中证据：[ADS runtime](../../../spikes/m0/ads_runtime.py)、
    [M0 server](../../../spikes/m0/ads_bridge_m0_server.py)、
    [live read-only probe](../../../spikes/m0/live_ads_readonly.py)和
    [runtime tests](../../../tests/m0/test_ads_runtime.py)；固定 session/schematic handler、稳定
    `NO_ACTIVE_SCHEMATIC` 错误和排序/有界摘要已实现，Python 3.11/3.13 各 42/42 通过。
    已部署新 runtime `/home/userone/ads-bridge-lite-m0-06-20260807-175226`，目录 `0700`、
    三文件 `0600`，上传回读及最终文件 SHA-256 一致。等待 ADS Console 切换 listener 后执行
    真实 session/schematic RPC 和设计文件无变化核验。用户已切换 listener；新 instance
    `9ccec285-a4cb-4bfe-8365-811ed0b9a642` 的 live `session.inspect` 返回
    `is_pde_app=true`、workspace `MyWorkspace1_wrk` 和 `MAIN_WINDOW`；schematic 调用稳定返回
    `NO_ACTIVE_SCHEMATIC`。已记录 workspace 内两个 `sch.oa` 的验收前 SHA-256，等待将已有
    schematic 窗口切为当前窗口后重试。用户切换后，重试在进入 ADS API 前的
    `capabilities` 即超时；listener 仍在 `127.0.0.1:48765`、backlog 为 2，两个新增 Python
    线程均处于 `futex_wait_queue`。两个 `sch.oa` 的 SHA-256 复核与基线完全一致。
  - 验收证据：最终 instance `fab2b651-eba0-449a-a8cf-e66007155a69` 返回当前
    `SCHEMATIC_WINDOW`、LCV `MyLibrary1_lib:BJT_IV_Gm_PowerCalcs:schematic`、14 个
    instance、5 个 net 和 322 个 parameter；200 项参数上限触发
    `parameters.truncated=true`。两个 `sch.oa` 与 `.ds`/`.dds` 在最终 RPC 前后 SHA-256
    完全一致。
- [x] M0-07：验证错误、deadline、串行和 clean shutdown
  - 状态：DONE
  - 依赖：M0-05
  - 验收：无副作用错误结构化返回；请求串行；client timeout 不造成重复执行；server 可干净停止。
  - 验收证据：[live resilience probe](../../../spikes/m0/live_ads_resilience.py)、
    [dispatcher tests](../../../tests/m0/test_main_thread_dispatcher.py)、
    [server/runtime tests](../../../tests/m0/test_ads_runtime.py)。最终 live 6/6 checks 通过：401、
    `TARGET_MISMATCH`、非法 payload、deadline bounded、deadline 后恢复、4 个并发 caller
    全部完成；100 ms 请求在 19 ms 内完成。确定性的 queued/running timeout、
    `completion_unknown`、无重复执行和串行由本地测试覆盖。旧 instance
    `089dffd7-1747-4a21-a5f3-a1d8365ccfbe` clean stop，同端口启动最终新 instance；
    Python 3.11/3.13 各 46/46 通过。
- [x] M0-08：记录 M0 结论并决定 dispatcher 生产化路径
  - 状态：DONE
  - 依赖：M0-06、M0-07
  - 验收：明确 `_pde_app` 是否可接受、Qt queued signal 是否需要验证、已知版本风险与降级方案。
  - 验收证据：[M0 验收结果与 dispatcher 决策](../../../docs/m0-results-and-dispatcher-decision.zh-CN.md)。
    `_pde_app` 仅作为 ADS 2025 版本锁定 fallback；M1 必须先验证 Qt event-loop IPC/queued
    GUI slot。生产架构采用 ADS 外部 bridge + GUI-thread Qt thin adapter；Qt/private API
    不可用时 fail closed，不回退到任意 Python/AEL。

**M0 阶段验收门：**

- [x] G0-01：现有 ADS GUI 内返回 `is_pde_app=True` 的结构化 health
- [x] G0-02：只读读取当前 workspace、window 和 schematic 摘要
- [x] G0-03：listener 仅绑定 loopback，SSH tunnel 外不可达
- [x] G0-04：错误、deadline、串行和 stop/restart 行为有证据
- [x] G0-05：确认 M0 没有修改远端设计和数据文件

---

## H0：M0 交接与新环境迁移准备

**目标：** 把 M0 从“当前对话和机器上已经完成”转换为“新本地电脑和新 ADS 服务器可以按
明确基线恢复并接续 M1”。H0 不修改 ADS 设计，也不启动 M1 实现。

- [x] H0-01：建立仓库入口和阅读顺序
  - 状态：DONE
  - 交付：根 [`README.md`](../../../README.md)，明确项目状态、文档地图、本地验证和安全边界。
- [x] H0-02：建立 M0→M1 任务交接
  - 状态：DONE
  - 交付：[`docs/m0-to-m1-handoff.zh-CN.md`](../../../docs/m0-to-m1-handoff.zh-CN.md)，明确
    可复用/不可生产化内容、R-010/R-011/R-012、M1-00 输入与验收条件。
- [x] H0-03：建立新电脑/服务器迁移和配置清单
  - 状态：DONE
  - 交付：[`docs/new-pc-and-server-migration.zh-CN.md`](../../../docs/new-pc-and-server-migration.zh-CN.md)、
    [迁移变量示例](../../../config/migration-values.example.env)、
    [Help MCP 配置示例](../../../.codex/config.example.toml)和 `.gitignore`。
  - 约束：示例不包含秘密；M0 不自动读取迁移变量；正式 profile loader 仍属于 M2。
- [x] H0-04：验收交接包
  - 状态：DONE
  - 验收证据：Python 3.11/3.13 在 `-W error` 下各 46/46；`git diff --check` 通过；本次
    新增/更新 Markdown 相对链接全部存在；交接文件未命中 private key、Bearer literal 或
    32+ 字符硬编码 token 模式。
- [x] H0-05：冻结 Git 基线并完成新环境联合验收
  - 状态：DONE
  - 依赖：H0-01..H0-04
  - 交付：维护者审查当前全部 M0/H0 diff，移除 Git 已跟踪的 `__pycache__/`/`*.pyc` 生成物，
    创建并推送明确 commit，建议添加 annotated `m0-complete` tag；迁移时完成手册 D-01..D-09
    并在本计划记录新环境证据。
  - 验收：新电脑从远端获取同一 commit/tag、工作区干净、M0 测试通过；新服务器的 SSH、
    ADS/许可、GUI/Python/Qt、Help MCP、loopback/token 和测试 workspace 检查全部通过。
  - 当前进展：
    - [x] 审查并冻结本地 M0/H0 变更，包含 `configure-ads2025-linux` skill；秘密模式检查通过。
    - [x] 从 Git 基线移除 28 个已跟踪 `.pyc`，并在禁止生成 pyc 的模式下完成双版本回归。
    - [x] 新电脑 `HEAD=origin/master=94ccc5bf66776a8de2e080fc5287eefcd0c8d815`；明确 commit 已可获取。
    - [x] 维护者接受迁移期个人配置变更不阻塞验收，且不强制创建 `m0-complete` tag；
      `HEAD` 与 `origin/master` 一致即作为本次 D-01 基线。
    - 新环境联合验收（2026-08-08，SSH alias `IC_Server`）：
      - [x] D-01 Git 基线：commit 与 `origin/master` 一致；维护者明确接受现存个人配置变更和
        HEAD 无 tag，不按严格 clean/tag 条件阻塞开发。
      - [x] D-02 本地测试：Python 3.12.10 与 3.14 均在 `-W error` 下 46/46；记录为相对旧
        3.11/3.13 基线的兼容扩展。
      - [x] D-03 SSH/SCP：BatchMode 连接、直接 `scp`、loopback tunnel probe 均通过；传输前后
        5 个 runtime 文件 SHA-256 一致。
      - [x] D-04 ADS/许可：RHEL 9.7 上 ADS 2025/PDE 610 正常启动，`lmgrd`/`agileesofd`
        v11.19.2 均 UP，`ads-lmgrd-2025.service` 已 enabled；服务器重启恢复未验证，
        `redhat-lsb-core`/`lsb_release` 缺失且有一个旧 `ads-lmgrd.service` not-found/failed 记录，
        但维护者接受为非阻塞环境债务。厂商脚本检查确认它只影响旧 Linux 版本拒绝逻辑和告警输出。
      - [x] D-05 GUI/Python：X11 `DISPLAY=:1`、bundled Python 3.12.2、Qt 5.15.10、
        `is_pde_app=true`；private dispatcher live probe 全部通过。
      - [x] D-06 Help/参考项目：ADS 2025 Help 与 Virtuoso IC25 MCP 真实检索通过；参考项目新路径
        `D:\Users\Administrator\Documents\GitHub\virtuoso-bridge-lite` 存在，HEAD 为 `a04d335`。
      - [x] D-07 安全：新 token 为 0600 且未输出；listener 仅绑定 `127.0.0.1:48765`；
        固定只读注册表、鉴权失败和秘密模式扫描均通过。
      - [x] D-08 测试设计：用户明确授权 `/home/userone/Desktop/MyWorkspace_wrk`；live 前后 7 个
        关键 OA/design/dataset 文件 SHA-256 逐项一致。
      - [x] D-09 计划接力：本记录已固化新环境证据；H0 关闭并认领 M1-00。

**H0 阶段验收门：**

- [x] GH0-01：任务交接、环境需求、配置盘点和恢复步骤均已形成版本化文档
- [x] GH0-02：交接包通过双 Python 回归、文档链接和秘密模式检查
- [x] GH0-03：维护者接受 `HEAD=origin/master` 和现存个人配置状态为本次可恢复基线
- [x] GH0-04：新 ADS 服务器按维护者验收口径通过迁移手册 D-01..D-09

---

## M1：协议、结果模型与本地 Bridge

**目标：** 将 M0 spike 生产化为可单元测试的 Python 包和本地模式。

- [x] M1-00：验证 Qt event-loop IPC、queued GUI slot、异常后恢复与窗口切换稳定性
  - 状态：DONE
  - 认领：当前窗口/Codex，2026-08-08 21:56 +08:00
  - 边界：只建立 disposable spike、无设计写入；不建立正式 `src/ads_bridge` 包，不启动 M1-01。
  - 验收证据：[M1-00 Qt event-loop IPC 验收结果](../../../docs/m1-00-qt-ipc-results.zh-CN.md)。
- [x] M1-01：建立 `src/ads_bridge` 包、测试目录和开发配置
  - 状态：DONE
  - 验收证据：Python 3.12/3.14 各 4/4；fresh import 无文件写入、网络、子进程或额外线程；
    双版本 wheel 构建成功且仅含正式 skeleton、类型标记和 dist-info，运行时依赖为空。
  - 边界：只建立正式 package/test/tooling 骨架和无副作用 import 门；协议实现属于 M1-02。
- [x] M1-02：实现版本化 protocol、request ID、操作注册表和 schema 校验
  - 状态：DONE
  - 验收证据：正式 `ads-bridge/1` 七字段 request envelope、canonical lowercase UUID、
    不可变四操作 registry、target/payload exact schema 与 JSON/大小/深度/string/deadline 上限已实现；
    R-011 后置校验错误均保留合法 identity。Python 3.12/3.14 各 19/19，ruff/format/strict mypy 通过。
  - 边界：只冻结协议 envelope、request ID、操作注册与 schema 校验；统一结果/错误模型属于 M1-03。
- [x] M1-03：实现统一 `ExecutionResult`、`HealthReport`、`CapabilityReport` 和错误分类
  - 状态：DONE
  - 验收证据：success/failure/timed-out 与 `not_started/completed/completion_unknown` 不变量、
    9 字段响应 envelope、稳定 error layer/category/retryability、health/capability exact schema 已实现；
    Python 3.12/3.14 各 32/32，ruff/format/strict mypy、diff、生成物和秘密模式检查通过。
  - 边界：只建立 transport-neutral 结果、报告和错误语义；Qt lifecycle 属于 M1-04，client 属于 M1-05。
- [x] M1-04：生产化 Addon lifecycle 与 `MainThreadDispatcher`
  - 状态：DONE
  - 边界：只生产化 ADS 内 Qt endpoint lifecycle、queued GUI dispatch 与异常边界；外部 client 属于 M1-05。
  - 验收证据：Python 3.12/3.14 各 42/42，ruff/format/strict mypy 通过；正式包已部署到
    `/home/userone/ads-bridge-lite-m1-04-20260808-231927`，0700/0600 权限与逐文件 SHA-256 已核对。
  - 两轮真实 ADS probe 均通过 capability/start/duplicate start、GUI queued slot identity、协议/异常/
    deadline/oversized-response/recovery；explicit stop/idempotent stop/restart 通过，socket 0600、父目录 0700，
    测试 workspace 聚合 SHA-256 始终为 `8b8804cc2c1b4101b530b764657bd2be81dfcd5e14790a5976adfe9bbc1127aa`。
- [x] M1-05：实现 loopback `AdsClient.local()`
  - 状态：DONE
  - 边界：只实现本机 Unix socket client、严格 request/response identity 与 transport error；SSH/profile 属于 M2，
    payload/deadline/队列/并发上限扩展属于 M1-06。
  - 验收证据：新增 `client.py` 与显式公共 API；验证 socket parent owner/mode、node type/owner/mode、
    Linux `SO_PEERCRED` peer UID，严格单帧 UTF-8 JSON、duplicate/non-finite/size/schema/identity fail closed。
  - Python 3.12/3.14 各 49/49，ruff lint/format 与 strict mypy 通过；ADS 自带 Python 3.12.2 正式
    `AdsClient.local()` live probe 六项全真，成功与 `ADS_API_ERROR` failure 均保留 identity，workspace 哈希不变。
- [x] M1-06：实现 payload、deadline、队列和并发上限
  - 状态：DONE
  - 边界：扩展正式 client 请求参数并为 Qt endpoint 增加有界 pending admission；不实现 M1-07 request-ID
    去重/缓存或 M2 SSH/profile。
  - 验收证据：`AdsClient.call()` 支持按 registry 严格验证的 payload/deadline；endpoint 固定最多 16 个
    并存连接、8 个 pending 请求和 1 个 GUI handler。Python 3.12/3.14 各 53/53，ruff lint/format 与
    strict mypy 通过。ADS Python 3.12 live probe 验证 payload 到达 handler、running deadline 保留
    `completion_unknown`、12 个 follower 确定性得到 8 success + 4 identity-valid `QUEUE_FULL`，持有
    16 个连接时第 17 个被拒绝，GUI handler concurrency 恒为 1；socket/探针为 0600，父目录 0700，
    测试 workspace 七个基线文件 SHA-256 逐项不变。
- [x] M1-07：用 fake dispatcher/server 覆盖协议、异常、timeout 和重复请求测试
  - 状态：DONE
  - 边界：为固定 request envelope 实现有界 request-ID 去重/最终响应缓存，并以离线 fake
    dispatcher/server 覆盖端到端边界；不实现 M1-08 CLI 或 M2 SSH/profile。
  - 验收证据：128-entry instance-local cache 对规范化 request fingerprint 执行单次 admission；相同 ID
    queued/running 返回 `REQUEST_IN_PROGRESS`，完成后重放 `replayed=true`，不同请求返回
    `REQUEST_ID_CONFLICT`，容量只被 active 请求占满时返回 `QUEUE_FULL`，完成项按有界 LRU 顺序淘汰。
    `AdsClient.call()` 支持显式 request ID；fake server 使用正式 codec、dispatcher 和 cache 覆盖 post-identity
    protocol error、handler exception、queued/running timeout、in-progress/replay/conflict、capacity eviction 与
    oversized-response replay，handler 单次执行。Python 3.12/3.14 各 60/60，ruff/format/strict mypy 通过。
- [x] M1-08：提供 `ads-bridge local status` 与 JSON 输出
  - 状态：DONE
  - 边界：只提供显式 local socket 的只读状态探测和稳定 JSON/exit code；不实现 M2 profile、SSH、部署或
    Addon 自动加载。
  - 验收证据：新增 `ads-bridge` console entry point 与 `local status --socket ... [--json]`；固定
    `ads-bridge-local-status/1` schema，ready/unavailable/invalid response/health failure/config error 状态和
    0/1/2 exit code。离线覆盖 exact JSON、人类输出和安全错误封送；新 runtime
    `/home/userone/ads-bridge-lite-m1-08-20260809-0040` 为 0700，16 个文件为 0600 且逐项 SHA-256 一致。
    ADS bundled Python 3.12 对现有 endpoint 的真实 CLI 返回 `state=ready`、handler/slot/gui thread 均为
    `140185037868480`。Python 3.12/3.14 各 67/67，ruff/format/strict mypy、diff、生成物与秘密检查通过；
    workspace 七个基线文件哈希不变。

**M1 阶段验收门：**

- [x] G1-01：无需真实 ADS 的单元测试覆盖核心协议和状态机
- [x] G1-02：真实 ADS local smoke test 可重复通过
- [x] G1-03：导入包无网络、进程和文件写入副作用

---

## M2：SSH tunnel、部署、profile 与生命周期

**目标：** 支持从任意本地机器安全到达远端 ADS 会话，并可发现、启动、停止和恢复状态。

- [x] M2-01：实现配置发现、环境变量和大小写敏感 profile
  - 状态：DONE
  - 认领：当前窗口/Codex；2026-08-09 09:37 +08:00
  - 边界：只实现无副作用的配置/profile 解析、来源优先级、大小写隔离和验证；不实现 M2-02 SSH runner、
    M2-03 部署或 M2-06 lifecycle CLI。
  - 验收证据：新增 [`config.py`](../../../src/ads_bridge/config.py) 和 [`test_config.py`](../../../tests/unit/test_config.py)；
    配置发现固定为显式路径、`ADS_BRIDGE_CONFIG`、向上相关 `.env`、用户级 `.env`、无文件五级，进程环境
    字段覆盖文件字段但不修改 `os.environ`。命名 profile 使用精确大小写后缀且不回退默认/其他大小写；
    `scope_key` 在大小写不敏感文件系统上仍隔离 `Lab`/`lab`。严格覆盖 64 KiB/UTF-8/duplicate/unknown key、
    SSH target/user、端口、绝对 POSIX path 和 runtime/workspace/install-root 隔离。
  - 验收命令：Python 3.12.10/3.14 正式 unit 各 84/84，M1-00 各 12/12，M0 各 46/46；
    `uvx --offline ruff check src tests/unit`、`ruff format --check`、项目约束 mypy 1.20.2 strict、
    `git diff --check`、tracked generated-file 与秘密模式检查均通过。全仓 `ruff check .` 仍报告 35 个冻结
    M0/M1 spike 既有告警，本任务未改写这些历史证据。
  - 远端只读观察：现有 ADS 进程仍在，但交接 socket 当前为无 listener 的 stale 节点；M2-01 未进行任何
    远端写入、部署、进程控制或 ADS Console 操作。
- [x] M2-02：实现 SSH runner、jump host 和 ControlMaster 复用
  - 状态：COMPLETE；2026-08-09 10:37 +08:00
  - 边界：只实现无 shell 的 SSH argv、jump host、ControlMaster 建立/检查/关闭与有界命令结果；不实现
    M2-03 部署、M2-04 forwarding、远端 state 或 lifecycle CLI。
  - 验收证据：Python 3.12.10/3.14 正式 unit 各 99/99，M1-00 各 12/12，M0 各 46/46；正式范围 ruff
    lint/format、mypy 1.20.2 strict（32 files）、diff、tracked generated-file 与秘密模式检查通过。全仓 ruff
    仍只有冻结 M0/M1 spike 的既有 35 项。
  - 真实只读 SSH：Win32 OpenSSH 10.0p2 普通直连固定 `printf` 返回 0；该客户端虽解析 ControlMaster，实际
    按官方未实现限制返回 `getsockname failed: Not a socket`。显式选择 Git for Windows OpenSSH 10.2p1 后，
    master 建立、`-O check`、固定 `printf`、`id -u`（1000）、再次 check 和 `-O exit` 全部成功，无远端写入。
  - 诊断清理备注：一次兼容性探针遗留 Git SSH PID 30920，已按 executable、parent PID、启动时间三重确认；
    精确 `Stop-Process` 未能结束，因此未用更强或更宽的命令重试；其后进程已自行退出，最终 SSH 进程数为 0。
- [x] M2-03：实现 Addon/server 文件部署与远端 client/profile 隔离目录
  - 状态：COMPLETE；2026-08-09 11:13 +08:00
  - 边界：实现新隔离目录、部署 manifest、owner/mode/digest 回读与幂等发布；不建立 M2-04 forwarding，
    不实现 M2-05 state/lifecycle，不覆盖现有 runtime，也不要求运行中 ADS 加载新代码。
  - 验收证据：新增确定性 `ads-bridge-deployment/1` manifest/tar、profile/client/content 三层隔离布局、逐目录
    0700/UID 验证、staging 全 entry/mode/digest 复验和 `mv -T -n` 发布；二次部署仅在完整复验后返回 reused。
    部署前补齐有 stdin 时显式 `StdinNull=no` 的真实 OpenSSH 边界及回归测试。Python 3.12.10/3.14 unit 各
    105/105，M1-00 各 12/12、M0 各 46/46；正式 ruff lint/format、mypy 1.20.2 strict（34 files）、diff、
    tracked generated-file 与秘密扫描通过；全仓 ruff 仍只有冻结 M0/M1 spike 的既有 35 项。
  - live 证据：用户明确授权后，经 Git OpenSSH ControlMaster 部署 19-file/235520-byte bundle；bundle SHA-256
    `0ff661c4283bc02b1932e7fa2eef5feef8b71f853a50ff757d5ae2b6a5954b19`，archive SHA-256
    `7b11e33def7ee0d8a1594739d148af94b29daea8b10c4839c5335c6cd2392451`。首次 `created`、第二次 `reused`，
    `/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/codex-20260809/releases/`
    `sha256-0ff661c4283bc02b1932e7fa` 的 manifest、entry set、UID/mode 与全部 SHA-256 独立回读通过；staging
    为空且无缓存/字节码，ADS bundled Python 3.12 只读导入/CLI help 通过，ControlMaster 关闭且本地无 SSH 残留。
- [x] M2-04：实现 local port forwarding 和端口冲突处理
  - 状态：COMPLETE；2026-08-09 11:28 +08:00
  - 边界：只实现显式 loopback local forwarding、就绪/身份检查和稳定端口冲突错误；不写 M2-05 state，
    不实现 lifecycle CLI，不加载 ADS 新代码。
  - 验收证据：新增 [`forwarding.py`](../../../src/ads_bridge/forwarding.py) 与专项 unit；构造无副作用，端口只允许
    loopback 两端，master 固定清空用户 forwarding，forward/cancel 控制客户端用 `-F none` 和精确 ControlPath，
    同对象 start/stop 幂等、端口预占在 SSH 前失败、超时/请求/清理错误均稳定脱敏。Python 3.12.10/3.14 unit
    各 113/113、M1-00 各 12/12；M0 各 46/46（并行运行旧固定端口套件时 3.14 曾受 3.12 连接竞争出现一次
    `WinError 10053`，单独复跑 46/46），正式 ruff lint/format、mypy 1.20.2 strict（36 files）、diff、generated
    与秘密扫描通过；全仓 ruff 仍为冻结 spike 的既有 35 项。
  - live 证据：Git OpenSSH ControlMaster 真实建立 `127.0.0.1:48766` → IC_Server `127.0.0.1:48765`；首次
    listener 与 cancel 后重建均可连接，同端口第二对象稳定返回 `local_port_in_use`，cancel 后可立即重新 bind；
    最终 local listener、SSH 进程、ControlPath 和临时 probe/control 目录均为零，未要求 ADS 加载新代码。
  - M2-06 接力修正：正式 M1 Addon 使用 `QLocalServer` Unix socket，因此 forwarding 新增
    `127.0.0.1:<local_port>` → remote streamlocal socket，并在 profile 同时含 socket/legacy port 时优先 socket；
    旧 TCP live 证据保留为兼容路径，正式 streamlocal live 证据随 M2-06 记录。
- [x] M2-05：实现 state 文件、stale PID/port 检测和远端 UID/PID 身份校验
  - 状态：COMPLETE；2026-08-09 11:46 +08:00
  - 边界：实现 profile/client 隔离的私有原子 state、严格 schema 与 local/remote identity 只读检查；不实现
    M2-06 lifecycle CLI，不清理未知 PID、端口、ControlPath 或远端文件，不加载 ADS 新代码。
  - 验收证据：新增 [`state.py`](../../../src/ads_bridge/state.py) 与专项 unit；profile/client 隔离布局、无副作用构造、
    POSIX owner/mode 与 symlink/reparse 防护、64 KiB 严格 JSON schema、no-follow fd/inode/size 回读、同目录独占
    temp+fsync+`os.replace`、替换失败保留旧 state、精确 clear 均通过。state capture 交叉验证 health、master PID、
    loopback listener 和远端 `/proc/<pid>` owner/start ticks；inspect 无清理地分类 absent/current 与五类 stale/unreachable。
  - live 证据：Git master PID 1675、local 48766、远端 `hpeesofde` PID 3366/UID 1000/start ticks 9157 真实绑定；
    current→stale master PID→stale remote process→stale local port→current→stale ControlMaster 顺序全部命中，随后
    state、listener、master、ControlPath 和临时目录全部清理。Python 3.12.10/3.14 unit 各 121/121、M1-00 各
    12/12、M0 各 46/46；正式 ruff/format、mypy 1.20.2 strict（38 files）、diff、generated/秘密扫描通过；
    全仓 ruff 仍只有冻结 spike 的既有 35 项。
- [x] M2-06：实现 `init/start/stop/restart/status/profile` CLI
  - 状态：COMPLETE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 11:46 +08:00
  - 边界：编排已完成的 profile/SSH/deploy/forward/state/local client，提供稳定 JSON/exit code；不扩大协议操作，
    不自动清理未知 stale 资源。先完成离线与无需 ADS 的 live 验证，只有运行中 ADS 必须加载新 Addon 时才请求人工操作。
  - 实现证据：新增 `lifecycle.py`、顶层六命令 CLI、`ForwardedAdsClient` 与 9 项 lifecycle 专项回归；构造/profile
    零副作用且不报告 token/config path，absent/current/stale、health identity、stop/restart、未知 master 所有权和失败
    cleanup 均覆盖。发现并修复 `-O exit` 返回到 ControlPath 删除之间的竞态：只等待本次明确拥有的精确节点有界消失，
    不 unlink stale 节点。真实 live 又发现 60 秒默认 `ControlPersist` 会令跨进程 state 变 stale，已让 lifecycle 显式
    使用 `ControlPersist=yes`，通用 runner 仍保留 60 秒默认；跨旧失效窗口 70 秒后的独立 `status` 仍为 current。
  - ADS live：bytecode-safe bootstrap 在 GUI thread `139969232563648` 启动 instance
    `18eee0d8-8a39-4734-a696-c00bd05558ec`；PID 3366/UID 1000/start ticks 9157，socket
    `/home/userone/.local/share/ads-bridge/runtimes-m2-06-20260809-1220/socket/endpoint.sock` 为 userone/0600。
    ADS 实际加载 release `sha256-d6756e1948b40cdbcc0752f7`，加载后仍无 `__pycache__/.pyc/.pyo`；后续仅修改
    本地 SSH/lifecycle 编排，当前部署 release 为 `sha256-e9d84eb2776c984d7c9ba8df`，完整 bundle
    `e9d84eb2776c984d7c9ba8dffc6a0b0ca7d85425c1fd6c83d1e6ea60181e128c`，同样无字节码残留。
  - 生命周期序列：`start=started → start=already_started → status=current →` 跨 70 秒 `status=current →`
    `restart=restarted → status=current → stop=stopped → stop=already_stopped → status=absent`。restart 后 master
    PID 1376，远端 ADS identity 与 instance 全程一致；最终 48766 listener、精确 SSH process/master、ControlPath、
    state 全部为零，远端 Addon socket 按边界继续运行。
  - 最终门：Python 3.12.10/3.14 unit 各 139/139、M1-00 各 12/12、M0 各 46/46；`ruff check`、format、
    mypy 1.20.2 strict（40 files）、`git diff --check`、tracked generated-file 与秘密模式扫描通过；全仓 Ruff 的
    既有 35 项仍全部位于冻结的 M0/M1 spike 与历史验收目录。README 已记录 immutable release 的 bytecode-safe
    ADS 加载要求。
- [x] M2-07：验证重复启动、ADS 未运行、Addon 未加载、SSH 断开和 stale state
  - 状态：DONE
  - 认领：当前窗口/Codex；2026-08-09 13:45 +08:00
  - 边界：验证 M2-06 lifecycle 在重复调用、endpoint 不可用、SSH transport failure 和各类 stale identity 下
    的稳定 JSON/exit code、精确 owned-resource cleanup 与 fail-closed 行为；不停止运行中 ADS、不自动删除未知
    PID、listener、ControlPath、state 或远端文件。优先用离线 fake 和隔离 client/port/state live 场景完成。
  - 进行中证据：新增五类 stale × `start/status/stop/restart` 零变更矩阵、current 后 Addon 消失保留 transport/state、
    复用既有 master 时只取消本次 forward 的专项测试；Python 3.12/3.14 lifecycle 12/12、deployment+lifecycle
    18/18，专项 Ruff 通过。live 中不存在远端用户稳定返回 `deployment_failed` 且无本地残留；不存在 socket
    稳定返回 `addon_unavailable`，随后 `status=absent`、`stop=already_stopped` 且零残留。
  - 发现并修复新 owned staging/release 写入后立即只读复验的瞬时 `remote_content_mismatch`：现场 entry/mode/owner/
    SHA-256 后续全部一致；现在仅对本次明确创建的对象最多执行 3 次、间隔 50 ms 的只读复验，既有 release、SSH
    failure 和持续不一致仍 fail closed。修复后新 bundle
    `b5a97b41b283105b60905a1e97980a4a22ed53c836c55a81930f101d58a3d622` 真实 `created→reused`。
  - SSH 断开 live：current master PID 1086 经 ControlPath/PID 精确核对后退出；`status/start/stop/restart` 全部返回
    `stale_control_master`/`stale_state`，state SHA-256 `2BE8B217D5DB2D655C93895CC4C7A85DDB38EEEADE76EC70553EFD40F55A1D16`
    未变，ControlPath/listener 未重建；随后在严格核对后用 `StateStore.clear()` 清除本轮已知 state。
  - ADS 正常退出 live：PID 3366 消失后，`status/start/stop/restart` 全部稳定返回 `stale_state`，底层 identity 为
    `stale_remote_process`；state SHA-256
    `55E22BDD51EB16A10673FD229F01D67F8DA38F6BFCA53ECA167FD7ED6D3EDD93`、master PID 664、local 48767 与
    ControlPath 全程不变。精确核对后仅关闭该 master，再用 `StateStore.clear()` 清除该已知 state，最终
    `status=absent`。
  - ADS 关闭且 state absent 时，`start` 返回 `addon_unavailable`，本次 owned master/forward 自动关闭，state、
    ControlPath、listener 和匹配 SSH process 均为零。一次既有 release 复验瞬时 `deployment_failed` 同样零残留；
    随后只读完整复验返回 `reused`，重试到达预期 Addon failure。故意保留 fail-closed staging
    `/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/codex-m207-live/staging/sha256-e9d84eb2776c984d7c9ba8df-fd774e701abc7825`，不得未经精确审计自动删除。
  - 最终门：Python 3.12.10/3.14 unit 各 143/143、M1-00 各 12/12、M0 各 46/46（并行时 3.12 一次本机 HTTP
    `WinError 10053`，单独复跑通过）；正式 Ruff lint/format、mypy 1.20.2 strict（40 files）、`git diff --check`、
    tracked generated-file 与秘密模式扫描通过。全仓 Ruff 仍精确为冻结历史目录的既有 35 项；M2-07 完成并释放
    M2-08。
- [x] M2-08：记录 `IC_Server_Local` 文件传输策略；不得绕过项目约定的传输通道
  - 状态：DONE
  - 认领：当前窗口/Codex；2026-08-09 14:31 +08:00
  - 边界：冻结历史 `IC_Server_Local`、当前 `IC_Server`、直接 SSH/SCP、正式 DeploymentManager 与旧
    ic-transfer 的职责；补充完整性、权限、ownership 和禁止覆盖规则。不改写 M0 spike/历史证据，不向设计
    workspace 或 ADS 安装根传文件，不开始 M3 reader 实现。
  - 验收证据：新增 [`M2 文件传输策略`](../../../docs/m2-file-transfer-policy.zh-CN.md)，明确 `IC_Server_Local` 只保留为
    M0 历史证据且当前不可解析，不得猜测或自动回退；当前 `IC_Server` BatchMode 连接为 userone/UID 1000，直接
    SSH/SCP 已获批准。正式 release 仍唯一使用 `DeploymentManager`，SCP 仅用于版本化 bootstrap/probe，并要求
    owner/mode/size/SHA-256 回读和精确 ownership 清理。
  - 真实 round trip：系统 OpenSSH 10.0 `scp.exe` 将 1316-byte `pyproject.toml` 上传到全新 userone 私有目录，
    目录 0700、文件 0600；本地、远端和下载副本 SHA-256 均为
    `d9dac68062e460d48f4ffe3914bf157e207c2314eebbd6d3c8f5fa6361098c59`。重新验证唯一 entry/type/owner/mode/
    size/hash 后只删除该文件与空目录，本地和远端 probe 均无残留；文档链接、diff 与秘密模式检查通过。

**M2 阶段验收门：**

- [x] G2-01：新本地进程可复用现有 tunnel 和 state
  - 验收证据：M2-06 真实 `start` 后由独立 CLI 进程跨 70 秒持续得到 `status=current`，重复 start 返回
    `already_started`，同一 ControlPath/master/state identity 被复用；M2-07 再次以独立四命令验证 current/stale
    边界。双 Python unit 中 deterministic ControlPath、persisted state 与 verified-master reuse 回归通过。
- [x] G2-02：多 profile 的目录、端口和身份不冲突
  - 验收证据：大小写不同的 `Lab`/`lab` 产生 casefold 后仍不同的 scope key、ControlPath、state profile root 和
    deployment release root；client/content 也各自隔离。local port 由 profile 显式绑定，重复端口在 SSH 前稳定
    `local_port_in_use` fail closed。Python 3.12.10/3.14 正式 unit 各 143/143。
- [x] G2-03：daemon/RPC 永远不暴露到非 loopback 地址
  - 验收证据：正式 ADS endpoint 为 `QLocalServer.UserAccessOption` owner-only Unix socket；TCP forwarding 的
    local/legacy remote 两端均由常量固定为 `127.0.0.1`，master 清除用户 forwarding，mux 使用 `-F none` 且不含
    `-g`。正式源码非 loopback bind/GatewayPorts 模式扫描为零，M1/M2 live listener 证据均仅为 Unix socket 或
    loopback。

---

## M3：session/workspace/schematic 结构化读取

**目标：** 提供 read-first 的稳定语义 API，让 Agent 不依赖截图理解当前 ADS 状态。

- [x] M3-01：实现 session/window/workspace snapshot schema
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 14:40 +08:00
  - 边界：只冻结 transport-neutral、严格有界的 session/window/workspace snapshot 模型与 codec，并接入
    operation metadata；不实现 ADS API adapter、LCV 枚举、schematic reader、分页或 M3 CLI。
  - 验收证据：新增 [`snapshots.py`](../../../src/ads_bridge/snapshots.py) 与 15 项专项回归；冻结
    `ads-bridge-session-snapshot/1` 的 `SessionSnapshot`、`WorkspaceSnapshot`、`WindowSnapshot`，固定 WindowType
    名称与 `UNKNOWN_<code>` 编码，强制 canonical non-root absolute POSIX workspace path、精确字段、primitive
    类型、文本长度/控制字符限制和跨对象 LCV/window 不变量。operation metadata 与公共导出同步更新。
  - 验收命令：Python 3.12.10/3.14 正式 unit 各 151/151；`uvx --offline ruff check src tests/unit`、
    `ruff format --check`（42 files）、mypy 1.20.2 strict（42 source files）、`git diff --check`、tracked
    generated-file 与秘密模式扫描均通过。未启动 ADS、未访问 endpoint、未写远端。
- [x] M3-02：实现 library/cell/view 列举和精确目标引用
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 14:45 +08:00
  - 边界：只实现 transport-neutral 的 library/cell/view 精确引用、稳定有界列举模型与 adapter protocol；
    不实现 schematic reader、active/focused 猜测、分页或 CLI。
  - 验收证据：新增 [`catalog.py`](../../../src/ads_bridge/catalog.py) 与 10 项专项回归；固定
    `ads-bridge-catalog-listing/1` 的大小写敏感 `CatalogReference`、`CatalogEntry`、`CatalogListing`，强制
    canonical workspace path、无层级缺口、精确 scope/child、稳定排序、唯一项和预分页 500 项 fail-closed 上限。
    `AdsCatalogReader` 惰性注入 ADS DE module，只读 `Workspace.libraries`、`Library.cells`、`Cell.views` 与
    `View.view_type_name`；active workspace path 不一致、精确大小写目标不存在和无效 ADS 数据均稳定拒绝。
  - 文档依据：经 SSH 只读核对 IC_Server 的 ADS 2025 本地 HTML API reference，确认上述集合属性与
    `CellviewRef(lib, cell, view)`/`View.view_type_name` 签名；未启动 ADS、未访问 endpoint、未写远端。
  - 验收命令：Python 3.12.10/3.14.2 正式 unit 各 161/161；`uvx --offline ruff check src tests/unit`、
    `ruff format --check`（44 files）、mypy 1.20.2 strict（44 source files）、`git diff --check`、tracked
    generated-file 与秘密模式扫描均通过。
- [x] M3-03：实现 schematic instances、nets、pins、parameters reader
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 15:04 +08:00
  - 边界：实现 transport-neutral 的 schematic instance/net/pin/parameter 模型、精确 view reader 与 fake tests；
    不猜测 active/focused target，不实现分页/CLI，不修改、保存或打开设计。
  - 验收证据：新增 [`schematic.py`](../../../src/ads_bridge/schematic.py) 与 9 项专项回归；固定
    `ads-bridge-schematic-snapshot/1` 的 instance/net/instance-pin/instance-parameter 模型和完整 section counts，
    强制精确 view target、稳定排序、唯一 identity、parent/connectivity、child-count 与 parameter-value 跨 section
    不变量。`AdsSchematicReader` 只接收调用方已解析 design，先校验 `is_schematic` 与精确 LCV，再只读公开属性；
    不打开/切换/update/保存 design。禁用 parameter values 时完全不访问 `.value`；公开字符串列表值规范化为 JSON。
  - 文档依据：经 SSH 只读核对 ADS 2025 本地 `db_uu`/parameters/LCVName HTML reference，确认
    `Design.instances/nets`、`Instance.inst_pins/parameters`、`InstPin` connectivity、master pin terminal 与
    `ParamBase.name/value` 签名；pins 明确定义为 instance pins，未混入顶层 term/pin。
  - 验收命令：Python 3.12.10/3.14.2 正式 unit 各 170/170；`uvx --offline ruff check src tests/unit`、
    `ruff format --check`（46 files）、mypy 1.20.2 strict（46 source files）、`git diff --check`、tracked
    generated-file 与秘密模式扫描均通过。ADS 保持退出，未访问 endpoint、未写远端。
- [x] M3-04：实现 active/focused target 解析和歧义拒绝
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 15:16 +08:00
  - 边界：只读解析显式/current/focused/唯一打开 schematic target，返回稳定候选；任何多候选/不匹配均拒绝，
    不切换窗口、不打开设计、不实现分页或 CLI。
  - 验收证据：新增 [`targeting.py`](../../../src/ads_bridge/targeting.py) 与 9 项专项回归；显式目标只在已打开的 schematic
    windows 中按 canonical workspace 和大小写敏感 LCV 精确匹配，无显式目标时优先 current schematic，当前窗口
    非 schematic 时只允许唯一 schematic fallback。零个、多候选、重复 target、workspace 改变、超过 32 个窗口和
    无效 ADS identity 均 fail closed；歧义候选按精确 reference 分组、稳定排序并返回 `window_count`。
  - 文档依据：ADS2025 Help RAG `python_api/window.md` 确认 `app.current_window()`、
    `app.find_windows_by_type(int)` 和 `WindowType.SCHEMATIC_WINDOW=1`；公开文档未提供稳定的
    `Window`→`db_uu.Design` 转换，因此设计提取保持只读 adapter 注入，不打开、切换、修改或保存设计。
  - 验收命令：Python 3.12.10/3.14.2 正式 unit 各 179/179；`uvx --offline ruff check src tests/unit`、
    `ruff format --check`（48 files）、mypy 1.20.2 strict（48 source files）、`git diff --check`、tracked
    generated-file 与秘密模式扫描均通过。ADS 保持退出，未访问 endpoint、未写远端。
- [x] M3-05：实现大设计的过滤、分页、大小上限和摘要
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 15:28 +08:00
  - 边界：为 M3 catalog/schematic transport models 增加确定性过滤、游标分页、显式大小上限与摘要；
    不增加 CLI/handler，不访问 ADS GUI，不静默截断。
  - 验收证据：新增 [`paging.py`](../../../src/ads_bridge/paging.py) 与 7 项专项回归；catalog 支持末级名称大小写敏感
    prefix 与精确 view type，schematic 支持 instance/net/pin ID/parameter name relational prefix。每节 summary
    明确 total/matched/offset/returned/remaining，游标绑定完整 source SHA-256、filter 和 page size；source/query
    改变与无效游标分别稳定拒绝，相同输入重复输出完全一致。
  - 大设计边界：catalog/schematic 每节 bounded scan 上限提升到 10,000，并新增 501 项 reader 回归；传输页仍最多
    500 项/节，canonical page JSON 不超过 256 KiB，byte limit 先命中时显式返回 `byte_limit_reached=true` 和
    `next_cursor`。页模型允许父项位于其他页，但完整 source snapshot 继续强制 connectivity/child-count 不变量。
  - 验收命令：Python 3.12.10/3.14.2 正式 unit 各 186/186；`uvx --offline ruff check src tests/unit`、
    `ruff format --check`（50 files）、mypy 1.20.2 strict（50 source files）、`git diff --check`、tracked
    generated-file 与秘密模式扫描均通过。未访问 ADS、endpoint 或远端。
- [x] M3-06：实现稳定 JSON CLI 和 Python facade
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 15:44 +08:00
  - 边界：把 M3-01..M3-05 的只读模型接入固定 operation handlers、Python facade 和稳定 JSON CLI；
    不新增写操作，不实现真实 ADS fixture/snapshot，不启动 ADS live。
  - 验收证据：新增 [`facade.py`](../../../src/ads_bridge/facade.py) 与 7 项专项回归；`AdsSessionReader` 只读适配文档化
    PDE/workspace/window identity，`AdsReadFacade` 暴露不可变 `session.inspect`、`catalog.list`、兼容
    `schematic.inspect_active` 与分页 `schematic.inspect` handlers，并把 catalog/target/schematic/cursor 错误稳定映射为
    `BridgeError`。歧义错误保留按 target 分组的 bounded candidates；`AdsReadClient` 成功时严格解析固定模型，失败时
    保留原 `ExecutionResult`，无效成功响应 fail closed。
  - CLI 证据：新增 `local session/catalog/schematic`，均要求显式 `--socket`，只输出一个 canonical formal result
    JSON；不猜 profile、不建立 SSH、不启动/停止 ADS。显式 target 必须提供完整 workspace/LCV，request ID 必须为
    canonical lowercase UUID；transport、response、operation 与本地配置失败使用稳定 JSON/exit code。
  - 验收命令：Python 3.12.10/3.14.2 正式 unit 各 198/198；`uvx --offline ruff check src tests/unit`、
    `ruff format --check`（52 files）、mypy 1.20.2 strict（52 source files）、`git diff --check`、tracked
    generated-file 与秘密模式扫描均通过。M1-00 双版本各 12/12；M0 双版本各 46/46（3.12 首轮出现既有本机
    `WinError 10053` 两项，单独复跑 46/46）。未启动 ADS、未访问 endpoint 或远端。
- [x] M3-07：建立真实 ADS fixture/snapshot 与 parser 单元测试
  - 状态：DONE
  - 认领：已释放；原当前窗口/Codex；2026-08-09 16:09 +08:00
  - 边界：建立 ADS 2025 版本锁定、只读的 Window→Design adapter 与真实 snapshot fixture，加入离线 parser 回归并
    通过真实 handler/CLI 重复读取；不修改、update、保存或打开设计，不开始 M4 写操作。
  - adapter 证据：新增 ADS 2025 精确 adapter：`Window._impl` → `_pde_app.get_design_from_window()` →
    `db_uu.Design._from_impl()`；factory 仅在显式调用时惰性导入 ADS 模块。同步修正真实 design identity 为
    `Design.lib_name`，instance master 仍使用 `library_name/cell_name/view_name`。resolver 使用真实安装要求的
    `app.WindowType.SCHEMATIC_WINDOW` 并核对协议 code；parameter value 保持文档化嵌套字符串边界并允许合法空字符串。
  - 正式部署：修正版 29-file bundle SHA-256 为
    `99a8ccab9d7e5b5874202ee38584c57767c84174f4db5f3eeea9d6f70d69abb4`，archive SHA-256 为
    `bd0602957772c6d9f55ffb85967eed4b1d45e762effd0d74426af1ec824dbc07`；DeploymentManager 发布到
    `codex-m307-live/releases/sha256-99a8ccab9d7e5b5874202ee3` 并最终稳定返回 `reused`。release/package、
    manifest/29 files 的 owner/mode、精确 entry set、逐文件摘要、无链接与无字节码均通过独立复验。
  - live 证据：v2 bootstrap 在 ADS GUI thread `140201762647488` 成功启动五个固定只读 handler；live probe 8/8
    checks 全为 true。session、三层 catalog、显式 schematic 均重复稳定；schematic 为 14 instances、5 nets、
    14 instance pins、322 parameters，包含真实空字符串和嵌套值。不存在的显式 target 被稳定拒绝并返回唯一
    bounded candidate；读取前后七个 workspace 关键文件 SHA-256 与 M1-00 基线逐项一致。
  - CLI 证据：正式 `local session/catalog/schematic` 各独立重复两次，三组 `data` 分别完全一致；canonical data
    SHA-256 为 `989809e1321d429920a1d21f6a8ac0622a331f9dcb3976ae279764cc9ce039ee`、
    `c53cecf5285b7189395e5542fbb5d74c249a481c97b9ed83629e7317eb643247`、
    `96513cdfd01f42318020a413270123d4c7ff5e84262c5821fd5f7f86a1dc8324`。
  - fixture/parser：[`m3_07_live_fixture.json`](../../../tests/fixtures/ads2025/m3_07_live_fixture.json) 为 36,059-byte canonical
    JSON，SHA-256 `3680da881ce169add8b3743c5815abd2920fda65239182469b75fe6ac3184941`；新增 parser 回归严格验证
    wrapper/schema/checks/hash set、全部 model round-trip、真实空值/嵌套值、错误候选以及 schema/count/candidate
    corruption fail-closed。
  - 最终门：Python 3.12.10/3.14.2 正式 unit 各 204/204；Ruff lint、format（58 files）、mypy 1.20.2 strict
    （55 source files）、`git diff --check`、tracked generated-file 与秘密模式扫描通过；M1-00 双版本各 12/12，
    M0 双版本各 46/46。仅删除 M3-07 临时忽略配置，保留其他既有个人配置、删除项与 prompt 改动。

**M3 阶段验收门：**

- [x] G3-01：相同设计重复读取结果稳定且可比较；三类正式 CLI 重复 `data` 完全一致并记录 canonical SHA-256
- [x] G3-02：不依赖主题、缩放、窗口遮挡或截图；fixture 全部来自 ADS DE/db_uu 结构化对象
- [x] G3-03：目标不明确时拒绝操作并返回候选项；真实 missing target fail closed 且返回 bounded candidate

---

## M4：第一个安全写闭环

**目标：** 先建立不依赖日常 Console bootstrap 的最小可信 loader，再完成“读取明确目标 → 修改一个白名单参数 →
保存 → 回读验证”的最小写操作。

**生产安全边界：** 正式 GUI Bridge、loader、Automation Worker 和 Simulator Worker 永久不提供 raw Python/AEL
operation，不让 agent 操控生产 ADS Interactive Python Console，也不通过键鼠自动化向 Console 粘贴代码。新增生产
能力必须是有类型、白名单、可审计且 fail-closed 的 operation；M4-00 解决的是受验证 release 的加载和切换，不是
通用代码执行。独立 break-glass 研究仅由 M8-08 评估，不得复用生产 endpoint、进程、身份或用户设计，也不阻塞 M4..M7。

- [ ] M4-00：实现持久、安全的 ADS user Addon loader 与受验证 release activation
  - 状态：PLAN REVIEW；等待用户确认，尚未认领或开始
  - 依赖：M3、G3-01..G3-03
  - 目标：完成一次受控安装后，ADS 正常启动可自动加载最小 loader；后续 agent 只能选择 DeploymentManager 已发布且
    重新验证通过的内容寻址 release，不再要求用户在 Python Console 执行 stop/bootstrap。
  - 生产永久非目标：raw Python/AEL、任意模块/文件路径导入、任意 shell、Console/键鼠控制、自动打开设计，以及
    隐式 modify/update/save。loader control plane 与设计 operation registry 必须分离；M8-08 的隔离研究通道不得
    通过 M4-00 loader 启用、加载或转发。
  - 任务拆分：
    - [ ] M4-00A：通过 ADS2025 Help RAG、ADS 2025 本机安装源码和只读 spike 锁定 user Addon 发现、启动、退出与
      GUI-thread 生命周期；形成 threat model、activation state machine 和失败语义，不修改 ADS 配置或运行中进程。
    - [ ] M4-00B：实现最小、版本固定的 loader trust root 与显式安装/检查/卸载 CLI；安装仅写 user-owned Addon
      配置根，逐项验证 owner、mode、类型、无 symlink/reparse point、内容摘要和精确 entry set。
    - [ ] M4-00C：实现受限 `runtime.activate/status/rollback` control plane；请求只接受 canonical release SHA-256、
      `expected_current_release` 和 canonical request ID，release 路径只能由固定根与摘要派生，不能由调用方传入。
    - [ ] M4-00D：完成离线 corruption/concurrency/recovery 回归和真实 ADS fresh-start、A→B upgrade、显式 B→A
      rollback、篡改拒绝与 ADS restart 恢复；只有确需退出/重启 ADS 时请求用户操作，不再请求 Console 执行代码。
  - 加载时验证：每次 activation 和 ADS fresh start 都重新验证 release/package/manifest 的 UID、0700/0600 mode、
    普通文件类型、无链接、精确 entry set、逐文件 SHA-256、包版本/协议/capability compatibility；任一不符均 fail closed。
  - 原子与并发：activation 必须先在隔离 namespace 完成导入和 handler/schema/capability 校验，仅在无 active/pending
    handler 时原子切换固定 handler mapping；校验、quiesce 或切换失败时当前 release/endpoint 保持可用且 identity 不变。
  - 状态与回退：active/previous release identity 使用 user-only、原子、canonical state；失败不静默回退或猜测版本，
    rollback 必须显式指定已重新验证的 previous release，并使用 compare-and-swap 防止 stale agent 覆盖新状态。
  - 审计与秘密：记录 allowlisted release/request/result/ADS process identity，不记录源码、环境秘密或任意路径；不得删除
    未知 release、staging、socket 或状态。loader 不读取设计，live 前后继续核对测试 workspace 七文件 SHA-256。
  - 验收：
    1. 离线双 Python 覆盖合法 activation、重复请求、并发、active request、manifest/文件/权限/链接篡改、stale CAS、
       import/handler/schema 不兼容、显式 rollback 和 crash/restart state；所有失败均证明未切换当前 handler。
    2. 一次明确授权的安装后，干净启动 ADS 无需 Console 即产生 owner-only endpoint；health 精确报告 loader、active
       release、ADS PID/UID/start ticks、GUI thread 与 capability identity。
    3. 同一 ADS 会话 A→B activation 与显式 B→A rollback 均无需 Console；旧请求排空、重复请求幂等，切换前后
       `session/catalog/schematic` smoke 通过且 response release identity 精确。
    4. 篡改 B、未知摘要、错误权限/owner、链接、缺文件和不兼容 schema 均被拒绝，A 保持服务；修复后只通过全量
       复验激活，不允许跳过检查。
    5. ADS 正常退出并重新启动后自动加载所选 release；无效 activation state 时 loader fail closed 并提供受限恢复
       状态，不静默执行其他版本。初次安装允许要求用户退出/重启 ADS，但不得要求在 Console 粘贴代码。
    6. workspace 七文件哈希不变；release/runtime 无意外 `__pycache__/.pyc/.pyo`；正式 Ruff、format、strict mypy、
       双 Python unit、M1-00/M0、diff、tracked generated-file 与秘密模式门全部通过。

- [ ] M4-01：定义 read/modify/replace/destructive 风险分类和 policy hook
  - 依赖：M4-00；loader 未验收前不得认领或实现
- [ ] M4-02：实现参数类型、单位、范围和目标存在性校验
- [ ] M4-03：实现显式 transaction/save boundary
- [ ] M4-04：实现 dry-run/change preview
- [ ] M4-05：实现单参数 modify/save/re-read
- [ ] M4-06：验证错误时不保存，并记录 ADS undo/rollback 的真实边界
- [ ] M4-07：建立专用测试 workspace，不在用户当前设计上做破坏性测试

**M4 阶段验收门：**

- [ ] G4-00：ADS fresh start、verified activation、显式 rollback 与 restart recovery 无需 Console；任意代码执行保持关闭
- [ ] G4-01：只修改精确目标和白名单字段
- [ ] G4-02：保存后回读值一致，失败不会误报成功
- [ ] G4-03：测试前后产物和变更可审计、可恢复

---

## M4A：ADS design authoring、library/symbol 与 netlist interchange

**目标：** 在 M4 的单参数安全写不变量之上，提供足以组合真实 ADS 设计工作流的 typed authoring API；覆盖 library/cell/view
生命周期、schematic、symbol 和 netlist interchange，但不暴露底层任意 Python/AEL，也不把“打开 GUI 窗口”当作数据操作的
隐式副作用。

**前置：** M4 与 G4-00..G4-03 全部通过。

**范围原则：** 每一种 object/field/action 先建立 ADS 2025 capability matrix，明确 read/modify/replace/destructive 分类、
precondition、transaction/save boundary、undo/rollback 真实边界和 PDK/CDF 影响。没有公开且可验证入口的能力必须返回稳定的
`UNSUPPORTED_CAPABILITY`，可通过经审查的 `NO-GO` 关闭对应子能力，不能退回 Console 或键鼠自动化。

- [ ] M4A-01：以 ADS2025 Help RAG、安装源码和 disposable workspace live spike 锁定 library/cell/view、schematic、symbol、
  netlist import/export 的公开 API、线程要求、保存语义和 version/PDK capability matrix
- [ ] M4A-02：实现 library/cell/view list/create/copy/rename/delete、category/membership 与 technology/PDK binding 的 typed
  lifecycle；固定 target identity、existence precondition、显式 overwrite/replace policy 和 destructive confirmation token
- [ ] M4A-03：实现 schematic create/modify API：instance、pin/port、wire/net、label、parameter、placement/orientation、
  rename/delete；操作只接受 canonical object reference 或经 fingerprint 绑定的 selection，不读取隐式 GUI selection
- [ ] M4A-04：实现有界 batch change set、dry-run diff、expected design fingerprint/CAS、单一 transaction/save boundary 和
  completion-unknown 查询；中途失败不得产生“部分成功但整体 success”
- [ ] M4A-05：实现 symbol 结构化读取、pin/terminal/label/order schema，以及 create/modify 和 schematic→symbol generation；
  若 ADS API 只支持其中一部分，必须逐项暴露 capability 与稳定失败语义
- [ ] M4A-06：实现 schematic netlist import/export facade；支持格式与 dialect 必须显式枚举，include/model/PDK 路径、
  encoding、大小、目标冲突和 overwrite 在执行前验证，输出使用唯一 staging、digest 与原子发布
- [ ] M4A-07：建立专用 authoring golden workspace 与 recorded fixtures，覆盖 create→modify→save→close/reopen→inspect、
  copy/rename/delete、symbol 生成和 netlist round-trip；每个 destructive case 都有前置快照和恢复证明

**M4A 阶段验收门：**

- [ ] G4A-01：所有公开 authoring 接口均为 typed/allowlisted operation，生产 raw Python/AEL 与隐式 Console/GUI selection 关闭
- [ ] G4A-02：同一 change set 的 dry-run、执行和重放具有稳定 identity；冲突、超时或部分失败不会误报完整成功
- [ ] G4A-03：create/modify/save/reopen 回读一致；replace/delete/rename 必须显式、可预览、可审计并在专用 workspace 可恢复
- [ ] G4A-04：library/schematic/symbol/netlist 的每个声明能力都有 fixture 与 live 证据；未支持项有明确 capability/NO-GO，
  不以 Virtuoso 行为推定 ADS 行为

---

## M4B：ADS layout authoring 与 stream interchange

**目标：** 建立 ADS-native layout 数据模型、受控几何编辑和版图文件 interchange。参考项目的 layer/purpose、via、mosaic、
routing 与 XStream 只作为工作流对照；最终 schema、单位、坐标、technology 和 stream 语义以 ADS 2025 证据为准。

**前置：** M4A 与 G4A-01..G4A-04 全部通过。

- [ ] M4B-01：调查 ADS layout/db API、technology/layer/via/connectivity 与 GDSII/OASIS import/export 入口，记录 GUI-thread、
  license、PDK、单位精度、层映射、层级和保存边界；为每项给出 GO/受限/NO-GO
- [ ] M4B-02：实现有界 layout reader：hierarchy、instance、shape/path/polygon、via、pin/terminal、label、layer/purpose、net、
  bbox、transform、database/user unit；稳定分页和 canonical object identity 不依赖可见窗口或当前 selection
- [ ] M4B-03：实现 typed layout mutation：create/move/transform/delete shape/path/polygon/via/label/instance，以及明确可验证的
  net/layer assignment；所有坐标、宽度、角度、layer/via 名称先按 technology 与单位规则验证
- [ ] M4B-04：实现 layout batch preview、design fingerprint/CAS、transaction/save/re-read 与 connectivity/DRC preflight hook；
  不把 DRC clean 作为无证据的默认声明，也不自动修复用户版图
- [ ] M4B-05：实现 ADS 支持格式的 stream import/export job；stream map、flatten/hierarchy、top cell、overwrite、cleanup policy、
  日志终态、文件大小/SHA-256、远端 snapshot 稳定性和本地原子发布全部进入结构化结果
- [ ] M4B-06：建立小型层级 layout golden workspace，完成结构读取、几何 mutation、save/reopen、export→fresh import→inspect
  round-trip；同时覆盖 malformed map、错误 PDK/layer、timeout、旧产物、下载变化和失败保留

**M4B 阶段验收门：**

- [ ] G4B-01：layout schema 明确单位、layer/purpose/net/hierarchy/transform，分页与重复读取稳定且不依赖 GUI 主题/selection
- [ ] G4B-02：几何写操作只命中 fingerprint 绑定的目标；非法 technology/layer/via/坐标或 stale design 一律在保存前失败
- [ ] G4B-03：stream export/import 的日志、digest、top identity 与 round-trip 检查一致；失败不覆盖既有成功文件
- [ ] G4B-04：所有 ADS 2025 不支持或证据不足的参考功能均以显式 capability/NO-GO 关闭，不用 raw execution 补洞

---

## M5：hpeesofsim、netlist 与 dataset 闭环

**目标：** 将仿真建模为独立 job，完成 netlist → simulation → dataset → structured result。

**前置：** M4B 与 G4B-01..G4B-04 全部通过；设计导出的 netlist 复用 M4A-06，不另建隐式写通道。

- [ ] M5-01：实现 ADS install/runtime resolver，不以 `command -v` 作为唯一健康依据
- [ ] M5-02：实现每次 SSH 命令的 ADS boot environment 加载
- [ ] M5-03：实现 netlist generation/staging，并验证 include/PDK 路径
- [ ] M5-04：实现唯一工作目录中的 `hpeesofsim` job runner
- [ ] M5-05：同时解析 return code、stdout/stderr、正式日志和 terminal-failure 标记
- [ ] M5-06：实现 `keysight.ads.dataset` reader 和 DataFrame/summary schema
- [ ] M5-07：实现 `ds_export`/`dsdump` 降级路径和 CSV 导出
- [ ] M5-08：实现 license health、并行上限和资源元数据
- [ ] M5-09：为每次 netlist/simulation/dataset 建立 source design fingerprint、release/profile、ADS/PDK/model、输入摘要、
  simulator argv/environment allowlist 和输出 digest provenance；禁止从目录中猜测“最新结果”

**M5 阶段验收门：**

- [ ] G5-01：同一 netlist 可重复产生可验证 dataset
- [ ] G5-02：错误仿真不会因旧产物存在而误报成功
- [ ] G5-03：GUI Bridge 不参与 headless 仿真的生命周期
- [ ] G5-04：netlist、job、日志和 dataset 可沿 provenance 双向追溯到精确输入与 profile/release identity

---

## M5A：ADS-native simulation plan、sweep/corner/optimization 与 waveform

**目标：** 在 M5 的单个 headless job 上建立 ADS 原生仿真配置与结果产品层，使 agent 能检查、构造、预览、运行和分析明确的
controller/analysis/sweep/corner/optimization plan。该层不伪装成 Virtuoso Maestro/ADE；ADS schema 以其 design controller、
netlist 和 dataset 真实模型为准。

**前置：** M5 与 G5-01..G5-04 全部通过。

- [ ] M5A-01：通过 ADS2025 Help RAG、安装源码、示例和 disposable live fixture 建立 controller/analysis、variable、parameter、
  sweep、corner、optimization goal/constraint/options 与 dataset output 的 capability matrix 和 canonical typed schema
- [ ] M5A-02：实现对显式 target design 的 simulation-plan inspect/snapshot；记录 controller 类型、analysis、变量依赖、sweep tree、
  corner/model/PDK、output expression 和 unsupported fragments，不隐式打开设计或读取 GUI-only selection
- [ ] M5A-03：实现 simulation-plan validate/dry-run/materialize；同一 canonical plan 产生可摘要的 netlist/input bundle，保存设计与
  仅生成临时仿真输入必须是两个显式 operation，禁止隐藏 mutation
- [ ] M5A-04：实现 parameter sweep、nested sweep 和 corner batch orchestration；每个 point/corner 有独立 identity/workdir/result，
  支持 bounded concurrency、partial failure、cancel/status/resume，并可聚合为稳定结果表
- [ ] M5A-05：实现 optimization typed workflow：objective/constraint/variable bounds/strategy/budget/seed、checkpoint/resume、
  best-so-far 与终止原因；不允许 optimizer 通过任意代码 expression 或无界 shell hook 扩展
- [ ] M5A-06：扩展 dataset/waveform schema：independent/dependent axes、名称/单位、real/complex、multidimensional shape、sweep/corner
  coordinates、missing/NaN policy；支持有界 slice、scalar metric 和来源明确的表达式计算
- [ ] M5A-07：实现 waveform/table export facade；至少覆盖 CSV 与一种保留结构/元数据的格式，评估 Touchstone/MDIF/Parquet 等
  ADS 相关格式，使用 chunk/stream/digest 策略处理大数据，不强制把完整 dataset 装入内存或 JSON
- [ ] M5A-08：建立含 DC/AC/S 参数/瞬态中可用子集、nested sweep、corner、complex waveform 和失败点的 golden workflows；
  optimization 使用小预算 deterministic fixture，并验证 checkpoint/resume 与 metric provenance

**M5A 阶段验收门：**

- [ ] G5A-01：plan inspect→canonicalize→dry-run/materialize 可重复，unsupported controller/analysis 明确失败而非静默丢失
- [ ] G5A-02：sweep/corner/optimization 每个子任务独立可追溯；并发、partial failure、cancel 和 resume 不混用旧结果
- [ ] G5A-03：dataset/waveform 的 axis、unit、complex、shape 和 provenance 保真；大数据请求有分页/切片/流式硬上限
- [ ] G5A-04：至少一条设计驱动 plan→netlist→simulation→dataset→metric/export live workflow 无需 Console 且可从头复现

---

## M6：artifact、日志、timeout、取消与作业恢复

**目标：** 建立可靠的文件闭环和长任务状态机。

**前置：** M5A 与 G5A-01..G5A-04 全部通过。

- [ ] M6-01：实现 owned remote work directory 和 retention policy
- [ ] M6-02：实现输入 staging、digest、输出验证和原子发布
- [ ] M6-03：实现 queued/running/succeeded/failed/timed_out/cancelled 状态机
- [ ] M6-04：实现 job ID、status、日志 tail 和 artifact manifest
- [ ] M6-05：验证 hpeesofsim graceful cancel 与 process-group 强制停止边界
- [ ] M6-06：定义 GUI task timeout 语义；client timeout 不宣称宿主任务已取消
- [ ] M6-07：实现失败保留、成功清理和 stale job 恢复
- [ ] M6-08：实现显式 artifact upload/download/list/verify facade；本地/远端 path translation 只允许 profile-owned roots，
  验证 regular-file/directory、owner/mode/link、大小和 digest，下载先进入唯一临时路径再原子发布
- [ ] M6-09：实现可过滤 snapshot bundle：canonical manifest、输入/输出/log/config/provenance 角色、相对路径、大小/digest、
  producer identity、生成时间和 cleanup/retention；bundle 内容不得依赖目录遍历顺序或“全部打包”隐式默认
- [ ] M6-10：实现 raw/sanitized artifact policy 与可插拔 redactor；sanitized derivative 必须保留 source digest 和 sanitizer
  identity，二进制/未知格式 fail closed，日志和示例默认不发布未脱敏的设计、模型路径或环境秘密
- [ ] M6-11：实现跨 profile/server 的 fleet scheduler：显式 target pool、per-host/profile concurrency、license/resource quota、
  fairness、placement reason、partial outage、cancel/drain 和 restart reconciliation；不得在失败时静默换到语义不同的 PDK/ADS 环境
- [ ] M6-12：贯通 external request ID、GUI operation ID、job ID、subtask ID、artifact manifest 和 audit/log trace ID；支持从任一
  公开 identity 定位完整但有界的执行链，不记录 bearer、SSH material 或任意环境快照

**M6 阶段验收门：**

- [ ] G6-01：失败不会覆盖上一次成功产物
- [ ] G6-02：清理只作用于具备 ownership 证明的目录
- [ ] G6-03：重启客户端后仍可查询或判定已有 job 状态
- [ ] G6-04：upload/download/snapshot 逐文件 digest、角色与 provenance 可验证；原始和 sanitized 产物不会混淆
- [ ] G6-05：跨服务器调度遵守 profile/PDK/license/resource 约束；主机故障、重启和取消后状态可收敛且不会重复发布
- [ ] G6-06：任一结果可沿 trace 追溯到请求、release/profile、输入、日志和 artifact，而不会泄漏 secret

---

## M7：X11 窗口观察、截图与模态框恢复

**目标：** 建立不依赖主 RPC 通道的观察与恢复能力。

**前置：** M6 与 G6-01..G6-06 全部通过。

- [ ] M7-01：将 X11 window discovery 适配 ADS/hpeesofde/hpeesofdds class
- [ ] M7-02：实现 `windows --json` 和明确 window ID
- [ ] M7-03：验证 ADS/PySide2 或 X11 screenshot 路径
- [ ] M7-04：实现显式 `dismiss-window ID --action ...`
- [ ] M7-05：建立 ADS 模态框标题、尺寸和安全动作策略
- [ ] M7-06：默认只观察；自动 dismiss 必须显式启用并可审计

**M7 阶段验收门：**

- [ ] G7-01：主 RPC 被模态框阻塞时仍能列出窗口
- [ ] G7-02：只对用户指定的 window ID 发送指定动作
- [ ] G7-03：截图和恢复不要求安装未声明的系统包

---

## M8：安全加固、CLI、Agent skill、文档与发布

**目标：** 将已验证能力整理为稳定、可发现、适合 AI Agent 的产品接口。

**前置：** M7 与 G7-01..G7-03 全部通过。

- [ ] M8-01：实现 token/session identity、审计、敏感日志脱敏和安全默认值
- [ ] M8-02：完成 capability negotiation 和 ADS version compatibility matrix
- [ ] M8-03：冻结 CLI、Python API 和 JSON schema
- [ ] M8-04：补齐 examples、故障排查、安装和升级文档
- [ ] M8-05：创建 Agent skill，写明触发条件、read-first 流程、风险和恢复方式
- [ ] M8-06：建立 daemon-free tests、recorded fixture tests 和最小 live smoke suite
- [ ] M8-07：完成版本、license、打包和发布检查
- [ ] M8-08：评估隔离的 break-glass Python/AEL 开发执行通道，并形成明确 GO/NO-GO 决策
  - 状态：DEFERRED；不属于 M4..M7 依赖链，不表示承诺实现 raw execution
  - 依赖：M8-01 安全/审计模型、M8-06 独立测试体系，以及维护者对专用隔离环境的再次明确授权
  - 允许结论：验收产物可以是证明风险不可接受后的 `NO-GO` ADR；不得为了勾选任务而实现不安全的折中方案。
  - 硬隔离：若进入 GO spike，必须使用独立 ADS 测试进程、专用 disposable workspace、独立 endpoint 和专用低权限
    OS identity；不得连接生产 Addon/loader、打开用户设计、复用 SSH 凭据/环境秘密或访问生产 release activation state。
  - 启用边界：默认关闭且不能通过任何远程请求自行启用；每次由用户本地一次性授权，绑定脚本 canonical SHA-256、
    精确解释器/ADS identity、短 TTL 和单次 request ID，到期自动失效。脚本内容必须在执行前可审查，禁止隐式重试。
  - 执行边界：不得声称 CPython/AEL 进程内 blacklist 是安全沙箱；若 OS/filesystem/network/license 隔离无法被独立
    证明，则结论必须为 NO-GO。stdout/stderr、时间、内存、进程数和产物均有硬上限，结束后验证环境销毁和无残留。
  - 验收：完成 threat model、攻击/逃逸测试、凭据与文件系统边界、timeout/completion-unknown、审计和恢复演练；由
    维护者单独确认 GO/NO-GO。无论结论如何，生产 Bridge capability 必须继续报告 raw Python/AEL unavailable。
- [ ] M8-09：在 M8-05 的公共安全/read-first 基础上拆分 `ads-design`、`ads-simulator`、`ads-netlist-data`、
  `ads-optimizer` 分域 Agent skills；每个 skill 只引用公开 typed API，写明 capability check、preview、危险动作门和恢复路径
- [ ] M8-10：实现内置 docs search/API finder 与 capability catalog，离线可搜索 CLI/Python/schema/error/example/ADS-version
  映射；开发期 ADS2025 Help RAG 仍是权威知识源，但发布产品的基本可发现性不得依赖当前会话是否配置外部 MCP
- [ ] M8-11：为 inspect→author→simulate→analyze→artifact、layout stream、sweep/corner 和 optimization 建立小型 golden examples、
  prompt templates 与机器可检查 expected outputs；示例使用 disposable assets，不包含用户路径、PDK 机密或生产凭据
- [ ] M8-12：实现本地 client/tunnel 登录自启、profile-scoped singleton、健康检查、指数退避重连和干净停止；与 M4-00 ADS
  autoload 组合完成 Windows 登录、SSH 中断、服务器/ADS 重启后的端到端恢复，不通过 Console 修复
- [ ] M8-13：建立公开 capability/compatibility/coverage manifest，将每个 CLI/Python operation 映射到 schema、risk class、
  fixture、live smoke、ADS/PDK version 和文档；发布门按能力覆盖而非机械追求参考仓库测试数量
- [ ] M8-14：对参考项目中的 schematic→Visio、digital import、Verilog-A 辅助流、viewer integration 及未覆盖 interchange format
  建立 ADS 价值/公开 API/安全/可测试性 GO-NO-GO 矩阵；只有经维护者确认的 GO 项才拆成后续稳定任务编号

**M8 阶段验收门：**

- [ ] G8-01：新环境可按文档从零安装并通过 smoke test
- [ ] G8-02：Agent 默认先检查、后修改，危险动作不会被隐式执行
- [ ] G8-03：所有公开接口有稳定 schema、示例和失败语义
- [ ] G8-04：生产 endpoint 永不暴露 raw Python/AEL；M8-08 以经维护者确认的 GO/NO-GO ADR 完成且不污染生产边界
- [ ] G8-05：一次安装后，Windows 登录、SSH 中断、服务器重启和 ADS fresh start 均可按受控策略恢复，无需 Console 执行代码
- [ ] G8-06：四个分域 skills、内置 docs/API finder 与 golden workflows 能从 capability check 引导到可验证结果和恢复动作
- [ ] G8-07：本节能力对照表每一行都有 live/fixture 证据、明确受限项或经审查的 NO-GO；不存在“文档宣称但接口不可用”
- [ ] G8-08：至少各一条 design authoring、layout stream、simulation-plan/waveform 和 artifact/fleet 工作流在新环境从零复现

---

## 决策记录

| 编号 | 决策 | 状态 | 依据 |
| --- | --- | --- | --- |
| D-001 | 采用 GUI Bridge、Automation Worker、Simulator Worker 三条执行通道 | 已接受 | F0 调查 |
| D-002 | GUI Bridge 首选 ADS Python Addon，不以 AEL Process busy-loop 为主桥 | 已接受 | Keysight XML-RPC 示例与 AEL Process API 限制 |
| D-003 | RPC 仅绑定 loopback，远程统一经 SSH tunnel | 已接受 | 任意宿主代码执行的安全边界 |
| D-004 | GUI DE/UI 调用必须串行进入 ADS 主线程 | 已接受 | ADS Python 官方文档与示例 |
| D-005 | `[x]` 表示验收通过，不表示仅完成编码 | 已接受 | 跨对话协作规则 |
| D-006 | 生产 Bridge/loader/workers 永久关闭 raw Python/AEL；agent 不控制或通过键鼠自动化使用生产 ADS Console | 已接受 | 安全与审计要求；生产能力以受限、typed operation 和 verified release 扩展 |
| D-007 | M0 使用有界 JSON/HTTP `POST /rpc`，不复刻 Keysight XML-RPC 示例 | 已接受 | M0-01 协议评审 |
| D-008 | M0 即使仅监听 loopback 也强制每实例 256 bit bearer token | 已接受 | 共享服务器上的 loopback 不提供用户隔离 |
| D-009 | GUI 请求全局串行；deadline 后不能宣称已取消，request ID 防止重复执行 | 已接受 | ADS GUI 主线程和 private dispatcher 的真实边界 |
| D-010 | M0 完成后先执行 H0 交接/迁移门；新环境通过 D-01..D-09 后才启动 M1-00 | 已接受 | 用户确认迁移到新电脑和新服务器，并同意先建立交接包 |
| D-011 | M1 GUI adapter 采用 user-only `QLocalServer` + `Qt.QueuedConnection`，外部 bridge 独立进程 | 已接受 | M1-00 三轮 live suite、窗口切换、并发、deadline、restart/stale 验收 |
| D-012 | M1 request 使用 `ads-bridge/1` exact envelope、canonical lowercase UUID、不可变 registry 与标准库 schema | 已接受 | M1-02 双版本测试、ruff 与 strict mypy 验收 |
| D-013 | M1 response 使用统一 9 字段 envelope；timeout 显式区分 `not_started` 与 `completion_unknown` | 已接受 | M1-03 双版本 result/error/report round-trip 与不变量测试 |
| D-014 | M4 写操作前先完成最小持久 loader；只允许从固定根按 SHA-256 选择并全量复验 DeploymentManager release | 原则已接受，细节待 M4-00 计划确认 | M3 后复盘发现日常 Console bootstrap 是剩余运维缺口 |
| D-015 | release activation 使用 quiesce、隔离验证、原子 handler swap、CAS state 和显式 rollback；失败保持当前版本 | 拟议，待 M4-00 验收 | 防止 stale agent、半切换和静默降级 |
| D-016 | 不在生产通道解除 D-006；M8-08 可独立评估隔离 break-glass channel，且允许最终 NO-GO | 已接受 | 保留研究自由度，同时避免把生产 Bridge 变成通用 RCE |
| D-017 | 与 `virtuoso-bridge-lite` 追求用户工作流层的 ADS 等价/增强，不追求 API 名称、数量或 SKILL/Maestro 语义逐项复制 | 拟议，待本轮计划确认 | 两套 EDA 的对象、仿真配置和公开自动化入口不同，机械兼容会制造错误语义 |
| D-018 | M4 保持最小安全写门；完整 logical design authoring 进入 M4A，layout/stream 进入 M4B，且全部继承 typed/preview/CAS/save/audit 不变量 | 拟议，待本轮计划确认 | 原 M4 只有单参数修改，无法达到参考项目的设计工作流覆盖 |
| D-019 | 仿真产品层采用 ADS-native simulation plan；M5 负责单 job，M5A 负责 controller/sweep/corner/optimization/waveform，M6 负责 artifact/fleet | 拟议，待本轮计划确认 | 不把 Maestro/ADE 名词强套 ADS，同时保留端到端可追溯性 |
| D-020 | 发布产品内置 capability catalog、docs/API finder、分域 skills 和 golden workflows；外部 Help RAG MCP 是开发权威来源而非基本运行依赖 | 拟议，待本轮计划确认 | 新对话、新电脑或未配置 MCP 时仍需可发现并安全使用公开能力 |
| D-021 | Visio、digital import、Verilog-A 辅助流和其他参考项目特有能力先走 M8-14 GO/NO-GO，不作为核心阶段的隐含承诺 | 拟议，待本轮计划确认 | 控制范围并要求 ADS 用户价值、公开入口和可测试边界三项证据 |

## 知识来源与参考实现

- ADS 2025 API、Addon、DE/PDE 和 GUI 行为优先查询 ADS2025 Help RAG MCP。
- Virtuoso IC25 API 与行为优先查询 Virtuoso IC25 MCP。
- 当前电脑上的参考项目固定为 `D:\Users\Administrator\Documents\GitHub\virtuoso-bridge-lite`；迁移后必须重新
  确认该机器相关路径。参考实现只用于架构和边界对照，Virtuoso 语义不得未经 ADS 证据验证直接移植。

## 已知风险与待验证问题

| 编号 | 风险/问题 | 处理阶段 | 当前状态 |
| --- | --- | --- | --- |
| R-001 | `_pde_app.ui.execute_in_main_thread()` 是 private API | M0/M1 | M0 已隔离并 live 验证；仅保留 ADS 2025 版本锁定 fallback，M1 优先 Qt GUI slot |
| R-002 | `execute_in_main_thread()` 无直接返回值 | M0 | 已完成 result mailbox + Event live 验证 |
| R-003 | GUI task 的通用安全取消能力未知 | M0/M6 | M0 决定 running 后不强制取消，返回 `completion_unknown` 并等待真实完成 |
| R-004 | PDK/CDF 对参数修改和 netlist 的影响 | M4/M5 | 待专用 workspace 验证 |
| R-005 | SSH login shell 中 `hpeesofsim` 动态库环境不完整 | M5 | 已发现，待 resolver 实现 |
| R-006 | 当前服务器没有用户级 ads-bridge Addon 配置，ADS fresh start 不能自动恢复 bridge | M4-00 | 已转为 M4-00 前置任务；计划确认前不安装或修改 ADS 配置 |
| R-007 | 多窗口同时编辑本计划可能产生竞争 | 全程 | 通过认领表和最小修改约束降低风险 |
| R-008 | ic-transfer 服务健康但本地 upload 认证失败 | M0-03/M2 | 已解除；重新配置后 upload 成功 |
| R-009 | ic-transfer 数据根与 ADS 用户之间没有只读文件交接权限 | M0-03/M2 | 本次已解除：由继承 `ictransfer` 组的新 SSH 会话将已验证文件物化到 `userone` 私有 runtime；长期策略留待 M2 |
| R-010 | ADS embedded Python background listener 存在突发调度暂停 | M0-05/M0-07/M1 | 已复现且可自动恢复；30 秒最终并发通过，但 M0 HTTP background thread 不生产化，M1 先验证 Qt event-loop IPC |
| R-011 | M0 server 的 authenticated pre-dispatch validation error 未回显 request identity，严格 client 会拒绝 | M1 | M1-02 解析层已保证 identity 后所有校验错误回显 identity；server/client 端到端回归留在 M1-07 |
| R-012 | 当前 Help MCP、M0 client/live probe 含机器相关路径、SSH alias 和端口 | H0/M2 | M2-01 已完成无硬编码 profile/config loader；M2-02..M2-06 必须只消费解析后配置，不复用旧 token/路径 |
| R-013 | ADS 正常退出未可靠触发 Python `aboutToQuit` socket 清理，filesystem socket 节点可能残留 | M1-00/M2 | 2026-08-09 已再次观察到 ADS 在运行但旧节点无 listener；M2-05 必须结合 profile、PID/session、owner/type/mode 和连接结果精确处理，不得盲删 |
| R-014 | 持久 loader 将成为长期 trust root，若接受任意路径/源码或弱化 load-time 验证会重新引入任意代码执行 | M4-00/M8 | M4-00 固定摘要派生路径、全量 manifest/UID/mode/link 验证和独立 control plane；M8 再做发布/升级加固 |
| R-015 | Python 同进程切换可能残留旧 module/handler 引用，active request 与半切换会造成版本身份不一致 | M4-00 | 先 spike；要求 quiesce、隔离 namespace、完整 handler/schema 验证和原子 mapping swap，失败保持当前版本 |
| R-016 | ADS 2025 user Addon 自动发现、启动顺序、退出回调和异常恢复的真实边界尚未锁定 | M4-00A/M4-00D | 先查 ADS2025 Help RAG/安装源码，再以 fresh-start/restart live 验收；不以 Console 自动化规避未知边界 |
| R-017 | CPython/AEL 进程内没有可靠 blacklist sandbox；break-glass 可能逃逸到文件、进程、网络、凭据或生产 ADS 会话 | M8-08 | 必须依赖可独立证明的进程/OS/filesystem/network 隔离；证明不足即 NO-GO，绝不降级并入生产 endpoint |
| R-018 | ADS 2025 公开 API 可能无法覆盖参考项目全部 library/schematic/symbol authoring | M4A | 逐 object/action 建 capability matrix 与 live fixture；证据不足返回 `UNSUPPORTED_CAPABILITY` 或 NO-GO，不退回 raw execution |
| R-019 | 多对象 authoring 的 ADS transaction/undo 可能不能提供真正原子回滚，timeout 后也可能 completion unknown | M4/M4A/M4B | dry-run、expected fingerprint/CAS、单一 save boundary、逐项结果和 re-read；不能证明原子性时明确 partial result 与恢复快照 |
| R-020 | layout 坐标/单位、technology/layer/via、PDK connectivity 和 stream map 错误可能造成高代价设计损坏 | M4B | 仅 disposable golden workspace live；technology-aware preflight、显式 destructive policy、digest/snapshot 与失败不覆盖 |
| R-021 | ADS controller/analysis 与 GUI 配置可能没有完整公开 round-trip，静默丢失会导致仿真语义漂移 | M5A | canonical plan 保留 unsupported fragments 并 fail closed；plan/materialized netlist/dataset provenance 三方核对 |
| R-022 | 大型/复杂 dataset 无法安全塞入内存、DataFrame 或单个 JSON response | M5A/M6 | axis/shape metadata 先行，slice/page/chunk/stream 与 artifact digest；硬大小上限和二进制格式策略 |
| R-023 | 跨 profile/server 调度可能在 ADS/PDK/model/license 环境不等价时产生不可比较结果 | M6-11 | placement 绑定 capability/environment digest 与显式 pool；禁止静默 fallback，结果记录 host/profile/license provenance |
| R-024 | 本地登录自启和自动重连可能重复 tunnel、泄漏凭据或连接到 stale/wrong ADS instance | M8-12 | profile singleton、私有 state、精确 process/endpoint identity、无 secret argv/log、bounded backoff 和显式 stop/uninstall |
| R-025 | 对齐参考项目会显著扩大范围并拖延核心安全闭环 | M4A..M8 | 不扩展 M4-00；按独立阶段门交付，optional 项走 M8-14，缺乏 ADS 证据的能力允许受限/NO-GO 而非无限 spike |

## 工作记录

按时间倒序追加简短记录；详细分析写入 `docs/`，这里只保留接力所需信息。

### 2026-08-09 — 对照 `virtuoso-bridge-lite` 复核并扩展 M4..M8，等待用户确认

- 完整复核参考仓库的 transport/runtime、schematic/symbol/layout/library、Maestro/Spectre、artifact、CLI、skills、docs/examples
  与测试面；确认原计划能完成安全底座，但走到原 M8 仍缺完整 design authoring、layout/stream、ADS 仿真配置、waveform、
  fleet/artifact 产品层和分域知识层，不能宣称达到参考项目最终工作流覆盖。
- 保留 M4 作为最小安全写闭环，新增 M4A logical design authoring 与 M4B layout/stream；新增 M5A ADS-native simulation
  plan/sweep/corner/optimization/waveform；扩展 M6 transfer/snapshot/sanitization/fleet/trace 与 M8 autostart/docs finder/
  分域 skills/golden workflows/optional GO-NO-GO。
- 明确“结果层等价、ADS 证据优先”：不复制 SKILL/Maestro API；生产 raw Python/AEL 仍是有意安全差异，参考项目的 Visio、
  digital import、Verilog-A 等可选能力只进入 M8-14 决策矩阵。
- 本轮只修改 `PLAN.md`，未认领或实现任务，未部署、访问 IC_Server/ADS、修改 ADS 配置或操作 Console；参考仓库保持只读，
  现有个人配置、删除项、prompt 和累计代码改动均未恢复或覆盖。

### 2026-08-09 — 拟增 M4-00 持久安全 loader，等待用户计划确认

- 用户接受“受限 loader 取代日常 Console bootstrap”的方向；生产 raw Python/AEL 和生产 ADS Console/键鼠控制被
  提升为永久安全禁项，生产能力只通过 typed operation 与 verified release 扩展。
- M4-00 拆为 ADS autoload/threat-model 调查、最小 trust-root 安装、verified activation control plane 和真实
  fresh-start/upgrade/rollback/restart 四部分；固定全量 load-time 验证、quiesce/原子切换、CAS state 和显式回退。
- 为保留研究自由度，M8-08 延后评估完全隔离的 break-glass Python/AEL 通道；它不阻塞 M4..M7、不能复用生产
  endpoint/进程/身份/设计，任务允许以经审查的 NO-GO ADR 完成。
- 当前仅修改 `PLAN.md`：没有认领任务、编写实现、部署、修改 ADS 配置、访问 endpoint 或操作 ADS。等待用户确认
  计划后才可认领 M4-00；M4-00 通过前不开始 M4-01 或任何设计写操作。

### 2026-08-09 — M3-07 真实 fixture/parser 与 G3 阶段门通过，M3 完成

- v2 Addon 在 ADS GUI thread 成功启动五个只读 handler；live probe 8/8、session/三层 catalog/显式 schematic
  重复稳定、missing target 候选和七文件无变化全部通过。正式三类 CLI 重复 `data` 完全一致并记录摘要。
- 新增 canonical ADS 2025 fixture 与 parser corruption 回归；真实 14 instances、5 nets、14 pins、322 parameters
  全部 round-trip，合法空字符串与嵌套值均被保留。双 Python unit 各 204/204，完整静态与跨阶段回归门通过。
- M3-07、G3-01..G3-03 和 M3 已勾选并释放认领。M4-01 设为 READY 但未开始；当前 v2 Addon 可继续运行，
  本次不要求额外 Console 操作，也未修改、update、保存或打开设计。

### 2026-08-09 — M3-07 adapter/deployment/probe 就绪，等待 ADS 人工加载

- ADS2025 Help RAG 与服务器本地源码确认版本锁定 Window→Design 路径；新增惰性 factory 和 fail-closed adapter，
  修正真实 `Design.lib_name` identity，M3 相关 45 项离线测试通过。
- 当前 29-file package 已由正式 DeploymentManager 发布到新的 `codex-m307-live` 内容寻址 release，真实
  `created→reused`；owner/mode/manifest/逐文件 SHA-256/无链接与无字节码均独立复验通过。
- 版本化只读 bootstrap/probe 已经直接 SCP 到新的私有 M3-07 runtime 并回读核对；ADS bundled Python 无字节码
  导入和语法检查通过，live 前七文件哈希与 M1-00 基线一致。当前只等待 ADS 启动、目标 workspace/schematic
  打开和一次 Console bootstrap；之后 agent 继续自动捕获 fixture、跑 CLI/parser 与完整验收门。
- 初版 bootstrap 随后真实启动五个 handler；session/catalog 和无 parameter values 的完整 schematic 读取通过。
  ADS Help RAG 与安装 `app/window.py` 锁定 `WindowType` 文档/实现差异，live 又锁定合法空 parameter string 边界；
  两项修正已通过相关 29 项、Ruff/strict mypy，并由 DeploymentManager 发布为新的 99a8cc release。v2
  bootstrap/probe 使用新远端文件名且 owner/mode/size/hash 全部回读一致，等待一次 Console 切换。

### 2026-08-09 — M3-06 read facade/handlers/JSON CLI 通过，认领 M3-07

- 新增 session adapter、四个固定 read handlers 和 typed `AdsReadClient`；nested payload exact schema、分页错误、
  target 歧义分组候选与成功模型解析全部 fail closed，公共导出和 capability metadata 已同步。
- 新增显式 socket 的 `local session/catalog/schematic`；stdout 始终为单个 formal result JSON，不猜 profile、不管理
  lifecycle，完整 target/request-ID/transport/response 失败均稳定封送。README 已记录 Python/CLI 使用与安全边界。
- 双 Python unit 各 198/198；正式 Ruff/format、strict mypy（52 files）、M1-00、M0、diff、generated 与秘密门通过。
  M0 3.12 首轮遇到历史已知 `WinError 10053` 两项，独立复跑 46/46。M3-06 已完成并顺序认领 M3-07；ADS 仍退出。

### 2026-08-09 — M3-05 bounded filtering/pagination 通过，认领 M3-06

- catalog/schematic 原始 scan 上限提升为每节 10,000，传输页保持最多 500 项/节和 256 KiB JSON hard cap；
  byte limit 命中时显式返回 cursor，不静默丢项。
- 大小写敏感 prefix/exact view type、分节 summary、source/query-bound cursor、source/query change 拒绝和
  501 项 reader 路径均完成离线回归；相同输入的 page/cursor 可直接比较。
- 双 Python unit 各 186/186；正式 Ruff/format、strict mypy（50 files）、diff、generated 与秘密扫描通过。
  M3-05 已勾选并顺序认领 M3-06；未访问 ADS、endpoint 或远端。

### 2026-08-09 — M3-04 target resolution 与歧义拒绝通过，认领 M3-05

- 新增只读 focused/explicit resolver：优先 current schematic，仅在唯一 schematic 时 fallback；精确目标不打开
  design，多窗口、重复 target、workspace 改变和无效 ADS 数据均拒绝，并返回稳定 bounded candidates。
- ADS2025 Help RAG 确认公开 window API 与 `SCHEMATIC_WINDOW=1`，但没有文档化 Window→Design 转换；因此保持
  side-effect-free adapter 注入，真实绑定留给 M3-07 ADS fixture 验收。
- 双 Python unit 各 179/179；正式 Ruff/format、strict mypy（48 files）、diff、generated 与秘密扫描通过。
  M3-04 已勾选并顺序认领 M3-05；ADS 仍处于退出状态。

### 2026-08-09 — G2 阶段门通过，M2 完成并认领 M3-01

- G2-01 由跨 70 秒独立 CLI `current`、重复 start 和 verified ControlMaster/state reuse 证明；G2-02 由
  profile/client/content 的 scope、ControlPath、state、release 与端口冲突回归证明。
- G2-03 复核正式 Addon 仅使用 owner-only QLocalServer，所有 TCP forwarding 绑定字面 IPv4 loopback，并隔离
  用户 SSH forwarding；正式源码无非 loopback bind/GatewayPorts 模式。
- Python 3.12.10/3.14 unit 再次各 143/143，diff、秘密模式和 M2-08 文档链接检查通过。M2 与 G2 三门全部
  勾选，按顺序认领 M3-01。

### 2026-08-09 — M2-08 文件传输策略与直接 SCP 往返通过，进入 G2 阶段门

- 冻结 `IC_Server_Local` 为不可达的 M0 历史 alias，不猜测、不回退、不改写旧证据；当前 `IC_Server` 以
  userone/UID 1000 完成 BatchMode 连接，正式 release、直接 SCP 与旧 ic-transfer 的职责已文档化。
- 非秘密 `pyproject.toml` 完成直接 SCP 上传/下载 round trip，三方 SHA-256 一致，远端目录/文件分别为
  0700/0600；精确复验后本地和远端 probe 均清理，无未知对象或进程残留。
- 新增 M2 文件传输策略并链接 README/迁移手册；正式 release 继续只走 `DeploymentManager`，SCP 不得覆盖
  staging/release、ADS 安装根、设计 workspace 或未知对象。M2-08 完成，接续 G2-01..G2-03。

### 2026-08-09 — M2-07 failure/stale 与真实 ADS 退出边界通过，释放 M2-08

- 新增五类 stale × 四命令零变更矩阵、current 后 Addon 丢失和复用 master 失败清理回归；修复仅限本次新建
  staging/release 的短暂只读复验竞态，既有或持续不一致仍 fail closed。
- 真实验证不存在用户、missing socket、重复 start、master 丢失与 ADS PID 消失；所有失败均保持或精确回滚
  owned 资源。ADS 关闭态最终 `addon_unavailable → status=absent`，本地 state/ControlPath/listener/SSH process 为零。
- Python 3.12.10/3.14 unit 各 143/143、M1-00 各 12/12、M0 各 46/46；正式 Ruff/format、mypy 1.20.2
  strict（40 files）、diff、generated 与秘密扫描通过。故意保留已记录的 fail-closed staging，不自动删除。

### 2026-08-09 — M2-06 lifecycle CLI 与真实 ADS 闭环通过，释放 M2-07

- bytecode-safe bootstrap 最终在 ADS GUI thread 启动 instance `18eee0d8-8a39-4734-a696-c00bd05558ec`；真实
  streamlocal tunnel、health、state identity、restart 和幂等 stop 全部通过。实际加载的 d675 release 与当前部署的
  e9d84e release 均无 `__pycache__/.pyc/.pyo`，Addon socket 保持 userone/0600。
- 首次成功 start 后发现通用 runner 的 `ControlPersist=60` 会使长期 lifecycle state 在空闲一分钟后失效。已将
  indefinite persistence 设计成显式 opt-in，并只由 lifecycle 使用 `ControlPersist=yes`；新增回归后跨 70 秒独立
  status 仍为 current，restart 后 master PID 1376，最终 stop 无本地 listener/process/ControlPath/state 残留。
- Python 3.12.10/3.14 unit 各 139/139、M1-00 各 12/12、M0 各 46/46；正式 Ruff/format、mypy 1.20.2
  strict（40 files）、diff、generated 与秘密扫描通过。M2-06 已勾选并释放认领，M2-07 READY。

### 2026-08-09 — M2-06 离线与无需 ADS 的 live 通过，等待 ADS Console 加载

- 实现完整 lifecycle 编排、六个顶层 CLI、稳定 JSON/exit code 与 loopback formal client；失败清理只处理本次精确
  forwarding/master，未知或 stale state/resources 一律 fail closed。立即重复 init 暴露 OpenSSH close 节点删除竞态，
  修正为有界等待 owned ControlPath 消失后，真实 created→reused 稳定通过。
- 新 release 为 `sha256-2741a6acdfb2ab77d8093eab`；streamlocal start 在当前无 listener 的 ADS socket 上按预期
  返回 `addon_unavailable`，本地 listener/master/control/state 无残留，status/stop 幂等结果正确；新 ADS socket parent
  已隔离创建且仍为空。双 Python unit 各 138/138、M1-00 各 12/12、M0 各 46/46，正式 lint/format/mypy 通过。
- 只剩真实 current health/state/stop 闭环；用户已明确批准一次性 bootstrap 和后续项目上传。该 2562-byte、
  SHA-256 `31234ccde9bf3172a019bc81d139fb555d5283b9fd0fc5e393dfc6fb9f518064` payload 已上传到新
  private runtime，回读 owner/UID/mode/size/hash 全部一致；当前等待用户在运行中 ADS Console 执行单行加载。
- 首次加载随后暴露 ADS embedded Python 会向 0700 release 写 `__pycache__`：部署验证按预期 fail closed，未清理未知
  entries。新 `codex-m206-live2` release 已 created→reused，更新 bootstrap 在 import 前禁用 bytecode，远端固定为
  2590 bytes/SHA-256 `f35b9f4b952474097c4ddbe08682aac44e931f6f1aa8dab54fea5065f819d76e`；等待 Console
  停止首次临时 Addon并重新执行同一加载路径。

### 2026-08-09 — M2-05 私有 state 与 stale identity 通过，释放 M2-06

- 新增 `state.py` 与测试：profile/client 隔离、严格有界 schema、私有路径、no-follow/inode 回读、同目录原子替换；
  任意 schema/type/mode/link/identity 异常 fail closed，clear 只删除已复验的精确 state，不清理未知运行资源。
- capture/inspect 绑定 health、ControlPath/master PID、loopback port 和远端 PID/UID/start ticks。真实 master 1675、
  ADS PID 3366/UID 1000/start ticks 9157 下六种 current/stale 转换全部命中，临时资源完整清理，未加载 ADS 新代码。
- Python 3.12.10/3.14 unit 各 121/121、M1-00 各 12/12、M0 各 46/46；正式 ruff/format、mypy 1.20.2
  strict（38 files）、diff、generated 与秘密扫描通过。M2-05 已勾选并顺序认领 M2-06。

### 2026-08-09 — M2-04 loopback forwarding 与端口冲突通过，释放 M2-05

- 新增 `forwarding.py` 及测试：只允许 loopback 两端，经 exact ControlMaster mux 动态 forward/cancel；控制客户端
  以 `-F none` 隔离用户 forwarding 配置，端口预占、master/request/readiness/cancel 失败均稳定且脱敏。
- Git OpenSSH live 首次 listener、同端口 conflict、cancel 释放、第二次 listener 与最终 cancel 全部通过；master
  正常关闭，48766 无 listener，本地无 SSH 进程或临时 probe/control 目录，未触碰 ADS 进程或远端文件。
- Python 3.12.10/3.14 unit 各 113/113、M1-00 各 12/12、M0 各 46/46；正式 ruff/format、mypy 1.20.2
  strict（36 files）、diff、generated 与秘密扫描通过。M2-04 已勾选并顺序认领 M2-05。

### 2026-08-09 — M2-03 真实隔离部署与幂等复用通过，释放 M2-04

- 用户明确批准后，以 Git OpenSSH ControlMaster 将修正 stdin 边界后的冻结 bundle 发布到新的 profile/client
  内容寻址 release；首次 `created`、第二次 `reused`，master 正常关闭，本地无 SSH 进程或临时 probe/control 目录。
- release/package 0700，manifest 与 19 个包文件 0600，均属 UID 1000/userone；精确 entry set、manifest 与全部
  SHA-256 回读一致，staging 为空且无缓存/字节码。ADS bundled Python 3.12 只读导入/CLI help 通过，未加载 ADS。
- Python 3.12.10/3.14 unit 各 105/105、M1-00 各 12/12、M0 各 46/46；正式 ruff/format、mypy 1.20.2
  strict（34 files）、diff、generated 与秘密扫描通过。M2-03 已勾选并顺序认领 M2-04。

### 2026-08-09 — M2-03 离线完成，等待具体远端部署授权

- 新增 `deployment.py` 与并行 unit：只接受 flat allowlist package，排除缓存/pyc，构建确定性 manifest/tar；
  profile scope、client ID 和 content digest 共同隔离 release，构造/导入均无远端或文件写副作用。
- 部署逐级创建并验证同 UID 0700 目录，经有界 SSH stdin 解包新 staging，回读精确 entry set、0600 文件、
  manifest 与所有 SHA-256，再 `mv -T -n` 原子发布；已有 release 只有完整复验后才可复用，未知节点不删除。
- Python 3.12.10/3.14 unit 各 105/105、正式 ruff/format、mypy 1.20.2 strict（34 files）通过。安全审批
  拒绝将当前 19-file/235520-byte bundle 写到新的 IC_Server 隔离根；随后只读确认目标仍不存在。等待用户
  对 PLAN 快照所列具体 digest 和目的地明确授权，不要求用户操作 ADS Console。

### 2026-08-09 — M2-02 SSH runner 与 ControlMaster 通过，释放 M2-03

- 新增 `ssh.py` 与专项 unit：本地始终 argv/`shell=False`，远端 argv 由 `shlex.join()` 精确引用；固定
  BatchMode/strict host key/no forwarding/no TTY/no agent/X11，清除 child environment 的 `ADS_BRIDGE_*`。
- stdout/stderr 组合上限、input 上限、timeout terminate/kill 和稳定脱敏 transport error 均通过；stale/未知
  ControlPath 只报错不删除。Win32 OpenSSH 普通直连通过但 ControlMaster 未实现；Git OpenSSH 已真实完成
  master 建立、两次复用、check 和 exit。
- Python 3.12.10/3.14 unit 各 99/99、M1-00 各 12/12、M0 各 46/46；正式 ruff/format、strict mypy、
  diff、generated 与秘密扫描通过。M2-02 已勾选并顺序认领 M2-03。

### 2026-08-09 — M2-01 配置/profile 解析通过，释放 M2-02

- 新增纯标准库 `config.py`：显式路径、`ADS_BRIDGE_CONFIG`、向上相关 `.env`、用户级 `.env` 五级发现；
  进程环境覆盖文件值但不变更进程环境，import 和解析均不写文件、不联网、不启动线程或子进程。
- profile 选择按显式参数、进程环境、配置文件、默认值排序；命名字段使用大小写精确后缀，绝不从默认或
  其他大小写继承。稳定 `scope_key` 为后续 case-insensitive state/runtime 文件系统提供隔离键。
- 严格校验配置大小/编码/语法/重复与未知 key、SSH target/用户、端口、绝对 POSIX path，并拒绝 runtime、
  token、socket 与测试 workspace 重叠以及 remote root 与 ADS 安装根重叠；token 内容从未读取。
- Python 3.12/3.14 正式 unit 各 84/84、M1-00 各 12/12、M0 各 46/46；正式范围 ruff/format、strict
  mypy、diff、生成物和秘密模式检查均通过。全仓 ruff 的 35 个结果均来自冻结的 M0/M1 spike 既有代码。
- 只读 SSH 复核发现 ADS 主进程仍在，但旧 endpoint 只有 stale socket 节点、没有 listener；未删除、重启、
  部署或加载任何远端内容。M2-01 已勾选并释放认领，M2-02 等待新对话按顺序认领。

### 2026-08-09 — 新对话交接冻结，释放 M2-01

- 当前窗口没有开始 M2-01 代码；已清除顶层、活跃认领表和任务项中的当前窗口认领，将 M2-01 设为
  `READY`，新对话可按协作协议直接认领。
- 新增“M2 新对话接力快照”，集中记录当前活动 socket、ADS 进程内已加载版本、最新完整 runtime、真实
  local status、workspace 哈希边界、最终测试门和脏工作树保护要求。
- 本次只更新接力文档和 README 状态；没有提交、暂存、恢复或修改任何个人配置及既有工作树内容。

### 2026-08-09 — M1-08 local status 通过，M1 关闭并认领 M2-01

- 新增 `status.py` 与最小 `cli.py`，console entry point 为 `ads-bridge`；`local status` 必须显式提供
  POSIX socket 路径，只调用固定 `health`，不会猜 profile、建立 SSH、写文件或触发 Addon lifecycle。
- JSON 固定为 `ads-bridge-local-status/1`，区分 ready、health operation failure、endpoint unavailable、
  invalid response 与 invalid configuration；exit code 分别稳定映射为 0/1/2，错误输出不包含底层异常细节。
- 新 runtime `/home/userone/ads-bridge-lite-m1-08-20260809-0040` 根/package 为 0700、16 个文件为 0600，
  逐文件 SHA-256 与本地一致。外部 CLI 对仍在运行的 ADS endpoint 返回 `state=ready`、`ok=true`，health
  handler、slot 与 GUI thread 同为 `140185037868480`，无需 ADS Console 操作。
- Python 3.12/3.14 各 67/67，ruff lint/format、strict mypy、diff、tracked generated-file 和秘密模式检查通过；
  最终 workspace 七文件哈希仍与 M1-00 基线逐项一致。G1-01..G1-03 全部通过，M1 关闭并认领 M2-01。

### 2026-08-09 — M1-07 request replay cache 通过，认领 M1-08

- 新增内部 `_request_cache.py`：对去除 request ID 后的规范化请求计算 SHA-256 fingerprint，固定保留
  128 个 active/completed identity；只淘汰 completed 项，不会为腾出容量遗忘仍在执行的请求。
- 相同 ID/请求在 queued/running 时返回 `REQUEST_IN_PROGRESS`，完成后返回缓存终态并标记
  `replayed=true`；相同 ID/不同请求返回 `REQUEST_ID_CONFLICT`。oversized final response 先转换为有界
  `RESPONSE_TOO_LARGE` 再缓存，避免重放第二次执行 handler。
- `AdsClient.call()` 支持调用者显式提供 canonical request ID，用于 transport timeout 后以完全相同请求安全查询；
  不会对 `completion_unknown` 自动生成新 ID 重试。
- fake server 复用正式 strict codec、`MainThreadDispatcher` 和 request cache，覆盖 protocol identity、异常封送、
  queue/running timeout、in-progress/replay/conflict、cache saturation/eviction 与 oversized replay；handler 单次执行。
  Python 3.12/3.14 各 60/60，ruff lint/format、strict mypy 通过。M1-07 已勾选，顺序认领 M1-08。

### 2026-08-09 — M1-06 admission limits 通过，认领 M1-07

- `AdsClient.call()` 新增 payload/deadline 参数并在访问 endpoint 前按固定 registry 校验；transport timeout
  与 request deadline 保持独立，running deadline 继续返回 `completion_unknown`。
- Qt endpoint 新增固定 16 connection/8 pending admission，拒绝路径不进入 dispatcher；状态输出暴露当前、
  峰值和拒绝计数，GUI handler concurrency 继续固定为 1。
- 确定性 ADS live probe 使用正式 decoder/identity 校验：1 个 leader 后的 12 个 follower 恰好 8 success、
  4 `QUEUE_FULL`；持有 16 个连接时第 17 个被拒绝。六项 checks 全真，探针 SHA-256 为
  `a5f50aedc5301ee435a28367eca8072bdbc7899ce8310d3f0865fcf436fdb069`。
- socket/探针为 0600、socket 父目录 0700；测试 workspace 七个文件与 M1-00 基线哈希逐项一致。
  Python 3.12/3.14 各 53/53，ruff lint/format、strict mypy 通过。M1-06 已勾选，顺序认领 M1-07。

### 2026-08-08 — M1-05 AdsClient.local 通过，认领 M1-06

- 新增独立 `client.py`：`AdsClient.local(socket_path)` 无构造副作用，每次 call 使用独立 Unix socket；
  socket parent/node 与 Linux peer UID fail closed 校验，缺失/stale/unsafe endpoint 分类稳定。
- response 限 512 KiB 单帧，严格 UTF-8/JSON，拒绝 duplicate key、NaN/Infinity、schema 与 identity mismatch；
  成功、host failure 与 timeout 均返回统一 `ExecutionResult`，不把 host failure 混为 transport exception。
- Python 3.12/3.14 各 49/49，ruff/format/strict mypy、diff、秘密与生成物检查通过；任务缓存和 pycache
  经路径/reparse 检查后已删除。远端三文件 SHA-256 与本地一致。
- ADS 自带 Python 3.12.2 live probe 验证显式 socket/timeout、owner/mode/SO_PEERCRED、成功/失败结果与
  identity 六项全真；handler thread `140185037868480`，socket 0600，workspace SHA-256 不变。
- M1-05 已勾选并清除认领；按依赖顺序认领 M1-06。

### 2026-08-08 — M1-04 Addon lifecycle/dispatcher 通过，认领 M1-05

- 真实 ADS 2025 capability 为 `PySide2.QLocalServer+Qt.QueuedConnection`，endpoint、queued slot、dispatcher
  和 handler 两轮均位于 GUI thread `140185037868480`；duplicate start 不创建第二实例。
- 两轮外部协议探针均验证 success、异常封送、running timeout `completion_unknown`、oversized-response fallback、
  post-identity protocol error 与恢复；每轮 first/recovered sequence 均为 1/2，`max_active_handlers=1`。
- endpoint socket 为 `userone:userone` 0600、父目录 0700；explicit stop 删除精确 socket，第二次 stop 幂等，
  restart 计数归零并再次通过完整 probe。测试 workspace SHA-256 全程不变。
- M1-04 已勾选并清除认领；按依赖顺序认领 M1-05，仅实现 local client，不提前实现 SSH/profile 或 M1-06。

### 2026-08-08 — M1-04 离线实现与 IC_Server 部署就绪，等待 ADS live

- 正式 `addon.py` 使用 lazy PySide2、`QLocalServer`、`Qt.QueuedConnection` 与 process-global lifecycle；
  `dispatcher.py` 固定 handler registry、单 GUI thread、异常封送和 `completion_unknown` timeout 边界。
- Python 3.12/3.14 单元测试各 42/42，ruff lint/format 与 strict mypy 通过；验收专用 raw protocol
  probe 不构成 M1-05 公共 client，覆盖成功、异常、running timeout、oversized response、identity 与恢复。
- runtime `/home/userone/ads-bridge-lite-m1-04-20260808-231927` 的根、package、socket 目录均为 0700，
  源码/探针为 0600；正式包逐文件 SHA-256 与本地一致。部署前后测试 workspace 聚合 SHA-256 均为
  `8b8804cc2c1b4101b530b764657bd2be81dfcd5e14790a5976adfe9bbc1127aa`。
- M1-04 尚未勾选；等待用户重新启动 ADS 后完成真实 Qt endpoint stop/restart 验收。

### 2026-08-08 — M1-03 统一结果与报告模型通过，认领 M1-04

- 新增内部 bounded JSON copy、稳定 error taxonomy、`ExecutionResult` 及 health/capability reports；
  所有模型均为标准库实现、显式 `__all__`，不绑定 Qt、socket、SSH、ADS API 或第三方运行时。
- response 固定为 protocol/request identity、ok/status、data/error/warnings/meta 九字段；success、failure、
  timeout 与 `not_started/completed/completion_unknown` 组合有强不变量，响应帧受 512 KiB 上限保护。
- 错误按 transport/protocol/auth/policy/queue/dispatcher/ads/server 分层，并提供稳定 category、默认
  retryability/HTTP 映射；未知 code fail closed 为 internal，details 拒绝非 JSON 和敏感字段名。
- health 只暴露 allowlisted server/process/ADS/workspace/dispatcher identity；capability 从固定 registry
  派生，raw Python/AEL 和 write 默认 false，dispatcher-required operation 不会在 dispatcher 缺失时可用。
- Python 3.12/3.14 各 32/32；M1-00 12/12；ruff lint/format、strict mypy、diff/生成物/秘密模式均通过。
  临时工具目录经检查后删除。M1-03 已勾选，顺序认领 M1-04；ADS live 验收时需重新启动 GUI。

### 2026-08-08 — M1-02 正式请求协议通过，认领 M1-03

- 新增 `schema.py`、`operations.py`、`protocol.py`：无第三方运行时依赖，固定 `ads-bridge/1`
  七字段 envelope、canonical lowercase UUID、不可变 registry、exact target/payload schema 和有界 JSON。
- 默认 registry 仅含 `health`、`capabilities`、`session.inspect`、`schematic.inspect_active`；
  不含 raw Python/AEL，也不支持请求驱动注册或反射式 dispatch。M1-02 只冻结元数据，不提前绑定 handler。
- R-011 解析顺序已修复：一旦 request ID 与 operation identity 合法，protocol/risk/deadline/target/payload、
  string/depth 等后续错误均保留同一 identity；非法或未认证前的 identity 仍可为空。
- Python 3.12/3.14 正式包各 19/19；M0 各 46/46；M1-00 双版本各 12/12。ruff lint/format、
  strict mypy、diff/行长/生成物/秘密模式检查均通过；临时工具缓存经检查后已删除。M1-03 已认领。

### 2026-08-08 — M1-01 包结构通过，认领 M1-02

- 建立 `pyproject.toml`、`src/ads_bridge/` 与正式 `tests/unit/` 骨架；公开 API 暂仅 `__version__`，
  import 不写文件、不联网、不启动子进程或额外线程，未提前引入 ADS/Qt 或 M1-02 实现。
- Python 3.12/3.14 单元测试各 4/4；两版 wheel 均构建成功，内容仅含 package skeleton、
  `py.typed` 与 dist-info，运行时依赖为空；M1-00 离线回归 12/12，diff/行长检查通过。
- wheel 临时构建目录经父目录、类型与 reparse point 检查后按精确路径删除并确认不存在。
  M1-01 已勾选，按顺序认领 M1-02。

### 2026-08-08 — M1-00 Qt event-loop IPC 通过，认领 M1-01

- 新增 disposable `spikes/m1_00/`：严格有界协议、外部 Unix socket client、Qt capability gate、
  QLocalServer queued endpoint 和 single/suite/stale probes；`tests/m1_00/` 在本地 Python
  3.12/3.14 与远端 Python 3.9 均 12/12。
- socket 父目录/节点分别为 0700/0600；所有 queued slot 与 ADS GUI thread ID 同为
  `140312527932864`。完整 suite 重复三轮均 10/10：typed exception 后恢复、100 ms
  `completion_unknown`、5 s/30 s 成功、4 caller 全部完成且最大 GUI 并发为 1。
- main window 与 schematic 切换均持续响应；首实例 22 个请求后 clean stop 移除 socket，外部
  stale check fail closed；同路径 restart 和 duplicate start 幂等，更新版 endpoint 再次 10/10。
- ADS 退出后 `hpeesofde` 消失、外部 client 正确报告 unavailable 且无 fallback；观察到 filesystem
  socket 节点残留，按 owner/mode/type/PID/connect 五项验证后安全删除，记录为 R-013/M2 输入。
- 测试 workspace 的 7 个关键文件在前、中、退出后三次 SHA-256 逐项一致。完整证据见
  [M1-00 Qt event-loop IPC 验收结果](../../../docs/m1-00-qt-ipc-results.zh-CN.md)。M1-00 已勾选，
  D-011 已接受；按顺序认领 M1-01，只建立正式包/测试/开发配置骨架。

### 2026-08-08 — H0 按维护者口径关闭，认领 M1-00

- 维护者明确接受新电脑现存个人配置变更与 HEAD 无 tag，不按严格 clean/tag 条件阻塞 D-01；
  `HEAD=origin/master=94ccc5b` 作为本次可恢复基线。
- M0 instance `46d420d1-2298-4b9c-b5ee-a97edf3a0bdc` 已从 ADS GUI thread 干净停止，
  `127.0.0.1:48765` 已关闭。
- ADS `sim-bootscript.sh` 第 38–39 行仅用 `lsb_release` 获取发行版与主版本，第 46–61 行在命令
  缺失时回退 `/etc/redhat-release`，第 65–119 行只据此拒绝 RHEL 3–7/SLES 12 等旧平台；
  RHEL 9.7 的 64 位、动态库、Qt、仿真和许可路径不依赖该结果。结合完整 M0 live 通过，D-04
  按“通过并保留非阻塞告警/旧 systemd failed 记录”关闭，不修改厂商脚本。
- H0-05、GH0-03、GH0-04 已按维护者验收口径勾选；认领 M1-00，修改范围限定为 disposable
  Qt event-loop IPC spike、对应测试/证据与本计划，不顺手启动 M1-01。

### 2026-08-08 — 新电脑与 IC_Server 完成 M0 live 复现

- 新电脑 `HEAD` 与 `origin/master` 同为 `94ccc5b`；Python 3.12.10/3.14 在 `-W error` 下各
  46/46。ADS 2025 Help、Virtuoso IC25 MCP 均完成真实检索；`virtuoso-bridge-lite` 新路径与
  `a04d335` 基线已确认。工作区保留迁移期个人配置变更，HEAD 尚无 tag，因此 D-01 未通过。
- `IC_Server` 为 RHEL 9.7；ADS 根为 `/opt/eda/agilent/ADS2025`，PDE 610、bundled Python
  3.12.2、Qt 5.15.10、X11 `:1`。FlexNet master 与 `agileesofd` v11.19.2 均 UP；启动成功但
  `redhat-lsb-core`/`lsb_release` 缺失，`ads-lmgrd-2025.service` 已 enabled，另有旧
  `ads-lmgrd.service` not-found/failed 记录；服务器重启恢复仍留在 D-04。
- M0 runtime 部署到 `/home/userone/ads-bridge-lite-m0-repro-20260808-213737`；直接 SCP 的 5 个
  文件传输前后 SHA-256 一致。新 token 文件为 0600，内容未进入 argv、日志、仓库或验收输出。
- dispatcher probe 4/4 checks 通过，三次调用在同一 GUI thread，异常正确封送；listener 仅绑定
  `127.0.0.1:48765`。health/capabilities、session/schematic live 均通过：读取
  `MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic`，返回 14 instances、5 nets、322 parameters，
  200 项 parameter 摘要正确截断。
- resilience 6/6 checks 通过，四个并发 caller 全部 HTTP 200；未授权、stale instance 和非法
  payload 分别得到预期 401/409/400，deadline 后 recovery 成功。测试 workspace 的 7 个关键
  OA/design/dataset 文件前后 SHA-256 逐项一致。

### 2026-08-08 — H0 本地交接基线冻结，等待远端发布和实际迁移

- 新增根 `README.md`、M0→M1 交接、新电脑/服务器迁移手册、迁移变量示例和 Help MCP
  配置示例；补充 `.gitignore`，避免新的 Python 缓存、虚拟环境、本地配置和秘密文件进入 Git。
- 文档将 `IC_Server_Local`、`/home/userone`、旧 runtime 和 `48765` 明确标为历史证据；新环境
  使用独立 SSH alias、路径和全新 token。服务器清单覆盖 ADS 安装根、经授权许可服务、
  GUI/DISPLAY、bundled Python、PySide2/Qt、SELinux/systemd 和 LSB/runtime compatibility。
- Python 3.11/3.13 在 `-W error` 下各 46/46；`git diff --check`、本次文档相对链接和交接文件
  秘密模式检查通过。测试产生的已跟踪 `.pyc` 变化已还原，没有混入交接成果。
- H0-01..H0-04 与 GH0-01..GH0-02 已勾选。本次 commit 冻结本地 M0/H0 基线；H0-05 保持
  READY，远端 push/tag 和新服务器 D-01..D-09、GH0-03..GH0-04 留待后续。
- 本地基线纳入 `.codex/skills/configure-ads2025-linux/SKILL.md`；审查确认该目录只有此文档，
  变更文件未命中 private key、Bearer literal、长 token 或 SSH public key 模式。
- 从 Git 基线移除 28 个历史上已跟踪的 `.pyc`。设置 `PYTHONDONTWRITEBYTECODE=1` 后重新运行
  Python 3.11/3.13，各 46/46 通过且没有重新生成 `.pyc`。

### 2026-08-08 — M0 完成，按用户要求停止

- 最终 instance `fab2b651-eba0-449a-a8cf-e66007155a69` 的 `session.inspect` 与
  `schematic.inspect_active` live 通过：读取
  `MyLibrary1_lib:BJT_IV_Gm_PowerCalcs:schematic`，返回 14 instances、5 nets、322
  parameters；200 项摘要上限正确截断。
- M0-07 最终 live resilience 6/6 checks 为 true；4 个并发 caller 全部成功，同一 instance、
  HTTP 200。100 ms deadline 本次 19 ms 完成；确定性 timeout/恢复/串行由本地测试覆盖。
- 最终 RPC 前后两个 `sch.oa`、一个 `.ds` 和一个 `.dds` 的 SHA-256 逐项一致；listener 仍仅
  绑定 `127.0.0.1:48765`。Python 3.11/3.13 各 46/46 通过。
- 完成 [M0 验收结果与 dispatcher 决策](../../../docs/m0-results-and-dispatcher-decision.zh-CN.md)：
  M0 证明 ADS GUI 只读 bridge 可行；in-process Python HTTP background thread 不进入生产。
  M1 下一步改为 M1-00，先验证 ADS 外部 bridge + Qt event-loop IPC/queued GUI slot。
- M0-01..M0-08 与 G0-01..G0-05 全部勾选；活跃认领已清除，按用户要求不启动 M1。

### 2026-08-08 — 最终 M0 runtime 已部署，等待一次 Console 切换

- ADS Help 确认公开只读 `app.find_windows_by_type(WindowType.SCHEMATIC_WINDOW)`。为解决
  Python Console 占据 `current_window()` 的语义冲突，实现保守 fallback：仅在恰好一个已打开
  schematic 时读取；零个或多个均拒绝，不切换 GUI、不打开设计。
- R-010 再次稳定复现：live `NO_ACTIVE_SCHEMATIC` 返回后，下次请求在无需 dispatcher 的
  `capabilities` 即超时。实现因此将已知领域错误改为 GUI callback 内的非抛出 typed result，
  再由 HTTP 层映射；生产化仍需在 M0-08 记录更严格的异常边界/Qt 方案。
- 新增 M0-07 live resilience probe，并增加 deadline `completion_unknown` 与非抛出领域错误
  回归；Python 3.11/3.13 在 `-W error` 下各 46/46 通过。
- 按 `ic-transfer` skill 将最终代码部署到
  `/home/userone/ads-bridge-lite-m0-final-20260808-161722`；目录 `0700`、文件 `0600`，上传、
  下载回读与最终文件 SHA-256 一致，临时校验目录已清理。等待 Console clean stop 旧实例并
  启动最终 runtime。

### 2026-08-08 — 主机/ADS 重启，等待重新 bootstrap M0-06

- 用户重启 `IC_Server_Local` 和 ADS；动态注入 `sys.modules` 的
  `ads_bridge_m0_runtime_06` 随旧 ADS 进程退出而消失，随后直接 import 返回预期的
  `ModuleNotFoundError`。这不是 runtime 文件丢失。
- SSH 只读核验确认 `/home/userone/ads-bridge-lite-m0-06-20260807-175226` 及三个关键模块仍在，
  目录 `0700`、文件 `0600`；新 ADS 主进程 PID 3299，端口 `127.0.0.1:48765` 当前空闲。
- 当前只需在新 ADS Python Console 重新执行完整 bootstrap；持久 Addon 自动加载属于 M2。

### 2026-08-07 — M0-06 首轮 live：session 通过，等待 active schematic

- 用户成功干净停止 M0-05 instance 并启动 M0-06 instance
  `9ccec285-a4cb-4bfe-8365-811ed0b9a642`；listener/dispatcher/GUI thread 均正常。
- agent 直接经 SSH tunnel 调用固定只读 RPC：`session.inspect` 返回 PDE context、
  `MyWorkspace1_wrk` 和 `MAIN_WINDOW`；`schematic.inspect_active` 按协议返回 HTTP 409
  `NO_ACTIVE_SCHEMATIC`，证明无 active schematic 时 fail closed。
- 已对 workspace 中两个原理图数据库 `sch.oa` 记录验收前 SHA-256；等待用户仅将一个已有
  schematic 窗口切为当前窗口，再重跑读取并比较哈希。
- 用户切换后重试在 `capabilities` 阶段即 transport timeout，证明尚未进入 schematic handler；
  SSH 诊断显示 listener fd 32 仍监听、accept backlog=2，两个新增 Python thread 均在
  `futex_wait_queue`。这使 R-010 再次复现，当前等待 Console 线程诊断以验证是否由 ADS
  embedded Python 离开 Console 执行态后暂停调度引起。
- 超时后重新计算两个 `sch.oa` SHA-256，均与验收前基线一致，确认目前没有设计数据库变化。

### 2026-08-07 — M0-06 只读 runtime 已部署，等待 Console 切换

- 实现固定 `session.inspect` 与 `schematic.inspect_active` handler；所有 ADS 访问经有界串行
  dispatcher 在 GUI thread 执行，只读取 active workspace/current window/current schematic，
  不自动打开或保存设计，不提供 raw Python/AEL/write。
- instance/net/parameter 返回稳定排序和每节 `1..500` 硬上限；非 schematic 窗口返回稳定
  `NO_ACTIVE_SCHEMATIC`。Python 3.11/3.13 在 `-W error` 下各 42/42 通过。
- 按 `ic-transfer` skill 完成 health、版本化目录上传、三文件下载回读和 SHA-256 比较；新建
  `/home/userone/ads-bridge-lite-m0-06-20260807-175226`，目录 `0700`、文件 `0600`，未覆盖
  正在运行的 M0-05。临时本地校验目录已安全清理。
- 当前仅等待 ADS Python Console 一次性停止 M0-05 listener 并加载 M0-06 runtime；随后 agent
  可直接经 SSH tunnel 完成真实只读 RPC 与无文件变化验收。

### 2026-08-07 — M0-05 完成

- 用户干净停止旧 server instance `568de1d5-7af0-46de-b1c5-ba8be596267f`，从修正版
  runtime 启动新 instance `b2253d34-66d4-4f9c-93dc-6e19a8b65ede`；listener 仍严格绑定
  `127.0.0.1:48765`。
- agent 直接经 SSH local forwarding 连续完成 3 次独立 `capabilities + health` smoke，均
  `ok=true`，中间无需 Console 活动。确认 ADS 2025、PDE context、PID 40087、UID 1000、
  `userone` 和 active workspace `MyWorkspace1_wrk`。
- capabilities 确认 dispatcher available、queue 8、GUI concurrency 1；health/capabilities
  available，session/schematic 尚未启用；两端 loopback、bearer required、raw Python/AEL/
  write false。
- M0-05 验收完成；R-010 暂未复现但保留到 M0-07；接续 M0-06 只读 session/window/
  active schematic 摘要。

### 2026-08-07 — M0-05 health 根因修复并部署

- Console 只读诊断确认 `ads-bridge-m0-server` 与 `ads-bridge-m0-dispatcher` 均 alive；直接
  `_health_snapshot` 返回 `AttributeError: keysight.ads.de has no attribute get_active_workspace`。
- ADS Help 的 `workspace_elements.md` 含过期 `get_active_workspace()` 示例；同一 Help 索引与
  Keysight 2025 bundled example `ui_common.py` 均使用 `de.active_workspace()`，与 live runtime
  一致。实现已改用后者。
- Console 诊断执行后 listener accept backlog 从 2 自动降至 0，表明线程未退出；将可能的
  embedded Python/GIL 调度问题登记为 R-010，留给重跑和 M0-07 验证。
- 修正版 Python 3.11/3.13 各 37/37 通过。按 `ic-transfer` skill 再次 health 成功，单文件
  上传/回读 SHA-256 均为
  `6d364cdf71a9d54e8fd06191fb5fdb27e60a7f7f13d00356724fb8760e2ef875`；临时回读副本已清理。
- 没有覆盖旧 runtime；新建可恢复目录
  `/home/userone/ads-bridge-lite-m0-05-fix-active-workspace`，目录 `0700`、文件 `0600`，
  server/dispatcher 继续使用已验证 SHA，等待 Console 一次 restart。

### 2026-08-07 — M0-05 首次 live RPC：capabilities 通过，health 待诊断

- 用户成功启动 listener：server instance `568de1d5-7af0-46de-b1c5-ba8be596267f`，
  ADS PID 40087，dispatcher available，GUI thread 与 M0-03 一致，queue 8、GUI concurrency 1。
- agent 无需 Console 操作即通过本地 loopback SSH tunnel 完成认证并取得 `capabilities`：
  `health`/`capabilities` available，session/schematic 尚未启用，raw Python/AEL/write 均 false。
- 首个 `health` 到达 ADS 并在 16 ms 内返回结构化失败；早期 smoke 输出遗漏 error object，
  已修复本地诊断。之后 listener fd 32 仍监听 `127.0.0.1:48765`，但 accept backlog 为 2，
  新请求超时。
- 新增 survivability 回归：empty tunnel readiness connection → health handler failure → 再次
  capabilities；Python 3.11/3.13 下 M0 各 37/37 通过。因此通用 HTTP 生命周期未复现 stall，
  下一步是从当前 ADS Console 只读取得 `_health_snapshot` 的安全异常摘要和 bridge thread 状态。

### 2026-08-07 — M0-05 runtime 就绪，等待一次性 listener bootstrap

- ADS Help MCP 确认：只有 ADS 应用上下文可用 app/UI 能力，`de.is_pde_app()` 用于判定；
  `de.workspace_is_open()` 与 `de.get_active_workspace()` 可只读取得当前 workspace。实现没有
  调用 `open_workspace()`、save、close 或任何设计写 API。
- `health` 已通过固定 handler 接入 dispatcher；`capabilities` 动态报告 dispatcher、queue、
  GUI concurrency 和 operation availability。客户端校验 response identity，并保持 token
  redaction。
- Python 3.11/3.13 在 `-W error` 下 M0 各 36/36 通过；期间发现并修复 Windows 测试会改写
  POSIX workspace 路径的问题，现保持 ADS 返回路径原文。
- 按 `ic-transfer` skill：health 为 healthy 0.1.0；上传目录 archive SHA-256 为
  `f4432fcc17bda883229a833a01cb3c88bb43c4f957b342b0afaf3fbe8e47e55e`。回读 server、
  dispatcher、runtime 的 SHA-256 分别为 `2863b8ee30d8d13732dee63fe01efaacddea3f123259b6621a3b36ebec69cce0`、
  `f806bc791c0e6e6381aa3b2f9c6dc96716a2f85f38ba44cb3fa65560264b516d`、
  `397073bee0fad90773860bab8f8a8a3eeab48a0e19361e1e9f15792398ff9833`，均与本地一致；
  临时回读副本已删除。
- 已物化到 `/home/userone/ads-bridge-lite-m0-05-20260807-172511`，目录 `0700`、文件
  `0600`、owner/group `userone`。远端自行生成 44-byte mode `0600` ephemeral token，
  内容未进入 argv、环境、仓库或输出。
- 下一步只需用户在当前 ADS Console 执行一次事先说明的 bootstrap；之后 agent 通过 SSH
  tunnel 自行完成 `capabilities` 与 `health` live RPC。

### 2026-08-07 — M0-04 完成

- 新增最小 `M0Client`：只接受字面 IPv4 loopback、固定只读 operation registry、严格响应
  identity/JSON/大小校验，并区分 transport failure 与应用错误；repr 不泄露 token。
- 新增 `SshTunnel`：SSH target 固定为 `IC_Server_Local`，`-L` 两端均固定
  `127.0.0.1`，无 shell、无 `-g`；token 不进入 argv，且从 SSH 子进程环境显式移除。
- Python 3.11/3.13 在 `-W error` 下 M0 各 30/30 通过。
- 真实 SSH probe 通过：本地 `127.0.0.1:54836` 经 tunnel 到达远端仅监听
  `127.0.0.1:34837` 的内存服务，HTTP 200、`ok=true`；没有写远端文件，临时 SSH/服务
  进程已自动清理。
- M0-04 验收完成；接续 M0-05，将 `health`/`capabilities` 接到 ADS dispatcher。

### 2026-08-07 — M0-03 live probe 通过

- 用户在事先说明后，于当前 ADS Interactive Python Console 启动纯 Python probe；ADS bundled
  Python 为 3.12.2。
- probe 返回 `ok=true`：值 `[1,2,3]` 均在同一 GUI thread `140502838799808` 执行，后台
  caller thread 与 GUI thread 不同；预期 `ValueError` 安全回传，四项 checks 全为 `true`。
- dispatcher 报告 backend `_pde_app.ui.execute_in_main_thread`、`available=true`、
  `gui_concurrency=1`、`max_pending_requests=8`；结果 JSON 文件写入成功。
- M0-03 验收完成；接续 M0-04 最小客户端与临时 SSH local forwarding。

### 2026-08-07 — M0-03 runtime 就绪，等待 ADS Console 人工检查点

- `userone` 的新 SSH 会话已具备 `ictransfer` 组权限；没有改用 SCP。将 ic-transfer staging
  中已核对的三个普通文件物化到 `/home/userone/ads-bridge-lite-m0-03-20260807-1702`，目录
  模式 `0700`、文件模式 `0600`，owner/group 均为 `userone`。
- `main_thread_dispatcher.py` SHA-256 为
  `f806bc791c0e6e6381aa3b2f9c6dc96716a2f85f38ba44cb3fa65560264b516d`；支持 Console
  结果行的 `live_dispatcher_probe.py` SHA-256 为
  `4cb173be5597c797cb9ef0bd19907e52734f36cc5166c7124463650ecfdbfde8`，上传和回读一致。
- 用户已重启 ADS；新 PID 40087，`DISPLAY=:1`，runtime 对 ADS 用户可读写。ADS 进程未继承
  `ictransfer` 附加组，但不再影响私有 runtime。
- probe 是纯 Python：不导入 `keysight.ads.de`，不读取、不修改、不保存任何设计；等待用户在
  当前 ADS Python Console 启动后回传 `ADS_BRIDGE_M0_LIVE_PROBE_RESULT=` 行。

### 2026-08-07 — M0-03 传输验证完成，等待 staging ACL

- 重新运行 ic-transfer health，返回 healthy 0.1.0；认证问题已解除。
- 通过 ic-transfer 上传 `spikes/m0/` 到 `ads-bridge-lite/m0-03-20260807-1545`，归档
  SHA-256 为 `93e78fb0964f30199ed6a3051345bba84f89622c8cb73ea39aa8d10f93296e40`。
- 回读 `main_thread_dispatcher.py` 后与本地 SHA-256
  `f806bc791c0e6e6381aa3b2f9c6dc96716a2f85f38ba44cb3fa65560264b516d` 完全一致；
  临时下载副本已清理。
- 服务公开文档和进程参数确认物理路径为
  `/srv/ic-transfer/data/ads-bridge-lite/m0-03-20260807-1545`。
- `userone` 无法遍历数据根：根目录为 `ictransfer:ictransfer`、模式 `750`；ADS 当前
  进程属于 `userone:userone`。`setfacl/getfacl` 已安装，但没有擅自修改服务器 ACL。
- 解除条件：对数据根和父目录只授予 traverse，对本次 staging 授予 `userone:rX`；
  验证可读后再明确告知并执行 ADS Python Console live probe。

### 2026-08-07 — M0-03 本地实现完成，等待 live probe

- 新增有界 FIFO `MainThreadDispatcher`、per-request result mailbox、结构化异常、
  deadline 状态和 GUI-thread identity guard。
- `_pde_app.ui.execute_in_main_thread()` 只在 `main_thread_dispatcher.py` 的 ADS factory 中
  出现；其余模块和 RPC thread 不直接引用 private API 或 ADS DE API。
- 新增纯 Python live probe：连续返回三个值、回传一个预期异常并核对 GUI/caller thread；
  不导入 `keysight.ads.de`，不读取或修改用户设计。
- Python 3.11/3.13 下 M0 全部 18 项测试均通过，包含并发串行、timeout 后恢复和异常信箱。
- 按 `ic-transfer` skill 先执行 health，服务返回 healthy 0.1.0；两次 upload 均返回
  `authentication required`，其中一次已允许读取用户级配置，结果不变。
- 未读取/输出 token，未改用 SCP，未向远端写文件，未向当前 ADS GUI 注入代码。
- 解除条件：用户在自己的终端运行 `ic-transfer config set` 并恢复 upload；然后重新认领
  M0-03，上传 `spikes/m0/` 并执行 live dispatcher probe。

### 2026-08-07 — M0-02 完成

- 在 `spikes/m0/` 实现纯标准库 listener spike；import 无网络副作用，显式 start 才监听。
- 强制 IPv4 `127.0.0.1`、256 bit bearer token、严格 UTF-8 JSON、固定四操作注册表、
  请求/响应上限和 fail-closed dispatcher 占位行为。
- `capabilities` 是 M0-02 唯一成功 operation；其他 ADS operation 在 M0-03 前返回
  `DISPATCHER_UNAVAILABLE`，不会误报已接入 GUI。
- Python 3.11 与 3.13 均在 `-W error` 下通过 11 项测试，覆盖 start/duplicate/stop、
  同端口 restart、认证、identity 防泄漏、oversize、duplicate JSON key 和静态白名单。
- 远端 ADS bundled Python 已只读确认为 3.12.2；源码流式执行因项目要求的
  `ic-transfer` 传输策略未获批准而没有进行，也没有向当前 ADS GUI 注入代码或写远端文件。
- 下一步：M0-03，只增加 `MainThreadDispatcher`、结果信箱和固定 read-only handler；
  不建立 SSH tunnel，不操作用户设计。

### 2026-08-07 — M0-01 完成

- 冻结 `ads-bridge/1` 的 M0 子集：HTTP/JSON envelope、四个 read-only operation、
  结构化错误、资源上限、deadline/去重语义和 GUI 单线程约束。
- 明确 ADS 端与 SSH tunnel 两端仅绑定 loopback；即使如此仍强制一次性 bearer token。
- ADS Help MCP 再次确认 `is_pde_app()`、current window、`WindowType` 和 Addon 入口；
  服务器安装示例确认 `_pde_app.ui.execute_in_main_thread()` 的实际形态。
- 8 个 JSON 示例全部解析成功，协议必需术语与四个白名单 operation 检查通过。
- 下一步：M0-02，只实现 listener、认证、严格解析、静态注册表和 lifecycle；ADS 主线程
  result roundtrip 由 M0-03 隔离实现。

### 2026-08-07 — F0 完成

- 完成参考项目、Virtuoso Help MCP、ADS 2025 Help MCP 和远端服务器调查。
- 确认 ADS 2025 具备实现类似远控桥的基础条件。
- 选择 Python Addon/RPC 作为现有 GUI 主桥，`keysight.ads.de` 作为无头设计通道，
  `hpeesofsim` 作为独立仿真通道。
- 下一步：M0-01，只冻结 read-only spike 的协议和安全边界，不开始写操作。
