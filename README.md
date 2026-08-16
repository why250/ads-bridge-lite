# ads-bridge-lite

`ads-bridge-lite` 的目标是通过 Python、SSH 和结构化协议，安全地远程观察与控制
Keysight ADS，使后续自动化具备清晰的目标、结果、错误和审计边界。

当前项目仍处于研究和实现早期。M0 已证明：本地客户端能够经 SSH tunnel 调用现有 ADS 2025
GUI 会话中的只读能力，并由 ADS GUI 主线程返回结构化结果。M1 已将该方向收敛为 ADS GUI 内的
user-only `QLocalServer`、严格协议/结果、同机 client、有界 admission/replay 和 local status CLI。
M2 已实现远程 profile、SSH、部署与 Addon 生命周期自动化；M3 已完成可比较的只读设计数据模型、真实 ADS 2025
adapter、版本化 fixture 与稳定 CLI。

## 当前状态

| 项目 | 状态 |
| --- | --- |
| F0：ADS 2025 可行性调查 | 已完成 |
| M0：现有 ADS GUI 的只读 RPC 闭环 | 已完成，5/5 阶段门通过 |
| H0：M0 交接与新环境迁移准备 | 已完成 |
| M1：协议、结果模型与本地 Bridge | 已完成，3/3 阶段门通过 |
| M2：SSH tunnel、部署、profile 与生命周期 | 已完成，3/3 阶段门通过 |
| M3：session/workspace/schematic 结构化读取 | 已完成，3/3 阶段门通过 |
| M4：正式手工 attach 与第一个安全写闭环 | 进行中；每个 ADS 进程一次的 Console bootstrap 是正式基线，自动 Addon 为后续可选增强 |
| R0：Raw Script Bridge MVP | 已完成；live 主路径、restart recovery、最终回归和 endpoint cleanup 均通过 |

跨对话的任务状态以 [PLAN.md](PLAN.md) 为唯一事实源。分域规格只定义范围和验收，不保存 checkbox、当前任务或活跃认领；
不要根据聊天记录、规格文档或冻结归档判断任务是否完成。

R0 demo 的最短复现路径、Python/AEL/CLI 示例、SSH profile、停止与恢复步骤见
[R0 raw script live smoke 操作手册](docs/r0-live-smoke-runbook.zh-CN.md)；协议语义见
[R0 raw script 执行契约](docs/r0-raw-script-contract.zh-CN.md)。

## 建议阅读顺序

1. 每次接管完整读取短版[任务状态计划](PLAN.md)。
2. 完整读取 PLAN “当前规格”链接的一个分域文档。
3. 只在当前规格明确引用或正在做回归/迁移时读取[决策与风险](docs/plan/decisions-and-risks.md)、
   [已完成阶段摘要](docs/plan/completed-m0-m3.md)或[历史工作记录](docs/plan/worklog-2026-08.md)。
4. 安装和迁移任务再读取[新电脑与服务器迁移手册](docs/new-pc-and-server-migration.zh-CN.md)与
   [M2 文件传输策略](docs/m2-file-transfer-policy.zh-CN.md)。

完整规划文档位于 [`docs/plan/`](docs/plan/README.md)；与参考项目的最终范围见
[能力对照](docs/plan/reference-parity.md)。拆分前长计划作为冻结证据保留，不进入日常阅读路径。

`spikes/m0/` 保存的是 M0 证据代码和人工验证脚本。除非正在复核 M0，不应把它当成 M1 的
正式包或长期部署目录。

## 本地快速验证

M0 代码只使用 Python 标准库；无需安装项目依赖。当前已验证 Python 3.11 和 3.13：

```powershell
git status --short
py -3.11 -W error -m unittest discover -s tests/m0 -v
py -3.13 -W error -m unittest discover -s tests/m0 -v
```

如果新电脑只有一个受支持的 Python，可先执行：

```powershell
python -W error -m unittest discover -s tests/m0 -v
```

M0 的参考结果是每个解释器 46/46 通过。换服务器后还必须完成迁移手册中的 ADS GUI、许可、
SSH、Qt 和只读能力检查；本地单元测试不能替代真实 ADS 验证。

## M1 正式包

正式 Python 包采用 `src/ads_bridge` 浅层布局，最低 Python 版本为 3.11。M1-02 提供版本化
`ads-bridge/1` request envelope、canonical UUID request ID、不可变操作注册表和严格 payload
schema；M1-03 提供统一 `ExecutionResult`、稳定错误分类及 health/capability 报告。M1-04 提供
ADS GUI 内的 user-only Qt Unix-socket endpoint、queued GUI dispatch 和显式生命周期；M1-05 提供
同机 Unix-socket client；M1-06 增加显式 payload/deadline 和 endpoint admission 上限；M1-07 增加有界
request-ID 去重与最终响应重放；M1-08 提供显式 local socket 状态 CLI。无需安装项目即可运行正式包单元测试：

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
python -W error -m unittest discover -s tests/unit -v
Remove-Item Env:PYTHONDONTWRITEBYTECODE
```

`pyproject.toml` 已配置 setuptools、ruff 与 strict mypy；开发工具只在 `dev` extra 中声明，
协议实现没有运行时依赖，也不会在 import 时联网、写文件或启动线程/子进程。

`AdsClient.local()` 中的 “local” 指与 ADS GUI 位于同一 POSIX 主机；它不建立 SSH tunnel，也不从
Windows 电脑直接访问远端 Unix socket。当前阶段必须显式提供由用户私有目录保护的 socket 路径：

```python
from ads_bridge import AdsClient, new_request_id

client = AdsClient.local("/absolute/private/runtime/socket/endpoint.sock", timeout_seconds=20.0)
request_id = new_request_id()
result = client.call(
    "schematic.inspect_active",
    payload={"max_items_per_section": 25, "include_parameter_values": False},
    deadline_ms=3_000,
    request_id=request_id,
)
```

client 会在连接前验证 socket 父目录、节点类型、owner 和 mode，并在 Linux 上验证 peer UID；响应必须是
单帧、有界、严格 UTF-8 JSON，且 request ID 与 operation 必须精确匹配。client transport timeout 与请求
deadline 相互独立；已开始执行后超过 deadline 会返回 `completion_unknown`，不得据此自动重试。

Addon 固定最多接受 16 个并存连接和 8 个 pending 请求，GUI handler 并发恒为 1；超出 pending 上限的
请求返回保留原 request identity 的 `QUEUE_FULL`，第 17 个连接会被拒绝。SSH/profile 发现属于 M2。

Addon 对规范化请求保留最多 128 个 instance-local request identity。相同 request ID 和完全相同请求在执行中
返回 `REQUEST_IN_PROGRESS`，完成后重放缓存终态并设置 `meta.replayed=true`；相同 ID 对应不同请求时返回
`REQUEST_ID_CONFLICT`。transport timeout 后只能使用调用前保存的同一 ID 和完全相同请求查询，不得换 ID
自动重试；缓存项被有界淘汰后不再承诺识别旧 ID。

### Local status CLI

在与 ADS GUI 同一 POSIX 主机上，可直接检查 socket 安全属性、peer identity、严格 response 和固定 `health`
操作。源码运行方式如下；安装项目后可将 `python -m ads_bridge.cli` 换成 `ads-bridge`：

```bash
PYTHONPATH=src python -m ads_bridge.cli local status \
  --socket /absolute/private/runtime/socket/endpoint.sock \
  --timeout 5 \
  --json
```

输出使用固定 `ads-bridge-local-status/1` schema。退出码 0 表示 health success，1 表示 endpoint 不可达、
响应非法或 health operation failure，2 表示 CLI/configuration 错误。M1 local 命令不会建立 SSH，也不会从
Windows 直接访问远端 Unix socket；profile、自动远程执行、部署和 Addon 生命周期属于 M2。

## M2 profile 配置

M2-01 提供无副作用的 [`load_profile()`](src/ads_bridge/config.py)：它只在显式调用时读取配置，不安装依赖、
不修改 `os.environ`、不创建目录，也不启动网络、线程或子进程。`.env` 配置发现优先级固定为：

1. `config_path=` 显式路径；
2. 进程环境中的 `ADS_BRIDGE_CONFIG`；
3. 从当前目录向上找到的第一个包含有效 `ADS_BRIDGE_SSH_TARGET` 或 `ADS_BRIDGE_REMOTE_ROOT` 赋值的 `.env`；
4. 用户级 `~/.ads-bridge/.env`；
5. 无配置文件，此时仍可完全通过进程环境提供 profile。

profile 选择优先级为显式 `profile=`、进程环境 `ADS_BRIDGE_PROFILE`、配置文件 `ADS_BRIDGE_PROFILE`、默认
profile。进程环境中的字段覆盖配置文件字段。默认 profile 使用不带后缀的字段；命名 profile 对每个字段使用
精确的 `_<profile>` 后缀：

```dotenv
ADS_BRIDGE_PROFILE=IC_Server
ADS_BRIDGE_SSH_TARGET_IC_Server=IC_Server
ADS_BRIDGE_REMOTE_USER_IC_Server=userone
ADS_BRIDGE_REMOTE_ROOT_IC_Server=/home/userone/.local/share/ads-bridge
ADS_BRIDGE_REMOTE_SOCKET_IC_Server=/home/userone/ads-runtime/socket/endpoint.sock
```

profile 名只允许 1..64 个 ASCII 字母、数字或下划线，且首字符必须是字母或数字。profile 和后缀大小写敏感；
`Lab` 不会读取 `_lab`、`_LAB` 或无后缀默认值。每个已解析 profile 还提供带大小写敏感摘要的 `scope_key`，供
后续 state/runtime 布局在大小写不敏感的本地文件系统上保持隔离。Windows 的进程环境变量名本身不区分大小写，
因此 Windows 上应把命名 profile 的字段集写入 `.env`，只用 `ADS_BRIDGE_PROFILE` 或显式参数选择 profile。

最小 profile 必须提供 SSH target 和非根绝对 POSIX remote root；可选字段包括 remote user、jump host/user、
remote socket、local/remote port、remote token 文件路径、ADS 安装根和专用测试 workspace。端口、用户、SSH
target 和路径均严格验证；runtime/token/socket 路径不得与测试 workspace 重叠，remote root 也不得与 ADS
安装根重叠。token 字段只保存路径，loader 不读取 token 内容。完整示例见
[迁移变量示例](config/migration-values.example.env)。M2-01 未执行 SSH、部署、端口转发或 Addon lifecycle。

```python
from ads_bridge import load_profile

profile = load_profile("IC_Server")
print(profile.ssh_target, profile.remote_root, profile.scope_key)
```

## M2 SSH runner

M2-02 提供纯标准库 [`SSHRunner`](src/ads_bridge/ssh.py)。构造 runner 只验证参数并生成短的、profile 隔离的
ControlPath，不创建目录、文件、线程或子进程；调用方必须先提供一个已经存在的绝对私有 control directory。
`run()` 只接受远端 argv 序列，内部用 POSIX `shlex.join()` 精确引用，不接受预拼接的原始命令字符串。本地
始终使用 `shell=False`，并移除 child environment 中全部 `ADS_BRIDGE_*` 值。

每个 SSH 调用固定启用 BatchMode、严格 host key 检查和有界连接尝试，并关闭密码/交互认证、TTY、agent/X11、
用户配置 forwarding、local command 和 host-key 自动写回。stdout/stderr 以 bytes 返回并共享 1 MiB 默认上限；
本地启动失败、超时、输出超限和 stream failure 使用稳定、脱敏的 `SSHTransportErrorCode`，远端非零退出码则
保留在 `SSHCommandResult`。无输入命令显式使用 `StdinNull=yes`；上传等有界 bytes 输入显式覆盖为
`StdinNull=no`，避免 OpenSSH 丢弃 stdin。jump host/user 直接取自解析后的 profile。

ControlMaster 必须显式调用 `ensure_master()` 建立；之后 `run()` 只复用已存在且经 `-O check` 验证的精确
ControlPath，没有 master 时执行普通直连。`is_master_running()` 和 `close_master()` 分别执行 `-O check` 与
`-O exit`。未知或 stale ControlPath 一律报错，M2-02 不删除节点；精确 stale 清理属于 M2-05。

```python
from pathlib import Path

from ads_bridge import SSHRunner, load_profile

profile = load_profile("IC_Server")
control_directory = Path.home() / ".ads-bridge" / "control"  # 预先创建并设为当前用户私有
runner = SSHRunner.from_profile(profile, control_directory=control_directory)
runner.ensure_master()
result = runner.run(("id", "-u"))
runner.close_master()
```

Windows 自带的 Win32 OpenSSH 10.0p2 可以完成普通直连，但截至 2026-08-09 仍只解析、不实现 ControlMaster，
实际会返回 `getsockname failed: Not a socket`。需要复用时必须通过 `ssh_executable=` 显式选择支持 Unix socket
multiplexing 的客户端；本机已用 Git for Windows 的 `usr/bin/ssh.exe` 完成建立、两次命令复用、检查和关闭。
不要在仓库配置中硬编码这台电脑的安装路径，新电脑应按实际安装位置选择并验证客户端。

## M2 local forwarding

M2-04 的 [`LocalPortForward`](src/ads_bridge/forwarding.py) 只允许本地
`127.0.0.1:<local_port>` 转发到 profile 中的远端 owner-only Unix socket；旧 M0 TCP endpoint 仍可显式使用
`127.0.0.1:<remote_port>` 作为兼容目标。`from_profile()` 在 `remote_socket` 存在时始终优先正式 Unix socket，
不会把同时存在的 legacy port 当作目标。构造与 profile 解析均无副作用；`start()` 先在本地独占探测端口冲突，
再建立/复用 M2-02 的精确 ControlMaster，通过短生命周期 `ssh -O forward` mux 请求增加 forwarding，并等待
loopback listener 就绪。重复调用同一对象的 `start()` 不会重复注册；`stop()` 使用精确相同的 specification
执行 `ssh -O cancel` 并等待端口释放。

master 建立时固定 `ClearAllForwardings=yes`，因此用户 SSH 配置中的 local/remote/dynamic forwarding 不会进入
长期连接。forward/cancel 控制客户端进一步使用 `-F none`，只携带显式 ControlPath 和唯一 loopback `-L`，
不会重新载入用户 forwarding 配置。端口占用、无法绑定、master 失败、请求失败、未就绪和取消失败均映射为
稳定、脱敏的 `ForwardingErrorCode`；M2-04 不写 state，也不声称跨进程识别 listener，持久化与 stale identity
属于 M2-05。

```python
from pathlib import Path

from ads_bridge import LocalPortForward, SSHRunner, load_profile

profile = load_profile("IC_Server")
runner = SSHRunner.from_profile(profile, control_directory=Path.home() / ".ads-bridge" / "control")
forwarding = LocalPortForward.from_profile(runner)
forwarding.start()
try:
    print(forwarding.local_endpoint)
finally:
    forwarding.stop()
    runner.close_master()
```

## M2 隔离部署

M2-03 的 [`build_deployment_bundle()`](src/ads_bridge/deployment.py) 只接收一个绝对、真实、扁平的
`ads_bridge` 源目录。它不遍历或打包 `__pycache__`、`.pyc`、`.pyo`，并拒绝其他子目录、symlink/reparse
point 和非 allowlist 文件；核心 Addon 文件必须存在。每个 regular file 的大小与 SHA-256 写入确定性
`ads-bridge-deployment/1` manifest。
bundle 使用固定 uid/gid/mtime、目录 0700、文件 0600 的无链接 tar；同一输入会得到相同 digest 和 archive。

远端路径固定为：

```text
<remote_root>/profiles/<profile.scope_key>/clients/<client_id>/
├── staging/
└── releases/sha256-<content-digest>/
    ├── manifest.json
    └── ads_bridge/
```

`client_id` 只允许 1..64 个小写字母、数字、下划线或连字符，由后续 state/CLI 持久化；profile 使用 M2-01 的
case-isolated `scope_key`，release 使用内容摘要，因此 profile、client 和不同源码内容不会碰撞。remote root 的
父目录必须已存在；deployer 每次只创建一个新目录，随即回读类型、UID 和精确 0700 mode，绝不 chmod 已有未知
目录。

[`DeploymentManager`](src/ads_bridge/deployment.py) 先在本地重新验证 tar，再通过有界 SSH stdin 解包到新的随机
staging 目录，回读精确 entry set、owner、mode、manifest 与全部 SHA-256，最后用 `mv -T -n` 同文件系统发布。
已存在的 release 必须完整复验后才返回 `reused`；未知文件、symlink、错误 mode/UID/digest 或发布碰撞全部
fail closed。失败 staging 不会被盲删，后续精确 stale/ownership 清理属于 M2-05。部署只准备文件，不建立
forwarding、不写 state，也不表示运行中的 ADS 已加载新代码。

仅对本次明确创建的 staging 和刚发布的 release，写入后的只读复验最多尝试 3 次、间隔 50 ms，以容纳远端
文件系统的短暂可见性延迟。既有 release 不使用该重试；任何不一致仍立即 fail closed，不重新上传、不覆盖也不
删除远端对象。

```python
from pathlib import Path

from ads_bridge import DeploymentManager, SSHRunner, build_deployment_bundle, load_profile

profile = load_profile("IC_Server")
bundle = build_deployment_bundle(
    profile,
    client_id="workstation-a",
    source_directory=(Path.cwd() / "src" / "ads_bridge").resolve(),
)
runner = SSHRunner.from_profile(profile, control_directory=Path.home() / ".ads-bridge" / "control")
result = DeploymentManager(runner).deploy(bundle)
print(result.state, result.release_root, result.bundle_sha256)
```

## M2 runtime state 与身份检查

M2-05 的 [`StateStore`](src/ads_bridge/state.py) 使用与远端部署一致的 profile/client 隔离键：

```text
<local_state_root>/profiles/<profile.scope_key>/clients/<client_id>/state.json
```

构造 store 不创建文件。首次 `save()` 只在已存在的父目录下逐级创建真实私有目录，POSIX 上严格要求当前 UID、
目录 0700 和 state 文件 0600；symlink/reparse point、未知文件类型或错误权限一律 fail closed。state 使用有界、
无重复 key、无未知字段的 `ads-bridge-state/1` schema，经同目录独占临时文件、flush/fsync 和 `os.replace()`
原子发布。替换失败保留旧 state 并只清理本次创建的临时文件；`clear()` 也只删除已复验的精确 `state.json`，
不会删除目录、未知 PID、端口、ControlPath 或远端资源。

[`RuntimeStateInspector`](src/ads_bridge/state.py) 在写 state 前交叉验证 `health` 中的 ADS PID/UID、精确
ControlPath 报告的 SSH master PID、本机 loopback listener，以及远端 `/proc/<pid>` 的 owner UID 和 field 22
启动时钟。后续 `inspect()` 只读区分 absent、current、stale ControlMaster、PID reuse、端口丢失、远端进程
消失/复用和 SSH 不可达；`current` 只表示这些持久化身份仍一致，不替代新的 health RPC。M2-06 lifecycle CLI
将组合 state identity 与实际 health。

## M2 lifecycle CLI

M2-06 的 [`LifecycleManager`](src/ads_bridge/lifecycle.py) 和顶层 CLI 把 profile、SSH、隔离部署、Unix-socket
forwarding、持久 state 与固定 `health` 调用组合为六个命令。构造 manager、解析 profile 和 `profile` 命令都不
创建文件、不启动 SSH，也不访问 endpoint；`profile` 报告不会输出 token 路径、token 内容或本地配置文件路径。

- `init` 创建本地私有 control/state 根并创建或复用内容寻址 release；只关闭本次被明确确认新建的 master。
- `start` 对 absent state 执行 deploy → forwarding → health → identity capture；current state 会复验实时 health；
  任意 stale state 都 fail closed，不自动删除未知资源。
- `status` 对 absent 返回成功诊断；只有 state 的 master/PID/port/remote process 身份仍 current 时才调用 health，
  并再次比对 Addon instance、启动时间和 PID/UID。
- `stop` 只取消已经完整识别为 current 的精确 forwarding，再关闭其 master 并清除精确 state；absent 幂等成功，
  stale 状态不做变更。`restart` 严格组合 `stop` 和 `start`。

Lifecycle 创建的 ControlMaster 显式使用 `ControlPersist=yes`，使独立 CLI 进程可持续复用同一 tunnel，直到精确
`stop` 将它关闭；通用 `SSHRunner` 仍默认使用有界的 60 秒 persistence。未知或 stale ControlPath 不会因此被删除。

M2-07 已验证重复 start、Addon/SSH/ADS 不可用和五类 stale identity：四个 lifecycle 命令对 stale state 均保持
state、listener、ControlPath 与进程不变；current identity 后 Addon 消失也保留 transport/state。只有本次 start
明确创建的 forwarding/master 会在失败时回滚；复用既有 master 时只取消本次 forward，不关闭该 master。

所有命令支持 `--profile`、`--config`、`--client-id`、`--control-dir`、`--state-root`、
`--source-directory`、`--ssh-executable` 和 `--json`。默认部署当前安装包中的 `ads_bridge` 源目录；Windows 上
需要用 `--ssh-executable` 选择真正支持 ControlMaster 的 OpenSSH。JSON 使用固定 `ads-bridge-lifecycle/1`
schema：退出码 0 表示命令成功，1 表示 Addon/SSH/deploy/state/stale 等运行失败，2 表示 CLI 或配置错误。

```powershell
python -m ads_bridge.cli profile --profile IC_Server --config .\bridge.local.env --json
python -m ads_bridge.cli init --profile IC_Server --config .\bridge.local.env `
  --client-id workstation-a --ssh-executable "C:\Program Files\Git\usr\bin\ssh.exe" --json
python -m ads_bridge.cli start --profile IC_Server --config .\bridge.local.env `
  --client-id workstation-a --ssh-executable "C:\Program Files\Git\usr\bin\ssh.exe" --json
python -m ads_bridge.cli status --profile IC_Server --config .\bridge.local.env `
  --client-id workstation-a --ssh-executable "C:\Program Files\Git\usr\bin\ssh.exe" --json
```

`init`/deploy 只准备不可变文件，无法从 ADS 外部强制 GUI 进程导入 Python。若 `start` 返回
`addon_unavailable`，它会精确撤销本次 forwarding，并只在 master 被明确判定为本次创建时关闭它。当前正式流程是：
agent 通过 SSH/CLI 部署并校验，用户在每个新 ADS 进程的 Interactive Python Console 中执行一次固定 bootstrap，
随后 agent 再建立 tunnel 并验证 health。agent 不控制 Console，也不通过键鼠粘贴代码。

ADS 从部署目录导入前必须先设置 `sys.dont_write_bytecode = True`（或在进程启动前设置
`PYTHONDONTWRITEBYTECODE=1`）。否则 embedded Python 会在 release 内生成 `__pycache__`/`.pyc`，后续完整复验将按
设计 fail closed。已经被污染的 release 不应原地删除或修补；应使用新的 client/release 隔离部署并重新加载。

## M2 文件传输策略

历史 `IC_Server_Local` 只保留在 M0 证据中，不是当前 profile，也不能在不可达时自动回退。当前 `IC_Server`
已经过 BatchMode 验证并获准直接 SSH/SCP；但正式 package release 仍只能由 `DeploymentManager` 通过受限 SSH
stdin、manifest 和内容寻址发布，不能用 SCP 覆盖 `staging/` 或 `releases/`。直接 SCP 仅用于明确授权、版本化的
bootstrap/probe 文件，并必须回读 owner、mode、size 和 SHA-256。完整上传、下载、失败保留与精确清理规则见
[M2 文件传输策略](docs/m2-file-transfer-policy.zh-CN.md)。

## M4 正式手工 Console attach

M4-00 当前不再把 ADS user Addon 自动启动、verified activation、原子升级或 rollback 作为 Bridge 功能开发的前置条件。
每个新 ADS 进程由用户在 Interactive Python Console 中执行一次固定、文档化 bootstrap；endpoint ready 后，协议、
GUI 主线程调度和全部已注册 allowlisted operations 与自动加载方式没有区别。

正式边界如下：

- agent 通过 SSH/CLI 部署、校验和检查 endpoint，但不控制 Console；
- 用户只执行固定 bootstrap，不向远程请求开放代码、模块或路径参数；
- bootstrap 重复执行必须返回 `already_running`，不得创建重复 endpoint；
- 成功输出结构化 ready 结果，失败在 Console 中保留可诊断异常；
- ADS 退出或重启后，用户需要再次执行同一 attach 流程；正常 stop/about-to-quit/atexit 会按最初绑定的
  device/inode 清理 endpoint；若宿主退出未执行 Python cleanup，下一进程只有拿到 mode-0700 socket 目录的排他锁、
  验证 owner/mode/link/device/inode 并证明没有 listener 后，才恢复同 UID 的 stale socket；
- attach 后必须通过 health、session、catalog 和 schematic smoke。

当前 `IC_Server` 上的固定 Console 入口是：

```python
from pathlib import Path; _p=Path("/home/userone/.local/share/ads-bridge/manual/bootstrap.py"); exec(compile(_p.read_bytes(), str(_p), "exec"), globals())
```

该文件固定选择已验证的 `manual-readonly` 内容寻址 release 和
`/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock`，不接受远程传入的 Python、AEL、模块或路径。
同一 ADS 进程重复执行上面同一行应返回 `already_running=true`。

切换到该模式时，应在 ADS 停止后精确停用或移除当前未验收成功的本工具自动 Addon 注册，避免 clean start
继续显示 loader 错误；不得覆盖其他 Addon、未知 XML 或未知文件。

维护者使用 `ads-bridge runtime disable` 完成停用。该命令要求 ADS 和 Data Display 都已停止，先完整验证固定
loader、activation、release、注册文件 owner/mode/link/content，再只把精确 canonical 注册中的 `Enabled="1"`
原子替换为 `Enabled="0"`；已停用时幂等，任何未知或并发变化均 fail closed。

该选择只降低无人值守程度，不改变 Bridge 启动后的功能、性能或安全 operation registry。详细决策见
[手工 Console attach 作为正式启动基线](docs/manual-console-attach-decision.zh-CN.md)。

R0 另提供显式 opt-in 的 Python/AEL raw script endpoint。它不是默认只读 manual attach 的一部分，能够执行调用方
提供的任意 ADS 进程内代码；请求、结果、stdout/stderr、异常、AEL `CmdOp` context、CLI 和恢复边界见
[R0 raw script 执行契约](docs/r0-raw-script-contract.zh-CN.md)。

此前实现的固定 loader、`runtime install/check/status/activate/rollback`、activation CAS 和迁移恢复代码作为研究资产
保留，但尚未完成真实自动启动生产验收，也不再阻塞 M4。自动 Addon、进程内 release 切换、原子升级/rollback 和
启动诊断统一推迟到 M8-15 GO/NO-GO；不得把已有离线测试结果描述为自动启动已可用。

## M4 设计操作 policy

M4-01 提供独立于传输层 `RiskLevel(read/write/run)` 的设计状态风险分类：`read`、`modify`、`replace` 和
`destructive`。`DesignPolicyHook` 是不可变、default-deny 的执行前门；每个精确 operation 固定 target kind、必要
precondition、preview/save/confirmation 要求和 audit fields。未知 operation、risk/target 不匹配或任一证据缺失都会返回
版本化 `ads-bridge-policy-decision/1` deny 结果，operation handler 不应启动。

```python
from ads_bridge import DEFAULT_DESIGN_POLICY

visible_policies = DEFAULT_DESIGN_POLICY.registered_policies(
    ("health", "session.inspect", "catalog.list", "schematic.inspect_active", "schematic.inspect")
)
assert all(policy.risk_class == "read" for policy in visible_policies)
```

默认 policy 已为后续 `schematic.parameter.set` 固定 `modify` 契约，但当前正式 manual registry 尚未注册该 operation，
所以能力投影不会公开它，也不能执行设计写入。`PolicyEvidence` 只能由后续可信校验/preview/save/confirmation 层构造；
请求中的裸布尔值不能直接作为已满足证据。`replace` 和 `destructive` 还必须验证并审计 confirmation。M4-02..M4-05
将依次补齐具体参数校验、save boundary、preview 和单参数执行闭环。

M4-02 的 `ParameterValidator` 只消费已经结构化读取的完整 `SchematicSnapshot`，不访问或修改 ADS。每个
`ParameterConstraint` 必须绑定精确 schematic view、instance master、instance 和 parameter，并显式声明值类型、writable、
单位换算、范围、枚举或文本上限；没有通用 ADS/PDK 单位猜测。constraint 只能来自服务端持有的不可变
`ParameterConstraintRegistry`，RPC 请求只引用其名称，不能提交或覆盖 writable/type/unit/range。当前归一化值与完整 constraint
共同生成 SHA-256 fingerprint，proposal 校验必须携带匹配的 `expected_current_fingerprint`，因此 target、语义值、单位表或范围
变化都会 fail closed；仅改变等价原始表示（例如 `1000 mV` 与 `1 V`）目前不视为语义变化，原始表示 CAS 留给后续加固。

```python
from ads_bridge import ParameterConstraintRegistry, ParameterValidator

registry = ParameterConstraintRegistry((approved_constraint,))  # server-owned configuration
validator = ParameterValidator(registry)
state = validator.inspect(schematic_snapshot, approved_constraint.name)
validated = validator.validate_change(
    schematic_snapshot,
    approved_constraint.name,
    "2.5 V",
    expected_current_fingerprint=state.fingerprint,
)
```

该结果只证明 exact target、当前值 CAS、类型/单位/范围和白名单约束通过；它不会调用 handler、修改内存设计或保存文件。
公开的 state/change 对象是可序列化、可复验的数据，不是授权 token；后续执行层必须使用服务端 registry 和 fresh snapshot
重新验证。具体 constraint 的 writable/type/unit 仍须用 ADS 2025/PDK fixture 证实，M4-03..M4-05 通过前不能执行设计写入。

M4-03 的 `WriteBoundary` 用固定阶段记录 validated/prepared、memory mutation、design update、transaction commit、save API
返回和独立 re-read。`SAVE_RETURNED` 只表示 save 调用权威返回，不表示 durable 或 atomic；公开结果始终
`atomic=false`。失败只在 mutation 未开始，或 transaction rollback 返回且独立旧值回读匹配时，才能声明
`failed_no_change`。save 已开始后的失败/未知不能靠进程内 rollback 清除，必须保留 `partial`/`completion_unknown` 和恢复要求。

M4-04 的 `ChangePreviewService` 生成稳定 `ads-bridge-change-preview/1` dry-run，绑定 server-owned constraint/policy digest、
精确目标、current/proposed 归一化值、risk/preconditions、save impact 和 expected fingerprint。preview 明确
`authorizes_execution=false`；执行前必须对 fresh snapshot 重新验证。M4-05 的 `ParameterWriteExecutor` 是尚未注册生产 operation 的
注入式编排器：只接受 raw scalar 和 CAS/preview token，不接受客户端提供的 constraint 或 validated object；它按
fresh read→validate/preview/policy→transaction→mutation→update→commit→save return→independent re-read 串行执行一次，绝不自动重试。
每次请求在 transaction 前先写入 owner-only、跨进程加锁、原子替换并 fsync 的持久 reconciliation journal；request ID
与完整五项写意图摘要绑定。transaction open 状态不明或 mutation started 后的 `partial`/`completion_unknown` 会锁住
exact target；只有明确 no-change 或 save 后独立回读成功才能 finalize。rollback 必须显式返回且旧值独立回读匹配，
否则保留恢复要求；journal finalize 失败也不能误报成功。

ADS 2025 ordinary-scalar adapter 只使用 public `de.db.Transaction`、`db.Param.value`、`Design.save_design()` 和有界
schematic reader；不使用 raw AEL、CDF experimental path 或 private authoring API。默认 update 阶段执行 setter 后精确
回读，服务端可固定注入 typed callback，但请求不能选择 callback。四字段 handler 只接受 `constraint_name`、`proposed`、
`expected_current_fingerprint` 和 `expected_preview_fingerprint`，request ID 来自协议 envelope；它目前刻意不在正式 registry。
M4-07 仍需在 disposable workspace 验证真实 V_DC/Vdc setter、rollback、commit/save、独立回读及 ADS restart 持久性，
所以正式 manual registry 继续只有五个只读 operation。

## M5 headless foundation（尚未形成仿真闭环）

M5-01 只读解析显式 ADS 2025 install root，并验证固定 `hpeesofsim`、bundled Python、`ds_export`/`dsdump`、boot script
与版本证据。M5-02 的环境提取器固定使用 `/usr/bin/env -i` 和无 profile 的 `/bin/bash`，在调用方验证的空 0700
HOME/cwd 中加载摘要、owner、mode 已锁定的 vendor script；拒绝 user/cwd custom config、shell functions、`BASH_ENV`、
`ENV`、`PYTHON*` 和 `ADS_BRIDGE_*`。可选 `ADS_LICENSE_FILE` 值只经有界 stdin 传入，不进入命令、公开结果、摘要或异常。
该阶段只提取 allowlisted environment，不运行 `hpeesofsim`、不检查或占用 license。

M5-06 目前只读取 absolute/canonical/non-link 的 recorded/owned JSON dataset fixture，保留 axis、unit、shape、复数实虚部，
提供 DataFrame-like frame 与基于完整源数据的 summary；行截断是显式的，源文件/数据量/单元格都有硬上限。
正式 `keysight.ads.dataset` backend、pandas 转换、`ds_export`/`dsdump` fallback 和 design→simulation provenance 尚未实现。

## M3 session snapshot 模型

M3-01 提供纯标准库、transport-neutral 的 `SessionSnapshot`、`WorkspaceSnapshot` 和 `WindowSnapshot`。
`SessionSnapshot.to_dict()` 使用固定 `ads-bridge-session-snapshot/1` schema，只包含 `is_pde_app`、active
workspace 和 current window；没有采集时间或对象地址，因此相同 ADS 状态可直接比较。workspace path 必须是
canonical non-root absolute POSIX path；WindowType 使用固定枚举名，未知整数稳定编码为 `UNKNOWN_<code>`；
LCV identity 只允许出现在 schematic/layout/symbol window。

```python
from ads_bridge import SessionSnapshot

snapshot = SessionSnapshot.from_dict(response_data)
assert snapshot.to_dict()["schema"] == "ads-bridge-session-snapshot/1"
```

模型严格拒绝未知/缺失字段、非精确 primitive、控制字符、过长文本、WindowType 不匹配和跨对象矛盾。
M3-01 只冻结结果 schema，尚未安装新的 ADS API handler；实际 session adapter 和 target resolution 由后续
M3 任务按顺序实现。

## M3 library/cell/view catalog

M3-02 的 `CatalogReference` 用 canonical workspace path 与大小写敏感的 library/cell/view 分量表达精确目标；
不接受层级缺口、冒号、控制字符或过长名称。view 引用可稳定生成 ADS `library:cell:view` 字符串，但解析和查找
始终使用独立分量，不做大小写折叠或模糊匹配。

`AdsCatalogReader` 只读取 ADS 2025 文档化的 `Workspace.libraries`、`Library.cells`、`Cell.views` 和
`View.view_type_name`。ADS 模块通过构造参数注入，因此包导入不会启动 ADS、网络或线程。每次读取先验证 active
workspace path 与请求 scope 完全一致，再精确解析父对象；结果按大小写敏感名称排序、拒绝重复，并最多扫描
10,000 项。超过 scan 上限返回 `item_limit_exceeded`，不静默截断；M3-05 再把完整 bounded listing 转换为
最多 500 项、带摘要和游标的 transport page。

```python
from ads_bridge import AdsCatalogReader, CatalogReference

reader = AdsCatalogReader(keysight_ads_de_module)
scope = CatalogReference("/home/userone/Desktop/MyWorkspace_wrk", "MyLibrary_lib", "Top")
views = reader.list_views(scope)
assert views.to_dict()["schema"] == "ads-bridge-catalog-listing/1"
```

`CatalogListing` 固定为 `ads-bridge-catalog-listing/1`，显式携带 workspace、scope、level、count 与可直接复用的
精确 item references。M3-02 不读取 schematic 内容、不猜测 active/focused target，也尚未增加 CLI 命令。

## M3 schematic reader

M3-03 的 `AdsSchematicReader` 接收一个调用方已经解析的 ADS `db_uu.Design` 对象和精确 view-level
`CatalogReference`。reader 先确认 `is_schematic` 以及 library/cell/view 三个分量完全匹配，再只读文档化的
`Design.instances/nets`、`Instance.inst_pins/parameters`、`InstPin` connectivity、master pin terminal identity
与 `ParamBase.name/value`；它不打开、切换、修改、update 或保存 design。

```python
from ads_bridge import AdsSchematicReader, CatalogReference

target = CatalogReference("/home/userone/Desktop/MyWorkspace_wrk", "MyLibrary_lib", "Top", "schematic")
snapshot = AdsSchematicReader().read(target, resolved_design, include_parameter_values=True)
assert snapshot.to_dict()["schema"] == "ads-bridge-schematic-snapshot/1"
```

`SchematicSnapshot` 固定为 `ads-bridge-schematic-snapshot/1`，包含稳定排序的 instances、nets、instance pins 和
instance parameters，并交叉验证 owner/connectivity 与每个 instance/net 的子项计数。instance master 使用精确
LCV reference；pin 只表示公开 `Instance.inst_pins`，不把顶层 term/pin 混成同一概念。参数值只接受 ADS 文档中的
string、list[string] 或 list[list[string]]，列表规范化为紧凑 JSON 字符串，不求值表达式；禁用 parameter values
时 reader 不访问 `.value`。M3-05 将每个 section 的 bounded scan 上限提升为 10,000，并在传输前实施过滤、分页、
摘要与显式 byte-limit 语义。reader 不猜测 active/focused target，也尚未增加 handler 或 CLI。

## M3 schematic target resolution

M3-04 的 `AdsSchematicTargetResolver` 只在已经打开的 schematic windows 中解析目标。显式目标按 canonical
workspace path 和大小写敏感的 library/cell/view 四元组精确匹配；没有显式目标时，优先使用当前 schematic
window。当前窗口不是 schematic 时，只有恰好一个打开的 schematic window 才允许回退。零个、多个、重复窗口、
workspace 改变或无效 ADS identity 都会 fail closed，且不会切换窗口、打开 design、保存或修改设计。

```python
from ads_bridge import AdsSchematicTargetResolver, CatalogReference

resolver = AdsSchematicTargetResolver(
    keysight_ads_de_module,
    keysight_ads_de_module.app,
    design_from_window=side_effect_free_design_adapter,
)
target = CatalogReference("/home/userone/Desktop/MyWorkspace_wrk", "MyLibrary_lib", "Top", "schematic")
resolved = resolver.resolve(target)
```

ADS 2025 文档明确提供 `app.current_window()`、`app.find_windows_by_type(1)` 和
`WindowType.SCHEMATIC_WINDOW=1`，但没有记录稳定的 `Window`→`db_uu.Design` 公共转换，因此 resolver 要求调用方
注入只读 `design_from_window` adapter。歧义错误使用 `ads-bridge-target-candidates/1` 返回按精确 reference 排序、
按同一 target 分组的 bounded candidates 和 `window_count`；成功结果的 transport-safe 部分使用
`ads-bridge-target-resolution/1`，不会序列化进程内 design 对象。M3-04 尚未增加 handler 或 CLI。

## M3 bounded filtering and pagination

M3-05 的 `paginate_catalog()` 与 `paginate_schematic()` 只处理已经严格验证并稳定排序的完整模型，不访问 ADS。
catalog 支持末级名称的大小写敏感 prefix 和精确 view type；schematic 支持 instance、net、pin ID 与 parameter name
的独立大小写敏感 prefix。instance prefix 同时约束其 pins/parameters，net prefix 同时约束 pin connectivity；
没有正则、大小写折叠或隐式 fuzzy matching。

```python
from ads_bridge import SchematicFilter, SchematicPageRequest, paginate_schematic

request = SchematicPageRequest(
    filter=SchematicFilter(instance_prefix="RF_", parameter_name_prefix="R"),
    max_items_per_section=100,
)
page = paginate_schematic(snapshot, request)
next_request = SchematicPageRequest(request.filter, request.max_items_per_section, page.next_cursor)
```

每个 catalog/schematic 原始 section 最多扫描 10,000 项，每个传输页最多返回 500 项/section。分页 JSON 固定不超过
256 KiB，为 512 KiB response envelope 保留余量；若 byte limit 先命中，`byte_limit_reached=true` 且返回
`next_cursor`，不会假装读取完整。每节 summary 明确区分 `total_count`、`matched_count`、当前 `offset`、
`returned_count` 和 `remaining_count`。opaque cursor 绑定完整源 snapshot 的 SHA-256、filter 和 page size；源状态或
查询改变时分别返回稳定 `cursor_source_changed`/`cursor_query_changed`，防止跨状态拼接结果。

## M3 read facade 与稳定 JSON CLI

M3-06 的 `AdsReadFacade` 将 M3-01..M3-05 组合为四个不可变、只读 handler：`session.inspect`、
`catalog.list`、兼容入口 `schematic.inspect_active` 和完整分页入口 `schematic.inspect`。构造 facade 只保存注入的
ADS DE/app 模块和只读 `design_from_window` adapter；不导入 Qt、不启动 endpoint、不打开或切换窗口，也不修改、
update 或保存 design。handler 的 nested payload schema 精确且无扩展字段；catalog、target、schematic 和 cursor
领域错误映射为固定 `BridgeError` code，歧义结果在 `error.details.resolution` 中保留分组候选。

```python
from ads_bridge import AdsReadFacade, start_addon

facade = AdsReadFacade(
    keysight_ads_de_module,
    keysight_ads_de_module.app,
    design_from_window=side_effect_free_design_adapter,
)
handlers = {**existing_health_handlers, **facade.handlers}
start_addon("/absolute/private/runtime/socket/endpoint.sock", handlers)
```

公开文档仍没有稳定的 `Window` → `db_uu.Design` 转换；M3-06 因此不反射猜测属性，M3-07 再以真实 ADS 2025
安装锁定并验证下节所述的精确 adapter。`AdsReadClient` 包装任意正式 `AdsClient`/`ForwardedAdsClient` caller，在成功时
把 `data` 严格解析成 `SessionSnapshot`、`CatalogPage` 或 `SchematicPage`；失败时保留原始 `ExecutionResult`，
成功响应若违反固定模型则 fail closed 为 `ReadResponseError`。

```python
from ads_bridge import AdsClient, AdsReadClient, CatalogPageRequest, CatalogReference

client = AdsReadClient(AdsClient.local("/absolute/private/runtime/socket/endpoint.sock"))
page = client.list_catalog(
    CatalogReference("/home/userone/Desktop/MyWorkspace_wrk", "MyLibrary_lib"),
    CatalogPageRequest(max_items=100),
)
if page.value is not None:
    print(page.value.summary.to_dict())
```

三个 M3 local 命令都必须显式提供同机 Unix socket；它们不猜 profile、不建立 SSH、不部署、不启动或停止 Addon，
且无论成功失败都只向 stdout 输出一个 canonical `ads-bridge/1` result JSON 对象：

```bash
PYTHONPATH=src python -m ads_bridge.cli local session \
  --socket /absolute/private/runtime/socket/endpoint.sock

PYTHONPATH=src python -m ads_bridge.cli local catalog \
  --socket /absolute/private/runtime/socket/endpoint.sock \
  --workspace-path /home/userone/Desktop/MyWorkspace_wrk \
  --library MyLibrary_lib --name-prefix Top --max-items 100

PYTHONPATH=src python -m ads_bridge.cli local schematic \
  --socket /absolute/private/runtime/socket/endpoint.sock \
  --workspace-path /home/userone/Desktop/MyWorkspace_wrk \
  --library MyLibrary_lib --cell Top --view schematic \
  --instance-prefix RF_ --max-items-per-section 100
```

`local schematic` 不提供四项显式 target 参数时使用保守的 current/唯一打开 schematic 解析；只提供部分 target 会以
退出码 2 和 identity-safe `INVALID_REQUEST` 拒绝。退出码 0 表示操作成功，1 表示正式 operation failure、endpoint
不可达或响应非法，2 表示本地 CLI 配置错误。`--request-id` 只接受 canonical lowercase UUID，可用于调用方主动执行
完全相同请求的安全重放；CLI 不会自动重试。

## M3 ADS 2025 adapter 与真实 fixture

M3-07 的版本锁定 adapter 只在显式 factory 调用时惰性导入 ADS 模块，并使用真实安装验证过的固定路径：
`Window._impl` → `_pde_app.get_design_from_window()` → `db_uu.Design._from_impl()`。design identity 使用
`Design.lib_name/cell_name/view_name`；instance master identity 仍使用
`Instance.library_name/cell_name/view_name`。目标枚举传入 `app.WindowType.SCHEMATIC_WINDOW`，同时核对其固定协议
code；这是因为 ADS 生成文档把参数显示为 `int`，但 ADS 2025 安装源码实际读取枚举对象的 `.value`。任何边界缺失、
类型不符或 identity 不一致都会 fail closed，adapter 不打开、切换、修改、update 或保存设计。

真实 fixture 位于
[`tests/fixtures/ads2025/m3_07_live_fixture.json`](tests/fixtures/ads2025/m3_07_live_fixture.json)，是 canonical
`ads-bridge-m3-07-live-fixture/1` JSON，SHA-256 为
`3680da881ce169add8b3743c5815abd2920fda65239182469b75fe6ac3184941`。它记录 session、三层 catalog、完整
schematic page、明确缺失目标错误与 live 前后七个 workspace 关键文件摘要；parser 回归见
[`tests/unit/test_ads2025_fixture.py`](tests/unit/test_ads2025_fixture.py)。真实 schematic 包含 14 instances、5 nets、
14 instance pins 和 322 parameters，并覆盖合法空字符串及嵌套参数值。

同一 ADS 会话中，session、catalog、schematic 正式 CLI 均独立重复两次且各自 `data` 完全一致；对应 canonical
data SHA-256 分别为 `989809e1321d429920a1d21f6a8ac0622a331f9dcb3976ae279764cc9ce039ee`、
`c53cecf5285b7189395e5542fbb5d74c249a481c97b9ed83629e7317eb643247` 和
`96513cdfd01f42318020a413270123d4c7ff5e84262c5821fd5f7f86a1dc8324`。不存在的显式 target 被拒绝并返回
bounded candidate；全部结果来自结构化 ADS 对象而非截图，因此不依赖主题、缩放或窗口遮挡。读取前后七文件摘要
逐项一致。

## 安全边界

- ADS-local Qt endpoint 只能使用 owner-only Unix socket：父目录 0700、socket 0600；远程访问策略属于 M2。
- M0 TCP listener 仍只允许绑定 `127.0.0.1`，且每个实例使用新生成的高强度 bearer token；token 不得
  进入 Git、命令行参数、状态输出或日志。当前 M1 Unix socket 依赖 OS 权限和同 UID peer 校验。
- 不提供远程任意 Python/AEL 执行；用户每个 ADS 进程一次的固定 manual bootstrap 不是远程执行通道。
- Agent 不控制 ADS Console，不猜测 active design，不在用户设计上做破坏性测试。
- GUI/DE 调用必须串行进入真实 ADS GUI thread；dispatcher 不可用时 fail closed。
- client timeout 不等于 ADS 中的任务已经取消，不能自动重试可能产生副作用的请求。
- ADS 和许可证必须通过组织批准及厂商授权的安装、许可方式提供。

## 机器相关配置

当前仓库中的 `.codex/config.toml` 记录了 M0 开发电脑的 Help MCP 绝对路径，新电脑必须重新
配置。可从 [.codex/config.example.toml](.codex/config.example.toml) 开始，并参考
[迁移变量示例](config/migration-values.example.env)。M2-01 已正式解析 bridge/profile 字段；Help MCP
仓库路径仍只用于盘点和 `.codex/config.toml` 的人工配置。

任何本地配置、token、私钥、许可证文件和 `.env` 都不得提交。迁移前还应冻结并推送一个明确的
M0 Git 提交或标签，具体步骤见迁移手册。
