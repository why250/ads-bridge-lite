# ads-bridge-lite

`ads-bridge-lite` 是一个类型化 Python SDK，让本地 Python 程序或 AI Agent 通过 SSH 调用已经运行的
Keysight ADS GUI。Bridge 在 ADS GUI 线程中执行固定、结构化操作，并返回明确的结果、错误与恢复语义。

项目默认不开放任意代码执行；设计写入必须使用服务端白名单目标、preview、CAS、save/re-read 和
fail-closed 错误边界。

## 从这里开始

- [PLAN.md](PLAN.md)：当前阶段、任务状态、checkbox、依赖和阶段门的唯一事实源。
- [规划文档索引](docs/plan/README.md)：分域规格、决策、风险与历史归档入口。
- [M4 typed SDK live runbook](docs/m4-typed-sdk-live-runbook.zh-CN.md)：当前 ADS 手工 attach 与 live 操作。
- [新电脑与服务器迁移](docs/new-pc-and-server-migration.zh-CN.md)：环境安装、迁移和真实 ADS 验证。

README 不维护第二份项目状态或验收记录。接管任务时先读 `PLAN.md` 的“当前交付”，再读其中链接的一个当前规格。

## 安装

项目要求 Python 3.11 或更高版本，运行时无第三方 Python 依赖：

```powershell
python -m pip install .
```

开发环境：

```powershell
python -m pip install -e ".[dev]"
```

正式交付前可运行完整门禁：

```powershell
python -m unittest discover -s tests/unit
mypy
ruff check src tests/unit tools
ruff format --check src tests/unit tools
python tools/verify_distribution.py
```

开发过程中只检查本次修改文件和相关测试；完整门禁的执行节奏见 [AGENTS.md](AGENTS.md)。

## Python SDK

稳定消费者入口是 `ads_bridge.sdk.AdsSdk`。Windows 调用远端 ADS 时，先通过项目的 profile/lifecycle 建立
loopback SSH forwarding，再连接明确的本地端口：

```python
from ads_bridge.sdk import AdsSdk

sdk = AdsSdk.forwarded(48766)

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

受限参数写遵循 `inspect → preview → apply`。constraint 名称和 exact target 由 ADS 端固定，调用方不能构造或替换
服务端 policy：

```python
state_call = sdk.parameters.inspect("<server-owned-constraint>")
if state_call.value is None:
    raise RuntimeError(state_call.execution.error)

preview_call = sdk.parameters.preview(state_call.value, "<proposed-value>")
if preview_call.value is None:
    raise RuntimeError(preview_call.execution.error)

apply_call = sdk.parameters.apply(preview_call.value)
if not apply_call.ok:
    raise RuntimeError(apply_call.execution.error)
```

preview 本身不授权写入；apply 会重新读取 ADS 状态并验证 target、fingerprint、preview 和 policy。timeout 或
`completion_unknown` 不表示 ADS 已取消操作，不得换 request ID 自动重试。

## 连接模型

调用路径固定为：

```text
Python / AI Agent → typed SDK → loopback SSH forwarding → owner-only local socket → ADS GUI thread
```

- ADS 已经由用户正常启动；Bridge 不负责启动或关闭 ADS GUI。
- 每个新 ADS 进程由用户在 Interactive Python Console 执行一次固定 bootstrap。
- bootstrap 默认只注册 read-only operation；typed write 必须使用单独、明确的服务端 allowlist。
- `AdsSdk.local()` 只用于与 ADS 位于同一 POSIX 主机的 owner-only Unix socket。
- `AdsSdk.forwarded()` 只连接已经验证的本地 loopback forwarding，不自行建立 SSH 会话。

具体 bootstrap 路径和当次允许的 operation 以 [M4 live runbook](docs/m4-typed-sdk-live-runbook.zh-CN.md) 为准。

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

`raw` 是显式 opt-in 的单用户开发能力，不是 typed SDK 的实现路径或安全边界。

## 安全边界

- local socket、runtime、state 和部署目录必须归 ADS 用户所有，并拒绝不安全权限与链接。
- 远程访问只经过 SSH loopback forwarding；Bridge 不监听远端 TCP 或 HTTP 端口。
- ADS host 调用串行进入既有 Qt GUI thread，不建立第二条后台执行线程。
- 默认 registry 不包含 raw Python/AEL；高风险能力必须使用独立 bootstrap 明确启用。
- 写操作必须绑定 exact workspace/library/cell/view/instance/parameter，并在 fresh snapshot 上重新验证。
- stale、save failure、timeout 和未知完成状态不得误报成功；需要 reconciliation 时禁止自动重放。
- agent 不得自行创建或替换用户 workspace；live target 和恢复方式必须由用户明确授权。

完整协议与安全语义见 [M0 协议与安全规格](docs/m0-protocol-and-safety.zh-CN.md)、
[M4 安全写规格](docs/plan/m4-loader-and-safe-write.md)和[决策与风险](docs/plan/decisions-and-risks.md)。

## 进一步文档

- [R0 raw script 契约](docs/r0-raw-script-contract.zh-CN.md)与
  [live runbook](docs/r0-live-smoke-runbook.zh-CN.md)
- [M2 文件传输策略](docs/m2-file-transfer-policy.zh-CN.md)
- [手工 Console attach 决策](docs/manual-console-attach-decision.zh-CN.md)
- [M0–M3 完成摘要](docs/plan/completed-m0-m3.md)
- [M5 仿真与数据规格](docs/plan/m5-simulation-and-data.md)

历史快照只用于追溯，不用于判断当前任务状态。
