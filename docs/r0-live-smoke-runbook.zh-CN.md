# R0 raw script live smoke 操作手册

> `R0 raw` 是历史名称。本文的 recorded bootstrap 仍用于复现 `script.execute`；当前 Python SDK 入口是
> `AdsSdk.execute_python()`。

本文给维护者一条最短、可重复的 ADS 2025 live 验证路径。`script.execute` 能在 ADS GUI 进程中执行调用方
Python/AEL，**不是安全沙箱**；只应在单用户、受控环境中显式启用。

## 已验证基线

- ADS：`ADS2025`，内嵌 Python `3.12.2`；
- 固化 bundle SHA-256：`e390dc33ad7d39375b7d47b8aa7c52b5dc9f8138f15fc4ae6286a91ba43f4de5`；
- 固化 bootstrap SHA-256：`1da40bc1df434b44121fee25923c848d6cc350ae619689520d53035a3a7d8d6e`；
- endpoint：`/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock`；
- Windows 本地端口：`127.0.0.1:48766`；
- 已验证 SSH 客户端：Git for Windows OpenSSH。Windows 自带 OpenSSH 的 ControlMaster 不满足当前编排脚本。

## 每个 ADS 进程只做一次的 attach

1. 启动 ADS，打开目标 workspace；若要调用 `schematic.inspect_active`，还要打开一个 schematic 窗口。
2. 打开 ADS 的 **Tools > Python Console**。
3. 执行固定 bootstrap：

```python
exec(open("/home/userone/.local/share/ads-bridge/spikes/r0-03-1da40bc1df43/manual_attach_raw_script.py", encoding="utf-8").read())
```

输出必须包含 `running=true`、`qt_thread_matches=true`，且 `bundle_sha256` 必须与上面的固化值完全一致。
ADS 退出后 endpoint 随进程消失；新的 ADS 进程必须重新执行一次 bootstrap。这一步只是把 bridge 装入现有 GUI
进程，SSH 不能在尚无 ADS 内执行入口时替代它。

## 一条命令完成只读 live smoke

仓库根目录执行：

```powershell
& .\.venv-tools\Scripts\python.exe .\spikes\r0_03\run_live_smoke.py
```

脚本会建立临时 SSH loopback forwarding，依次验证 Python facade、CLI、AEL、`health`、`session.inspect`、
`catalog.list`、`schematic.inspect_active` 和 `schematic.inspect`，最后撤销 forwarding 和 ControlMaster。成功时退出码为
0，输出中的所有 `checks` 都应为 `true`。

## profile、SSH 与自定义调用

等价 profile 至少包含：

```dotenv
ADS_BRIDGE_SSH_TARGET_IC_Server=IC_Server
ADS_BRIDGE_REMOTE_USER_IC_Server=userone
ADS_BRIDGE_REMOTE_ROOT_IC_Server=/home/userone/.local/share/ads-bridge
ADS_BRIDGE_REMOTE_SOCKET_IC_Server=/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock
ADS_BRIDGE_LOCAL_PORT_IC_Server=48766
```

如需手工保持 tunnel，可在一个单独 PowerShell 窗口运行以下前台命令，并在结束后按 Ctrl-C：

```powershell
& "C:\Program Files\Git\usr\bin\ssh.exe" -N -T `
  -o ExitOnForwardFailure=yes `
  -L "127.0.0.1:48766:/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock" `
  IC_Server
```

在 tunnel 存续期间，Python facade 可直接调用：

```python
from ads_bridge import ForwardedAdsClient

client = ForwardedAdsClient(48766, timeout_seconds=30.0)
python_result = client.execute_python("bridge_result = {'answer': 6 * 7}", deadline_ms=10_000)
ael_result = client.execute_ael('strcat("r0-ael-", "smoke");', deadline_ms=10_000)
```

CLI 从显式 UTF-8 文件或 stdin 读取 source：

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path
& .\.venv-tools\Scripts\python.exe -m ads_bridge.cli script execute `
  --profile IC_Server --config .\spikes\r0_03\live-profile.env `
  --language python --file .\spikes\r0_03\cli_readonly_smoke.py
Get-Content -Raw .\smoke.ael | & .\.venv-tools\Scripts\python.exe -m ads_bridge.cli script execute `
  --profile IC_Server --config .\spikes\r0_03\live-profile.env --language ael --stdin
Remove-Item Env:PYTHONPATH
```

CLI 不建立 tunnel，也不自动重试。退出码 0 表示脚本成功，1 表示 endpoint/脚本/response 失败，2 表示本地输入或
profile 无效。

## AEL response 映射

| 情形 | 稳定结果 |
| --- | --- |
| ADS 2025 AEL 成功 | `status=succeeded`、`data.result=null`、context 为 `CmdOp` |
| AEL device 输出 | 不声称已捕获；`output_capture=python_redirect_only_ael_devices_unavailable` |
| `check_syntax` 拒绝 | `SCRIPT_SYNTAX_ERROR`，phase 为 `compile` |
| AEL bridge/运行异常 | `SCRIPT_RUNTIME_ERROR`，phase 为 `compile` 或 `execute`，可用时附有有界 `geterror()` |
| deadline 在开始前耗尽 | `DEADLINE_EXCEEDED`、`execution_state=not_started` |
| 已开始后越过 deadline | `DEADLINE_EXCEEDED`、`execution_state=completion_unknown`；不能据此声称 ADS 已取消 |
| 非 `python`/`ael` language | protocol `INVALID_REQUEST`，不会进入 GUI handler |

ADS 2025 已证明存在公开 AEL source 入口，所以 R0 没有启用“入口不存在”的替代分支。其他 ADS 版本不在已验证兼容
范围；若缺少 `keysight.ads.ael.call`，当前版本会在 preflight 返回结构化 `SCRIPT_RUNTIME_ERROR`，而不会猜测或模拟
Console 操作。

## 停止与恢复

不再使用 raw endpoint 时，在同一 ADS Python Console 执行：

```python
import json, ads_bridge
print("ADS_BRIDGE_R0_STOP_RESULT=" + json.dumps(ads_bridge.stop_addon(), separators=(",", ":"), sort_keys=True))
```

- transport timeout 或 `completion_unknown` 后不要换 request ID 自动重试；保存原 request ID 和完全相同的 payload，先查询
  replay，或人工核对 ADS 状态。
- ADS/endpoint 无响应时，先结束本地 tunnel；确认 ADS 是否仍可交互。需要重启 ADS 时，重新打开 workspace/design，再执行
  固定 bootstrap。
- 若 ADS 报 “The specified window does not contain a design”，说明当前活动窗口不是 schematic/symbol/layout。打开目标设计
  窗口后再运行依赖 active design 的只读 operation；这不表示 `script.execute` 的保存结果必然失败。
- 长脚本在 GUI 主线程串行运行，R0 没有 host-side cancellation。不要提交无限循环或无法接受阻塞 GUI 的工作负载。

协议细节见 [R0 raw script 执行契约](r0-raw-script-contract.zh-CN.md)，真实证据见
[首次 live smoke](r0-03-live-smoke-evidence-2026-08-15.json)、
[disposable mutation/restart evidence](r0-04-live-mutation-evidence-2026-08-15.json) 与
[recorded response fixture](../tests/fixtures/ads2025/r0_script_execute_live_response.json)。
