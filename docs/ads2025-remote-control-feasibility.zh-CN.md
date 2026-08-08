# ADS 2025 远程控制桥可行性调查

> 调查日期：2026-08-07  
> 目标：评估能否借鉴 `virtuoso-bridge-lite`，通过 Python + SSH 对 ADS 2025
> 实现面向 AI Agent 的远程控制。  
> 调查阶段：可行性验证；本阶段未向现有 ADS GUI 注入代码，也未修改远端工作区。

## 1. 结论

**可以实现，而且可以覆盖 `virtuoso-bridge-lite` 的大部分核心接口需求。**

ADS 2025 的推荐实现不是把 SKILL 替换成 AEL 后原样复制 Cadence 的 IPC 链路，而是采用
三条解耦通道：

1. **现有 ADS GUI 会话控制**：在 ADS 内加载 Python Addon，由 Addon 启动仅监听
   loopback 的 RPC sidecar；RPC 请求必须切换到 ADS GUI 主线程后，才能调用
   `keysight.ads.de.app`、当前窗口、当前 workspace 和 GUI AEL 功能。
2. **无头设计自动化**：在独立的 ADS Python 进程中导入 `keysight.ads.de`，用于不依赖
   当前 GUI 会话的 workspace、library、schematic、layout 和 netlist 操作。
3. **无头仿真与产物处理**：通过 SSH 运行 `hpeesofsim`，再用
   `keysight.ads.dataset`、`ds_export` 或 `dsdump` 读取和发布结果。

这与参考项目的核心思想一致：

```text
现有 GUI 会话内操作  -> ADS Python Addon/RPC -> GUI 主线程 -> de/app/AEL
独立批处理操作        -> SSH -> ADS Python automation process
独立仿真              -> SSH -> hpeesofsim -> .ds/log/raw -> dataset/parser
观察与故障恢复        -> SSH -> X11 window inspection/recovery
```

可行性不是“无条件完成”。当前最重要的风险是：Keysight 自带 XML-RPC 示例使用私有
`_pde_app.ui.execute_in_main_thread()` 将工作切回 GUI 主线程。该接口在 ADS 2025
实际安装中存在，但官方示例明确提示它属于 private functionality，可能在后续版本变化。
因此必须将它隔离在一个很薄的 `MainThreadDispatcher` 中，并建立版本探测和降级策略。

## 2. 调查依据

本结论综合了四类证据：

- `virtuoso-bridge-lite` 的架构、CLI、SKILL daemon、SSH transport、Spectre runner、
  X11 恢复代码以及本仓库的迁移指南；
- Virtuoso IC25 Help MCP 中关于 `ipcBeginProcess()`、`evalstring()`、`errsetstring()`
  和 Spectre 命令行仿真的资料；
- ADS 2025 Help MCP 中关于嵌入式 Python、AEL Process API、Python Addon、
  `keysight.ads.de`、`keysight.edatoolbox`、`hpeesofsim` 和 dataset API 的资料；
- 对 `IC_Server_Local` 的只读 SSH 探测和轻量级命令行验证。

Context7 中没有 Keysight ADS 的有效文档条目，因此 ADS 专有结论不使用 Context7 的
无关搜索结果，而以 ADS 2025 本地帮助和服务器安装为准。

## 3. Virtuoso 与 ADS 的关键机制映射

| 需求 | Virtuoso 实现 | ADS 2025 对应实现 | 判断 |
| --- | --- | --- | --- |
| 进入现有 GUI 会话 | SKILL 在 CIW 内加载 bridge | ADS Python Addon 在现有 PDE 内加载 | 可行 |
| 外部请求到达宿主 | SKILL 启动 Python daemon，TCP 经 SSH tunnel | Addon 内启动 Python RPC server，TCP 经 SSH tunnel | 可行 |
| 切换到宿主主线程 | SKILL IPC callback 本就在 Virtuoso 事件上下文 | `_pde_app.ui.execute_in_main_thread()`，或验证 Qt queued signal | 可行，有版本风险 |
| 原生脚本 escape hatch | `evalstring()` / `errsetstring()` | `keysight.ads.ael.call`、`de.ael`、加载 `.ael` 文件 | 可行，应默认受限 |
| 当前窗口和会话 | SKILL 查询窗口、cellview、Maestro | `de.app.current_window()`、`find_windows_by_type()`、`de.active_workspace()` | 可行 |
| 原理图/版图数据库 | OA + SKILL | `keysight.ads.de.db_uu` + AEL | 可行 |
| 独立电路仿真 | Spectre CLI | `hpeesofsim` CLI / `edatoolbox.ads.CircuitSimulator` | 可行 |
| 仿真结果 | PSF parser | `keysight.ads.dataset`、`ds_export`、`dsdump` | 可行 |
| GUI 外恢复 | X11 window discovery/dismiss | X11 window discovery/dismiss，匹配 ADS window class | 可行 |
| GUI 并发 | CIW 串行 | ADS GUI 主线程串行 | 必须串行 |

这里最需要避免的误区是：

> 外部 Python 中 `import keysight.ads.de` 不等于连接到已经运行的 ADS GUI。

服务器实测中，独立 ADS Python 进程返回 `de.is_pde_app() == False`，而且没有打开的
workspace。它创建的是 automation 上下文，不会继承现有 GUI 的窗口、未保存状态和
当前设计。要控制当前 GUI，仍然需要先在目标 ADS 进程内加载 Addon/RPC server。

## 4. 为什么 ADS GUI Bridge 应优先使用嵌入式 Python

### 4.1 Keysight 自带 XML-RPC 远控示例

ADS 2025 安装中实际存在：

```text
$HPEESOF_DIR/de/python/app/examples/ex_xml_rpc_server.py
$HPEESOF_DIR/de/python/app/examples/ex_xml_rpc_client.py
```

官方示例明确说明它用于“control ADS through XML RPC”。示例在 ADS 内启动
`DocXMLRPCServer`，并使用：

```python
_pde_app.ui.execute_in_main_thread(callback)
```

来保证 Design Environment API 在 GUI 主线程执行。官方同时明确指出：从其他线程直接
调用 Design Environment 功能不受支持。

这证明了 M0 最关键的能力：外部请求能够进入**现有 ADS GUI 进程**，并访问该进程的
当前 workspace、窗口和设计对象。

### 4.2 不能直接照搬官方示例

示例只是演示，不是可直接部署的服务：

- 监听 `0.0.0.0:8080`，不符合任意代码执行桥的安全要求；
- 使用没有认证、能力协商和请求大小限制的 XML-RPC；
- 使用无界的 threaded server；
- `execute_in_main_thread()` 返回 `None`，示例没有实现结构化结果回传；
- 私有 `_pde_app` API 没有兼容性保证；
- 没有 timeout、取消、审计、风险等级、文件产物和 stale state 处理。

实际桥应默认绑定 `127.0.0.1`，远程只允许经 SSH local forwarding 到达，并使用受限的
JSON 请求协议。主线程执行器可用 closure + result box + `threading.Event` 回传结果，
同时把 GUI 请求放进单一串行队列。

### 4.3 Python Addon 是合适的 bootstrap

ADS 2025 官方支持 Python 实现的 Addon，并可在 Tools > App Manager 中启用。Addon
模块可提供 `setup_addon()` 和 `shutdown_addon()`。推荐：

- `setup_addon()` 只建立非 UI 的 dispatcher、队列和 loopback server；
- 不在 setup 回调中直接创建/操作 UI；
- 所有 DE/UI 调用都通过主线程 dispatcher；
- `shutdown_addon()` 停止 listener、拒绝新请求并清理线程；
- 首次 M0 也可在 ADS Python Console 手工导入 server，以减少永久配置变更。

## 5. 为什么不把 AEL Process API 作为主桥

ADS 2022 Update 2 起提供 AEL Process API：

- `process_create_object()`；
- `process_start()` / `process_start_detached()`；
- `process_write_data()`；
- `process_read_line()` / `process_read_all()`；
- `process_is_ready_to_read()`；
- `process_wait_until_*()`；
- `process_quit()` / `process_kill()`。

它在方向上与 Virtuoso 的 `ipcBeginProcess()` 很相似：宿主脚本启动子进程并通过
stdin/stdout 交换数据。但是 ADS 文档没有提供等价于 Virtuoso IPC data handler 的
异步回调。示例中的异步方式仍是 AEL 自己循环检查 `process_is_ready_to_read_line()`。
长循环或阻塞 wait 会占用 GUI 事件线程，不适合作为长期远控入口。

此外，ADS 旧的 AEL Server API（如 `create_server()`、`start_server()`、
`send_server_command()`）已从 ADS 2022 Update 1 删除，ADS 2025 不能采用旧版
`session_loop.ael` 方案。

因此建议：

- 主桥使用 ADS 内嵌 Python server + GUI 主线程 dispatcher；
- AEL 作为领域 API 补充和逃生口；
- `boot.ael + task.ael + result.txt` 保留为冷启动/一次性批任务降级方案；
- 不在 AEL 中实现常驻 busy-loop daemon。

## 6. 推荐总体架构

```mermaid
flowchart LR
    Agent[CLI / Python / AI Agent]

    subgraph Local[本地]
        API[AdsClient / CLI]
        Policy[风险策略与 schema]
        Tunnel[SSH tunnel / SSH runner]
        Artifacts[本地产物]
    end

    subgraph Remote[IC_Server_Local]
        subgraph Gui[现有 ADS GUI 进程]
            Addon[Python Addon\nloopback RPC]
            Dispatch[MainThreadDispatcher\n串行队列]
            DE[keysight.ads.de/app]
            AEL[keysight.ads.ael / AEL]
        end

        Auto[ADS Python\nautomation process]
        Sim[hpeesofsim jobs]
        Data[dataset / ds_export / dsdump]
        X11[X11 observe/recovery]
        Files[唯一工作目录 / logs / artifacts]
    end

    Agent --> API --> Policy --> Tunnel
    Tunnel --> Addon --> Dispatch
    Dispatch --> DE
    Dispatch --> AEL
    Tunnel --> Auto
    Tunnel --> Sim --> Data --> Files
    Tunnel --> X11
    Files --> Artifacts
```

### 6.1 需要保持独立的服务

| 服务 | 作用 | 前置条件 | 并发建议 |
| --- | --- | --- | --- |
| GUI Bridge | 控制当前 ADS 会话、窗口和未保存上下文 | 目标 ADS 已运行并加载 Addon | 单队列串行 |
| Automation Worker | 独立读写 workspace、生成设计/网表 | ADS bundled Python、`DISPLAY`/automation 环境 | 每 workspace 独立进程 |
| Simulator Worker | 运行 `hpeesofsim` | 正确 ADS 环境和 license | 受 license/CPU 限制并行 |
| Artifact Worker | 解析 `.ds`、日志、raw、导出表格 | dataset API 或 ADS CLI tools | 可并行 |
| X11 Recovery | 窗口发现、截图、显式 dismiss | X11 display 和权限 | 独立于 GUI Bridge |

## 7. 建议的接口范围

### 7.1 M0/M1 必须接口

```text
ads-bridge init
ads-bridge start
ads-bridge stop
ads-bridge restart
ads-bridge status --json
ads-bridge capabilities --json
ads-bridge session inspect --json
ads-bridge windows --json
ads-bridge ael call <function> --args-json ...
```

建议的 Python 基础接口：

```python
client.health()
client.capabilities()
client.session.inspect()
client.windows.list()
client.ael.call(name, args)
```

初期不要默认提供任意 `exec(python_source)`。如果保留 raw escape hatch，应：

- 默认关闭；
- 只能通过显式配置启用；
- 标记为 `external` 或 `destructive` 风险；
- 限制 payload 和 deadline；
- 完整审计；
- 不把 Python 对象句柄跨请求暴露给客户端。

### 7.2 第一批语义能力

| 能力 | 推荐底层 | 当前判断 |
| --- | --- | --- |
| 读取当前 workspace | `de.active_workspace()` | 已由官方示例和远端上下文确认 |
| 读取当前窗口 | `de.app.current_window()` / `find_windows_by_type()` | 文档确认 |
| 读取 library/cell/view | `keysight.ads.de` | 文档确认 |
| 读取 schematic instances/nets/params | `de.db_uu` | 文档确认 |
| 创建/修改 schematic | `de.db_uu` transaction + save | 文档确认，需 live PDK 验证 |
| 创建/修改 layout | `de.db_uu` / AEL | 文档确认，需 live tech/PDK 验证 |
| 生成 netlist | `edatoolbox.ads.ADS.generate_netlist()` 或 GUI AEL | 文档确认，需选定主路径 |
| GUI 启动仿真 | AEL `de_analyze()`/任务专用 API | 可行，完成状态与取消需验证 |
| 命令行仿真 | `hpeesofsim` | 远端命令验证通过 |
| 数据集读取 | `keysight.ads.dataset` | 远端真实 `.ds` 验证通过 |
| 窗口列表 | `xwininfo` | 远端真实 ADS 窗口验证通过 |
| 模态框恢复 | X11 + `libXtst` | 依赖已存在，需 ADS 标题策略测试 |
| 当前窗口截图 | ADS/PySide2 或 X11 capture | 技术上可行，尚未 live 验证 |

## 8. 远端实测记录

### 8.1 ADS GUI 与环境

`IC_Server_Local` 当前状态：

```text
host: xunipc
OS: Linux 5.14 / x86_64
ADS root: /home/userone/eda/agilent/ADS2025
ADS PDE version: 610
ADS bundled Python: 3.12
GUI display: :1
current process cwd: /home/userone/MyWorkspace1_wrk
```

X11 实际发现了：

- `Advanced Design System 2025 (Main)`；
- 当前 BJT 原理图编辑窗口；
- 当前 BJT Data Display 窗口。

服务器具有 `xwininfo`、`libX11.so.6` 和 `libXtst.so.6`。没有发现 `xdotool`、
`wmctrl`、`xwd` 或 ImageMagick `import`，因此恢复脚本应像参考项目一样直接通过
`ctypes` 调用 X11/XTest，而不是依赖额外系统包。

### 8.2 Standalone Python 与当前 GUI 的边界

使用 ADS bundled Python 导入 `keysight.ads.de` 的实测结果：

```text
de_version=610
is_pde_app=False
workspace_open=False
```

这证明 standalone automation 能工作，但它不是当前 GUI 会话。当前 GUI 的 bridge
必须从 GUI 内启动。

### 8.3 hpeesofsim 环境陷阱

仅仅执行 `command -v hpeesofsim` 不足以证明 simulator ready。远端 login shell 中直接
运行二进制时，实测缺少：

```text
libhpeesofsim_private.so
```

设置 `HPEESOF_DIR`、ADS bin/lib 路径并 source ADS boot environment 后，
`hpeesofsim -o` 正常返回帮助，`ds_export` 和 `dsdump` 也可发现。

因此 `status` 必须分别验证：

1. 安装目录存在；
2. ADS boot environment 可加载；
3. `hpeesofsim -o` 实际可运行；
4. license 是否可用；
5. workspace 模型/PDK include 是否可解析。

这与 `virtuoso-bridge-lite` 每次 SSH 命令都重新加载 Cadence 环境的经验相同。

### 8.4 数据集读取

使用 ADS bundled Python 的 `keysight.ads.dataset`，已经成功只读打开：

```text
/home/userone/MyWorkspace1_wrk/data/BJT_IV_Gm_PowerCalcs.ds
```

结果：

```text
varblocks = ['Sweep1.DC1.DC', 'Sweep1.Sweep2.AC1.AC']
first dataframe shape = (510, 1)
```

因此仿真结果可以返回结构化 schema，不需要让 Agent 从截图读取波形。

### 8.5 当前未安装 bridge

当前没有检测到用户级 ADS Addon 配置，也没有发现示例使用的 8080 listener。换言之，
服务器具备实现条件，但现有 ADS 会话尚未加载任何 `ads-bridge` 代码。

## 9. 协议与安全建议

建议从一开始采用版本化请求，而不是复刻极简 XML-RPC：

```json
{
  "protocol": "ads-bridge/1",
  "request_id": "uuid",
  "operation": "session.inspect",
  "risk": "read",
  "deadline_ms": 30000,
  "target": {"profile": "default"},
  "payload": {}
}
```

响应至少区分：

- transport status；
- dispatcher/host status；
- ADS domain status；
- structured data；
- warnings/errors；
- artifacts；
- ADS/bridge version、PID、远端用户、request ID 和 timing。

安全基线：

- RPC 只绑定 `127.0.0.1`；
- 远程连接必须走 SSH tunnel；
- health 返回 PID、UID、ADS version 和 session identity，防止连错进程；
- 每 profile 独立端口、token、state 和 scratch；
- 请求体、响应体、deadline 和队列长度均设上限；
- GUI 写操作显式区分 `modify`、`replace`、`destructive`；
- raw Python/AEL 默认关闭；
- 文件传输不走 RPC payload，而走独立 artifact channel；
- 日志避免记录 license token、PDK 私有内容和完整任意代码。

## 10. Timeout、取消与并发边界

### GUI Bridge

- 所有 DE/UI 调用必须串行进入 GUI 主线程；
- RPC thread timeout 不等于 ADS 主线程任务已取消；
- 不应像参考项目的 daemon watchdog 那样默认向整个 ADS GUI 发送信号；
- 长任务应尽快转成 job，返回 job ID，再用 `job.status()` 轮询；
- 只有找到 ADS 官方任务 handle/cancel API 后，才能承诺细粒度取消。

### hpeesofsim

- 每个仿真使用唯一工作目录；
- 记录 PID/process group、stdout/stderr、正式日志和预期产物；
- 同时检查进程退出、terminal-failure 文本和产物完整性；
- 并行数受 license、CPU、内存和 PDK 约束；
- graceful cancel 与强制结束 process group 的行为需要单独 live test。

## 11. 建议的 M0 验收

M0 只验证 read-only 主闭环，不修改 schematic 或 workspace：

1. 在当前 ADS Python Console 手工加载最小 server，或启用临时 Python Addon；
2. server 仅监听 `127.0.0.1:<remote_port>`；
3. 建立 SSH local forwarding；
4. `health()` 返回 `is_pde_app=True`、ADS version、PID、UID 和 active workspace；
5. `session.inspect()` 返回当前窗口类型和当前设计名称；
6. 读取 BJT 原理图的 instance/net/parameter 摘要；
7. 人为触发一个无副作用的 API 错误，验证结构化错误边界；
8. 验证 client timeout 不会造成 server 线程泄漏或重复执行；
9. 重载/禁用 Addon，确认 listener 能干净退出；
10. 验证端口没有对远端非 loopback 地址开放。

M0 通过后，再进入第一个写闭环：

```text
读取明确目标 -> 修改一个白名单参数 -> 保存 -> 重新读取并验证
```

不要在 M0 同时实现原理图、版图、仿真和 DDS。

## 12. 实现优先级

### P0：必须先做

1. `MainThreadDispatcher` 可行性 live test；
2. loopback Addon server 的 clean start/stop；
3. health/capabilities/session.inspect；
4. SSH tunnel 与 profile/state；
5. hpeesofsim 环境 resolver；
6. 统一结果和错误模型。

### P1：首个有价值闭环

1. schematic 结构化 reader；
2. 白名单 parameter modify/save/re-read；
3. netlist generation；
4. hpeesofsim job runner；
5. dataset summary/CSV export。

### P2：扩展能力

1. layout reader/editor；
2. GDS/import/export；
3. DDS、波形截图和报告；
4. X11 模态框恢复；
5. job cancel、并行 sweep 和优化闭环；
6. Agent skill 和文档检索集成。

## 13. 最终建议

建议立项，架构名称可以先保留为 `ads-bridge-lite`，但不要直接复制
`virtuoso-bridge-lite` 的 daemon 协议和领域对象：

- 复用 transport/profile/state/artifact/result/policy 的工程思想；
- GUI executor 改成 ADS Python Addon + main-thread dispatcher；
- 将 public `keysight.ads.de` Python API 作为 ADS 领域层主接口；
- AEL 用于 Python API 缺口、GUI 命令和已验证的原生功能；
- hpeesofsim 永远作为独立 job adapter；
- X11 永远作为独立观察/恢复通道；
- 用 capability negotiation 隔离 `_pde_app` 私有接口的版本风险。

下一步最合适的工作不是创建完整包，而是完成上述 read-only M0。M0 能直接回答唯一仍未
由静态资料完全证明的问题：当前 ADS 2025 Linux GUI 中，主线程 dispatcher 能否稳定地
返回结构化结果、传播错误并在多次请求后保持会话可用。
