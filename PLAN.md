# ads-bridge-lite 实施计划

> 本文件是跨对话、跨窗口协作的单一事实源。  
> 所有工作窗口开始前先读取本文件；完成任务后先补充验收证据，再打勾。  
> 最后更新：2026-08-09

## 当前接力状态

| 字段 | 当前值 |
| --- | --- |
| 当前阶段 | M2：SSH tunnel、部署、profile 与生命周期 |
| 当前任务 | M2-01：实现配置发现、环境变量和大小写敏感 profile |
| 当前状态 | READY（M1 与 3/3 阶段门已验收；M2-01 尚未开始、尚未认领） |
| 下一任务 | M2-01；通过后才认领 M2-02 |
| 阻塞 | 无；M2-01 以本地配置模型和离线测试为主 |
| 活跃认领 | 无；等待新对话认领 M2-01 |
| 最近完成 | M1-08 `ads-bridge local status`、稳定 JSON/exit code 与真实 endpoint smoke |
| 最近验证 | M1 双 Python 各 67/67；ruff/format/strict mypy；真实 local status ready，workspace 七文件哈希不变 |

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

## 活跃认领

| 任务 | 窗口/负责人 | 开始时间 | 修改范围 | 备注 |
| --- | --- | --- | --- | --- |
| 无 | — | — | — | M2-01 已释放，供新对话按协作协议认领 |

## M2 新对话接力快照

- 接力结论：M1 与 G1-01..G1-03 已全部通过；M2-01 仅曾登记认领，没有开始实现，现在为 `READY`。
- 当前 ADS 进程仍监听
  `/home/userone/ads-bridge-lite-m1-04-20260808-231927/socket/endpoint.sock`；进程内已加载 M1-06
  admission 代码，尚未加载 M1-07 request cache 或最新 Addon 文件。
- 最新完整 M1 包位于 `/home/userone/ads-bridge-lite-m1-08-20260809-0040`：runtime/package 0700、
  16 个文件 0600，逐文件 SHA-256 已与本地核对；它可作为 M2 部署输入，不得覆盖正在运行的旧 runtime。
- 外部 local status 已在 ADS bundled Python 3.12 上返回 `state=ready`、`ok=true`；health handler、slot 和
  GUI thread 均为 `140185037868480`。该检查不需要 ADS Console，但当前仍需人工让运行中的 ADS 加载
  全新 Addon 代码；M2-03/M2-06 负责消除此缺口。

  ```bash
  ssh IC_Server "PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/home/userone/ads-bridge-lite-m1-08-20260809-0040 \
  /opt/eda/agilent/ADS2025/tools/python/bin/python3.12 -m ads_bridge.cli local status \
  --socket /home/userone/ads-bridge-lite-m1-04-20260808-231927/socket/endpoint.sock \
  --timeout 5 --json"
  ```

- 测试 workspace `/home/userone/Desktop/MyWorkspace_wrk` 的七个关键文件最终 SHA-256 与 M1-00 基线逐项
  一致。M2 不得把 profile/state/runtime 产物写入该 workspace。
- 本地 M1 最终门：Python 3.12/3.14 各 67/67，ruff lint/format、strict mypy、diff、tracked generated-file
  和秘密模式检查均通过。
- 工作树尚未创建 M1 checkpoint commit。新对话必须先运行 `git status --short`，保留已有个人配置、删除项、
  `.gitignore` 与 `prompt/*` 改动，不得使用 `git add .`、restore、reset 或覆盖这些改动。
- 新对话第一步：完整读取本文件与 `README.md`，确认活跃认领仍为空，然后登记 M2-01 的新窗口、时间和
  修改范围；M2-01 只实现无副作用 config/profile 解析，不提前实现 SSH runner、部署或 lifecycle。

## 阶段总览

- [x] F0：ADS 2025 可行性调查
- [x] M0：现有 ADS GUI 的只读 RPC 闭环
- [x] H0：M0 交接与新环境迁移准备
- [x] M1：协议、结果模型与本地 Bridge
- [ ] M2：SSH tunnel、部署、profile 与生命周期
- [ ] M3：session/workspace/schematic 结构化读取
- [ ] M4：第一个安全写闭环
- [ ] M5：hpeesofsim、netlist 与 dataset 闭环
- [ ] M6：artifact、日志、timeout、取消与作业恢复
- [ ] M7：X11 窗口观察、截图与模态框恢复
- [ ] M8：安全加固、CLI、Agent skill、文档与发布

---

## F0：ADS 2025 可行性调查

**目标：** 确认 ADS 2025 是否具备实现 AI-native 远程控制桥的关键入口，并选择
GUI、无头设计和仿真三条执行通道。

- [x] F0-01：分析 `virtuoso-bridge-lite` 的执行面、传输面、产物面和知识面
  - 验收证据：
    [迁移指南](docs/virtuoso-bridge-study-and-eda-adaptation-guide.zh-CN.md)
- [x] F0-02：通过 Virtuoso Help MCP 和 ADS 2025 Help MCP 建立能力映射
  - 验收证据：确认 ADS Python Addon、XML-RPC 示例、主线程约束、AEL Process API、
    `keysight.ads.de`、`hpeesofsim` 和 dataset API。
- [x] F0-03：只读探测 `IC_Server_Local` 的 ADS GUI、Python、仿真器、dataset 和 X11
  - 验收证据：ADS PDE 610、bundled Python 3.12、`DISPLAY=:1`、真实 `.ds` 两个
    varblock、首个 DataFrame 为 510×1；`hpeesofsim -o` 在正确环境下可运行。
- [x] F0-04：形成架构、接口矩阵、风险和 M0 验收建议
  - 验收证据：
    [ADS 2025 远程控制桥可行性调查](docs/ads2025-remote-control-feasibility.zh-CN.md)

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
    [M0 只读 RPC 协议与安全边界](docs/m0-protocol-and-safety.zh-CN.md)；8 个 JSON
    示例均通过 PowerShell `ConvertFrom-Json` 校验；四个操作、loopback/token、安全禁项、
    64 KiB 请求、512 KiB 响应和 30 秒 deadline 硬上限均已检查。
- [x] M0-02：实现最小 ADS Python Addon server
  - 状态：DONE
  - 依赖：M0-01
  - 交付：可在 ADS Python Console 临时加载的 server；后续可封装为 Addon。
  - 验收：启动后仅监听 loopback；重复启动不产生第二个 listener；stop 后端口消失。
  - 验收证据：
    [M0 server spike](spikes/m0/ads_bridge_m0_server.py)、
    [临时 Console 加载说明](spikes/m0/README.md)和
    [标准库测试](tests/m0/test_addon_server.py)；Python 3.11/3.13 分别在
    `-W error` 下通过 11/11。测试确认仅绑定 `127.0.0.1`、同配置重复 start 复用同一
    instance、不同配置拒绝替换、stop 后端口关闭、同端口 restart 获得新 instance。
- [x] M0-03：实现并隔离 `MainThreadDispatcher`
  - 状态：DONE
  - 依赖：M0-02
  - 交付：对 `_pde_app.ui.execute_in_main_thread()` 的单点封装、能力探测和结果信箱。
  - 验收：连续调用返回结构化值；异常可回传；非 GUI thread 不直接调用 DE API。
  - 进行中证据：
    [dispatcher spike](spikes/m0/main_thread_dispatcher.py)、
    [live probe](spikes/m0/live_dispatcher_probe.py)和
    [dispatcher tests](tests/m0/test_main_thread_dispatcher.py)；Python 3.11/3.13 下 M0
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
  - 验收证据：[M0 client/tunnel](spikes/m0/m0_client.py)、
    [smoke client](spikes/m0/smoke_client.py)、
    [live SSH probe](spikes/m0/live_ssh_tunnel_probe.py)和
    [tests](tests/m0/test_m0_client.py)；Python 3.11/3.13 下 M0 各 30/30 通过。
    真实 probe 经本地 `127.0.0.1:54836` 到远端 `127.0.0.1:34837`，HTTP 200、
    `ok=true`；SSH target 固定为 `IC_Server_Local`，未写远端文件，临时进程已清理。
- [x] M0-05：在当前 ADS 会话完成 `health` 与 `capabilities` live test
  - 状态：DONE
  - 依赖：M0-03、M0-04
  - 验收：返回 `is_pde_app=True`、ADS version、PID、UID、active workspace、协议版本和能力集。
  - 进行中证据：[ADS runtime](spikes/m0/ads_runtime.py)、更新后的
    [M0 server](spikes/m0/ads_bridge_m0_server.py)、
    [live ADS smoke](spikes/m0/live_ads_smoke.py)和
    [runtime tests](tests/m0/test_ads_runtime.py)；ADS Help 确认 `is_pde_app()`、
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
  - 进行中证据：[ADS runtime](spikes/m0/ads_runtime.py)、
    [M0 server](spikes/m0/ads_bridge_m0_server.py)、
    [live read-only probe](spikes/m0/live_ads_readonly.py)和
    [runtime tests](tests/m0/test_ads_runtime.py)；固定 session/schematic handler、稳定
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
  - 验收证据：[live resilience probe](spikes/m0/live_ads_resilience.py)、
    [dispatcher tests](tests/m0/test_main_thread_dispatcher.py)、
    [server/runtime tests](tests/m0/test_ads_runtime.py)。最终 live 6/6 checks 通过：401、
    `TARGET_MISMATCH`、非法 payload、deadline bounded、deadline 后恢复、4 个并发 caller
    全部完成；100 ms 请求在 19 ms 内完成。确定性的 queued/running timeout、
    `completion_unknown`、无重复执行和串行由本地测试覆盖。旧 instance
    `089dffd7-1747-4a21-a5f3-a1d8365ccfbe` clean stop，同端口启动最终新 instance；
    Python 3.11/3.13 各 46/46 通过。
- [x] M0-08：记录 M0 结论并决定 dispatcher 生产化路径
  - 状态：DONE
  - 依赖：M0-06、M0-07
  - 验收：明确 `_pde_app` 是否可接受、Qt queued signal 是否需要验证、已知版本风险与降级方案。
  - 验收证据：[M0 验收结果与 dispatcher 决策](docs/m0-results-and-dispatcher-decision.zh-CN.md)。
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
  - 交付：根 [`README.md`](README.md)，明确项目状态、文档地图、本地验证和安全边界。
- [x] H0-02：建立 M0→M1 任务交接
  - 状态：DONE
  - 交付：[`docs/m0-to-m1-handoff.zh-CN.md`](docs/m0-to-m1-handoff.zh-CN.md)，明确
    可复用/不可生产化内容、R-010/R-011/R-012、M1-00 输入与验收条件。
- [x] H0-03：建立新电脑/服务器迁移和配置清单
  - 状态：DONE
  - 交付：[`docs/new-pc-and-server-migration.zh-CN.md`](docs/new-pc-and-server-migration.zh-CN.md)、
    [迁移变量示例](config/migration-values.example.env)、
    [Help MCP 配置示例](.codex/config.example.toml)和 `.gitignore`。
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
  - 验收证据：[M1-00 Qt event-loop IPC 验收结果](docs/m1-00-qt-ipc-results.zh-CN.md)。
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

- [ ] M2-01：实现配置发现、环境变量和大小写敏感 profile
  - 状态：READY
  - 认领：无；2026-08-09 已释放给新对话
  - 边界：只实现无副作用的配置/profile 解析、来源优先级、大小写隔离和验证；不实现 M2-02 SSH runner、
    M2-03 部署或 M2-06 lifecycle CLI。
- [ ] M2-02：实现 SSH runner、jump host 和 ControlMaster 复用
- [ ] M2-03：实现 Addon/server 文件部署与远端 client/profile 隔离目录
- [ ] M2-04：实现 local port forwarding 和端口冲突处理
- [ ] M2-05：实现 state 文件、stale PID/port 检测和远端 UID/PID 身份校验
- [ ] M2-06：实现 `init/start/stop/restart/status/profile` CLI
- [ ] M2-07：验证重复启动、ADS 未运行、Addon 未加载、SSH 断开和 stale state
- [ ] M2-08：记录 `IC_Server_Local` 文件传输策略；不得绕过项目约定的传输通道

**M2 阶段验收门：**

- [ ] G2-01：新本地进程可复用现有 tunnel 和 state
- [ ] G2-02：多 profile 的目录、端口和身份不冲突
- [ ] G2-03：daemon/RPC 永远不暴露到非 loopback 地址

---

## M3：session/workspace/schematic 结构化读取

**目标：** 提供 read-first 的稳定语义 API，让 Agent 不依赖截图理解当前 ADS 状态。

- [ ] M3-01：实现 session/window/workspace snapshot schema
- [ ] M3-02：实现 library/cell/view 列举和精确目标引用
- [ ] M3-03：实现 schematic instances、nets、pins、parameters reader
- [ ] M3-04：实现 active/focused target 解析和歧义拒绝
- [ ] M3-05：实现大设计的过滤、分页、大小上限和摘要
- [ ] M3-06：实现稳定 JSON CLI 和 Python facade
- [ ] M3-07：建立真实 ADS fixture/snapshot 与 parser 单元测试

**M3 阶段验收门：**

- [ ] G3-01：相同设计重复读取结果稳定且可比较
- [ ] G3-02：不依赖主题、缩放、窗口遮挡或截图
- [ ] G3-03：目标不明确时拒绝操作并返回候选项

---

## M4：第一个安全写闭环

**目标：** 完成“读取明确目标 → 修改一个白名单参数 → 保存 → 回读验证”的最小写操作。

- [ ] M4-01：定义 read/modify/replace/destructive 风险分类和 policy hook
- [ ] M4-02：实现参数类型、单位、范围和目标存在性校验
- [ ] M4-03：实现显式 transaction/save boundary
- [ ] M4-04：实现 dry-run/change preview
- [ ] M4-05：实现单参数 modify/save/re-read
- [ ] M4-06：验证错误时不保存，并记录 ADS undo/rollback 的真实边界
- [ ] M4-07：建立专用测试 workspace，不在用户当前设计上做破坏性测试

**M4 阶段验收门：**

- [ ] G4-01：只修改精确目标和白名单字段
- [ ] G4-02：保存后回读值一致，失败不会误报成功
- [ ] G4-03：测试前后产物和变更可审计、可恢复

---

## M5：hpeesofsim、netlist 与 dataset 闭环

**目标：** 将仿真建模为独立 job，完成 netlist → simulation → dataset → structured result。

- [ ] M5-01：实现 ADS install/runtime resolver，不以 `command -v` 作为唯一健康依据
- [ ] M5-02：实现每次 SSH 命令的 ADS boot environment 加载
- [ ] M5-03：实现 netlist generation/staging，并验证 include/PDK 路径
- [ ] M5-04：实现唯一工作目录中的 `hpeesofsim` job runner
- [ ] M5-05：同时解析 return code、stdout/stderr、正式日志和 terminal-failure 标记
- [ ] M5-06：实现 `keysight.ads.dataset` reader 和 DataFrame/summary schema
- [ ] M5-07：实现 `ds_export`/`dsdump` 降级路径和 CSV 导出
- [ ] M5-08：实现 license health、并行上限和资源元数据

**M5 阶段验收门：**

- [ ] G5-01：同一 netlist 可重复产生可验证 dataset
- [ ] G5-02：错误仿真不会因旧产物存在而误报成功
- [ ] G5-03：GUI Bridge 不参与 headless 仿真的生命周期

---

## M6：artifact、日志、timeout、取消与作业恢复

**目标：** 建立可靠的文件闭环和长任务状态机。

- [ ] M6-01：实现 owned remote work directory 和 retention policy
- [ ] M6-02：实现输入 staging、digest、输出验证和原子发布
- [ ] M6-03：实现 queued/running/succeeded/failed/timed_out/cancelled 状态机
- [ ] M6-04：实现 job ID、status、日志 tail 和 artifact manifest
- [ ] M6-05：验证 hpeesofsim graceful cancel 与 process-group 强制停止边界
- [ ] M6-06：定义 GUI task timeout 语义；client timeout 不宣称宿主任务已取消
- [ ] M6-07：实现失败保留、成功清理和 stale job 恢复

**M6 阶段验收门：**

- [ ] G6-01：失败不会覆盖上一次成功产物
- [ ] G6-02：清理只作用于具备 ownership 证明的目录
- [ ] G6-03：重启客户端后仍可查询或判定已有 job 状态

---

## M7：X11 窗口观察、截图与模态框恢复

**目标：** 建立不依赖主 RPC 通道的观察与恢复能力。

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

- [ ] M8-01：实现 token/session identity、审计、敏感日志脱敏和安全默认值
- [ ] M8-02：完成 capability negotiation 和 ADS version compatibility matrix
- [ ] M8-03：冻结 CLI、Python API 和 JSON schema
- [ ] M8-04：补齐 examples、故障排查、安装和升级文档
- [ ] M8-05：创建 Agent skill，写明触发条件、read-first 流程、风险和恢复方式
- [ ] M8-06：建立 daemon-free tests、recorded fixture tests 和最小 live smoke suite
- [ ] M8-07：完成版本、license、打包和发布检查

**M8 阶段验收门：**

- [ ] G8-01：新环境可按文档从零安装并通过 smoke test
- [ ] G8-02：Agent 默认先检查、后修改，危险动作不会被隐式执行
- [ ] G8-03：所有公开接口有稳定 schema、示例和失败语义

---

## 决策记录

| 编号 | 决策 | 状态 | 依据 |
| --- | --- | --- | --- |
| D-001 | 采用 GUI Bridge、Automation Worker、Simulator Worker 三条执行通道 | 已接受 | F0 调查 |
| D-002 | GUI Bridge 首选 ADS Python Addon，不以 AEL Process busy-loop 为主桥 | 已接受 | Keysight XML-RPC 示例与 AEL Process API 限制 |
| D-003 | RPC 仅绑定 loopback，远程统一经 SSH tunnel | 已接受 | 任意宿主代码执行的安全边界 |
| D-004 | GUI DE/UI 调用必须串行进入 ADS 主线程 | 已接受 | ADS Python 官方文档与示例 |
| D-005 | `[x]` 表示验收通过，不表示仅完成编码 | 已接受 | 跨对话协作规则 |
| D-006 | raw Python/AEL 默认关闭 | 暂定，M1 冻结 | 安全与审计要求 |
| D-007 | M0 使用有界 JSON/HTTP `POST /rpc`，不复刻 Keysight XML-RPC 示例 | 已接受 | M0-01 协议评审 |
| D-008 | M0 即使仅监听 loopback 也强制每实例 256 bit bearer token | 已接受 | 共享服务器上的 loopback 不提供用户隔离 |
| D-009 | GUI 请求全局串行；deadline 后不能宣称已取消，request ID 防止重复执行 | 已接受 | ADS GUI 主线程和 private dispatcher 的真实边界 |
| D-010 | M0 完成后先执行 H0 交接/迁移门；新环境通过 D-01..D-09 后才启动 M1-00 | 已接受 | 用户确认迁移到新电脑和新服务器，并同意先建立交接包 |
| D-011 | M1 GUI adapter 采用 user-only `QLocalServer` + `Qt.QueuedConnection`，外部 bridge 独立进程 | 已接受 | M1-00 三轮 live suite、窗口切换、并发、deadline、restart/stale 验收 |
| D-012 | M1 request 使用 `ads-bridge/1` exact envelope、canonical lowercase UUID、不可变 registry 与标准库 schema | 已接受 | M1-02 双版本测试、ruff 与 strict mypy 验收 |
| D-013 | M1 response 使用统一 9 字段 envelope；timeout 显式区分 `not_started` 与 `completion_unknown` | 已接受 | M1-03 双版本 result/error/report round-trip 与不变量测试 |

## 已知风险与待验证问题

| 编号 | 风险/问题 | 处理阶段 | 当前状态 |
| --- | --- | --- | --- |
| R-001 | `_pde_app.ui.execute_in_main_thread()` 是 private API | M0/M1 | M0 已隔离并 live 验证；仅保留 ADS 2025 版本锁定 fallback，M1 优先 Qt GUI slot |
| R-002 | `execute_in_main_thread()` 无直接返回值 | M0 | 已完成 result mailbox + Event live 验证 |
| R-003 | GUI task 的通用安全取消能力未知 | M0/M6 | M0 决定 running 后不强制取消，返回 `completion_unknown` 并等待真实完成 |
| R-004 | PDK/CDF 对参数修改和 netlist 的影响 | M4/M5 | 待专用 workspace 验证 |
| R-005 | SSH login shell 中 `hpeesofsim` 动态库环境不完整 | M5 | 已发现，待 resolver 实现 |
| R-006 | 当前服务器没有用户级 ads-bridge Addon 配置 | M0/M2 | 预期状态，尚未安装 |
| R-007 | 多窗口同时编辑本计划可能产生竞争 | 全程 | 通过认领表和最小修改约束降低风险 |
| R-008 | ic-transfer 服务健康但本地 upload 认证失败 | M0-03/M2 | 已解除；重新配置后 upload 成功 |
| R-009 | ic-transfer 数据根与 ADS 用户之间没有只读文件交接权限 | M0-03/M2 | 本次已解除：由继承 `ictransfer` 组的新 SSH 会话将已验证文件物化到 `userone` 私有 runtime；长期策略留待 M2 |
| R-010 | ADS embedded Python background listener 存在突发调度暂停 | M0-05/M0-07/M1 | 已复现且可自动恢复；30 秒最终并发通过，但 M0 HTTP background thread 不生产化，M1 先验证 Qt event-loop IPC |
| R-011 | M0 server 的 authenticated pre-dispatch validation error 未回显 request identity，严格 client 会拒绝 | M1 | M1-02 解析层已保证 identity 后所有校验错误回显 identity；server/client 端到端回归留在 M1-07 |
| R-012 | 当前 Help MCP、M0 client/live probe 含机器相关路径、SSH alias 和端口 | H0/M2 | H0 已建立盘点和示例；新环境不得复用旧 token/路径，正式 profile/config loader 留待 M2 |
| R-013 | ADS 正常退出未可靠触发 Python `aboutToQuit` socket 清理，filesystem socket 节点可能残留 | M1-00/M2 | M1-00 已证明外部 client 可 fail closed 识别 stale；M2 必须结合 profile、PID/session、owner/type/mode 和连接结果做精确清理 |

## 工作记录

按时间倒序追加简短记录；详细分析写入 `docs/`，这里只保留接力所需信息。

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
  [M1-00 Qt event-loop IPC 验收结果](docs/m1-00-qt-ipc-results.zh-CN.md)。M1-00 已勾选，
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
- 完成 [M0 验收结果与 dispatcher 决策](docs/m0-results-and-dispatcher-decision.zh-CN.md)：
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
