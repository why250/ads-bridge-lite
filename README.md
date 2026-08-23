# ads-bridge-lite

`ads-bridge-lite` 是让本地 Python 程序或 AI Agent 通过 SSH 调用已经运行的 Keysight ADS GUI 的薄桥。
Bridge 把 Python source 送入 ADS GUI 线程，在当前 ADS Python runtime 中执行，并返回结构化结果。

主 workflow：

```text
Local Python / AI Agent
→ SSH forwarding
→ running ADS GUI
→ ADS Python runtime / GUI thread
→ keysight.ads.*
→ bridge_result
→ Local Python / AI Agent
```

M4 参数读写和 M5 真实仿真是这条核心执行路径的 vertical proofs，不是继续扩展 typed RPC 的方向。

## 从这里开始

- [PLAN.md](PLAN.md)：当前阶段、任务状态和停机条件。
- [Core execution live runbook](docs/r0-live-smoke-runbook.zh-CN.md)：attach `script.execute` 并验证真实 ADS Python runtime。
- [M4 typed SDK live runbook](docs/m4-typed-sdk-live-runbook.zh-CN.md)：可选的参数写入与固定仿真 proof。
- [新电脑与服务器迁移](docs/new-pc-and-server-migration.zh-CN.md)：环境安装、迁移和真实 ADS 验证。

接管任务时先读 `PLAN.md` 的当前交付。不要把历史规格或能力对照表当成当前 backlog。

## 安装

项目要求 Python 3.11 或更高版本，运行时无第三方 Python 依赖：

```powershell
python -m pip install .
```

开发环境：

```powershell
python -m pip install -e ".[dev]"
```

开发过程中只检查本次修改文件和相关测试；完整门禁的执行节奏见 [AGENTS.md](AGENTS.md)。

## Python SDK

稳定消费者入口是 `ads_bridge.sdk.AdsSdk`。Windows 调用远端 ADS 时，先通过项目的 profile 建立
loopback SSH forwarding，再连接明确的本地端口。ADS 端需 attach 已有的 Python execution endpoint；
当前服务端函数保留历史名称 `manual_attach_raw_demo()`。

```python
from ads_bridge.sdk import AdsSdk

sdk = AdsSdk.forwarded(48766)

execution = sdk.execute_python("""
from keysight.ads import de

bridge_result = {
    "is_pde_app": de.is_pde_app(),
    "workspace_open": de.workspace_is_open(),
}
""")
if not execution.ok:
    raise RuntimeError(execution.error)

assert execution.data is not None
print(execution.data["result"])
```

每次调用使用独立临时 namespace，必须为 `bridge_result` 赋值。结果只支持 `None`、`bool`、`int`、
有限 `float`、`str`、`list`、字符串键 `dict` 及其组合。Workspace、Design、Qt、Dataset、Instance 等
ADS 对象应在 ADS 内转换成这些简单值。执行异常通过 `ExecutionResult.error` 返回 exception type、message
和有界 traceback；Bridge 不维护 persistent Python session。

### 可选的 proven workflows

已有的 typed read API 是可选 convenience。例如读取当前 session：

```python
session = sdk.read.inspect_session()
if session.value is None:
    raise RuntimeError(session.result.error)

print(session.value.workspace)
```

读取明确的 schematic：

```python
from ads_bridge import CatalogReference, SchematicPageRequest

target = CatalogReference(
    "/home/userone/Desktop/MyWorkspace_wrk",
    "MyLibrary_lib",
    "BJT_IV_Gm_PowerCalcs",
    "schematic",
)
result = sdk.read.inspect_schematic(
    target,
    include_parameter_values=True,
    page_request=SchematicPageRequest(max_items_per_section=100),
)
if result.value is None:
    raise RuntimeError(result.result.error)
```

参数读写使用 `inspect` 和 `set`。constraint 名称由 ADS 端固定；`set` 会写入、保存并回读：

```python
state_call = sdk.parameters.inspect("<server-owned-constraint>")
if state_call.value is None:
    raise RuntimeError(state_call.execution.error)

set_call = sdk.parameters.set("<server-owned-constraint>", "<proposed-value>")
if not set_call.ok:
    raise RuntimeError(set_call.execution.error)
```

可选的 `preview` 只显示当前值和拟议值，不授权写入。timeout 或完成未知不表示 ADS 已取消操作，不得换 request ID 自动重试。

最小真实仿真使用当前 bootstrap 固定的 workspace、design 和 DC 结果点：

```python
call = sdk.simulation.run(deadline_ms=30_000)
if call.value is None:
    raise RuntimeError(call.execution.error)

print(call.value.value_amperes)
```

当前这不是通用 simulation framework：它只运行已打开的
`MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic`，生成 fresh dataset，并读取一个固定的
`IC.i` DC 点。ADS 中必须已打开该 design，并已执行 live runbook 指定的 bootstrap。

## 连接模型

调用路径固定为：

```text
Python / AI Agent → AdsSdk.execute_python → loopback SSH forwarding → owner-only local socket → ADS GUI thread
```

- ADS 已经由用户正常启动；Bridge 不负责启动或关闭 ADS GUI。
- 每个新 ADS 进程由用户在 Interactive Python Console 执行一次固定 bootstrap。
- Python execution endpoint 注册现有 `script.execute`；typed write 和 simulation endpoint 仍使用固定服务端 target。
- `AdsSdk.local()` 只用于与 ADS 位于同一 POSIX 主机的 owner-only Unix socket。
- `AdsSdk.forwarded()` 只连接已经验证的本地 loopback forwarding，不自行建立 SSH 会话。

Core endpoint 的 bootstrap 和 smoke 见 [core execution live runbook](docs/r0-live-smoke-runbook.zh-CN.md)。
M4/M5 typed proof 使用独立 bootstrap；它不是 core execution endpoint。

## Profile 配置

机器相关信息放在未提交的 `.env` 或环境变量中，不写入源码：

```dotenv
ADS_BRIDGE_PROFILE=IC_Server
ADS_BRIDGE_SSH_TARGET_IC_Server=IC_Server
ADS_BRIDGE_REMOTE_USER_IC_Server=userone
ADS_BRIDGE_REMOTE_ROOT_IC_Server=/home/userone/.local/share/ads-bridge
ADS_BRIDGE_REMOTE_SOCKET_IC_Server=/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock
ADS_BRIDGE_LOCAL_PORT_IC_Server=48766
```

仓库只提交脱敏模板 [`config/migration-values.example.env`](config/migration-values.example.env)。字段、优先级和迁移检查见
[迁移手册](docs/new-pc-and-server-migration.zh-CN.md)。

安装后可查看 CLI：

```powershell
ads-bridge --help
ads-bridge local --help
ads-bridge lifecycle --help
ads-bridge raw --help
```

`raw` CLI 是核心 `script.execute` operation 的命令行入口；Python 调用方优先使用 `AdsSdk.execute_python()`。

## 使用边界

- local socket、runtime、state 和部署目录必须归 ADS 用户所有，并拒绝不安全权限与链接。
- 远程访问只经过 SSH loopback forwarding；Bridge 不监听远端 TCP 或 HTTP 端口。
- ADS host 调用串行进入既有 Qt GUI thread。
- Python execution 不是安全沙箱，只应在单用户控制的明确 bootstrap 下启用。
- `execute_python()` 中的 ADS 状态修改由调用方代码直接表达，只能操作用户明确授权的当前 workspace/design。
- typed parameter convenience 仍只允许服务端固定的 exact workspace/library/cell/view/instance/parameter。
- 非法目标/值、save 失败、timeout 和未知完成状态不得误报成功。
- agent 不得自行创建或替换用户 workspace；live target 必须由用户明确授权。

## 进一步文档

- [R0 raw script 契约](docs/r0-raw-script-contract.zh-CN.md)与
  [live runbook](docs/r0-live-smoke-runbook.zh-CN.md)
- [M2 文件传输策略](docs/m2-file-transfer-policy.zh-CN.md)
- [手工 Console attach 决策](docs/manual-console-attach-decision.zh-CN.md)
- [M0–M3 完成摘要](docs/plan/completed-m0-m3.md)
- [M5 仿真与数据规格](docs/plan/m5-simulation-and-data.md)

历史快照只用于追溯，不用于判断当前任务状态。
