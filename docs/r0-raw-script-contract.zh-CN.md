# R0 raw script 执行契约

> `R0 raw` 是历史名称。本文记录的 Python `script.execute` 语义现在是 core execution contract；
> AEL 仍是兼容 adapter，不是产品扩展方向。

该能力可在 ADS GUI 进程中执行调用方提供的 Python 或 AEL，**不是安全沙箱**，也不是默认只读 endpoint 的一部分。

## 请求

- operation 固定为 `script.execute`，risk 固定为 `run`；
- payload 只允许 `language` 和 `source`，不接受额外字段；
- `language` 只允许 `python` 或 `ael`；
- `source` 最多 16,384 个 Unicode code point，并继续受 65,536-byte request frame 上限约束；
- deadline 使用现有协议的 100..30,000 ms 规则。客户端超时只表示 completion unknown，不代表 ADS 已取消代码；
- R0 不提供 context selector。Python 使用当前 ADS GUI/设计上下文；AEL 固定使用公开 `CmdOp` context。

## Python

每次请求都创建独立 namespace，以 `compile(..., "exec")` 和 `exec` 在现有 Qt queued GUI dispatcher 中执行。
脚本必须为 `bridge_result` 赋一个符合 Bridge 有界 JSON 数据模型的值。stdout/stderr 通过 Python redirect 分别
保留前 16,384 个 code point，并以 truncation 标志说明是否截断。

## AEL

AEL adapter 只调用 `keysight.ads.ael.call` 暴露的公开 AEL function：先执行 `check_syntax(source)`，成功后执行
`execute(source, "CmdOp")`。程序执行成功值固定为 JSON `null`；若调用抛出异常，在可用时附带有界
`geterror()` 文本。ADS AEL device 输出不会进入 Python 的 stdout/stderr redirect，因此 response 明确标记
`python_redirect_only_ael_devices_unavailable`，不伪造空输出已被完整捕获。

公开入口与真实 ADS 2025 probe 见
[capability matrix](ads2025-raw-script-capability-matrix.zh-CN.md) 和
[live evidence](r0-01-live-capability-evidence-2026-08-15.json)。

## 响应与错误

外层继续使用正式 `ExecutionResult`，保留 request identity、operation、status、execution state、data/error 和
dispatcher thread metadata。成功 data schema 为 `ads-bridge-script-execution/2`，包含 language、固定/空 context、
source SHA-256、开始/结束时间、stdout/stderr、截断标志、capture 状态和 result。

语法错误与运行异常分别返回 `SCRIPT_SYNTAX_ERROR`、`SCRIPT_RUNTIME_ERROR`，并在 error details 中包含有界的 phase、
exception type/message/traceback 和同一组执行诊断字段。未设置 `bridge_result` 返回 `SCRIPT_RESULT_MISSING`；返回值
不符合 JSON 数据模型则返回 `SCRIPT_RESULT_INVALID`。完整 response 仍受 524,288-byte 上限约束。

AEL 成功固定返回 `result=null`；语法拒绝与运行异常分别映射为 `SCRIPT_SYNTAX_ERROR` 和
`SCRIPT_RUNTIME_ERROR`。deadline 在 handler 开始前耗尽时返回 `not_started`，在代码已经开始后越界则返回
`completion_unknown`，两者都使用 `DEADLINE_EXCEEDED`。ADS 2025 已验证公开 AEL 入口，因此 R0 不启用入口缺失的
`unsupported` 替代路径；未验证 ADS 版本缺少该入口时会结构化失败，不会模拟 Console。完整矩阵与恢复步骤见
[live smoke 操作手册](r0-live-smoke-runbook.zh-CN.md)。

## Python facade 与 CLI

已有 SSH forwarding 上可直接使用：

```python
from ads_bridge import ForwardedAdsClient

client = ForwardedAdsClient(48766)
python_result = client.execute_python("bridge_result = 6 * 7")
ael_result = client.execute_ael('decl message = strcat("r0-", "ael");')
```

CLI 从显式 UTF-8 文件或 stdin 读取 source，并始终输出一行稳定 JSON：

```powershell
python -m ads_bridge.cli script execute --profile IC_Server --language python --file .\smoke.py
Get-Content -Raw .\smoke.ael | python -m ads_bridge.cli script execute --profile IC_Server --language ael --stdin
```

CLI 复用 profile 中已建立的 loopback SSH forwarding，不启动第二种传输协议，也不会自动重试 raw request。退出码
0 表示脚本成功，1 表示 endpoint/脚本/响应运行失败，2 表示 CLI、profile 或 source 输入无效。
