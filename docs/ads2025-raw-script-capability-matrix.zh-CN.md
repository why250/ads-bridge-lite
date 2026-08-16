# ADS 2025 原生脚本执行能力矩阵（R0-01）

> 状态：ADS 2025 Help RAG、安装源码与只读 live probe 已完成。本文只记录 R0 raw script bridge 所需的事实；
> 完整脱敏输出见 [R0-01 live evidence](r0-01-live-capability-evidence-2026-08-15.json)。

## 结论摘要

- **Python**：已证明 ADS 2025 能加载并运行 Python Addon，现有 bridge 已证明 handler 能由 Qt queued
  dispatch 在 ADS GUI thread 执行。因此 `compile`/`exec` 作为 Python 语言机制可用于 R0 Python adapter，
  live 已证明它在当前 ADS GUI/session 上下文中可执行，并可捕获 Python stdout/stderr 与异常。
- **AEL**：ADS 2025 Help 明确记录公开 AEL `execute(string, [context], [local scope])` 可解释 AEL program，
  `evaluate(string, ...)` 可计算表达式并返回结果；Python 文档又明确 `ael.call` 可调用任意已加载 AEL 函数。
  因此官方入口是 `ael.call.execute/evaluate`，不是私有 `_ael.eval`。无设计写入 live probe 已通过，R0 可以
  支持 `language="ael"`。
- **线程**：现有 `MainThreadDispatcher` 已确保 installed handler 在捕获的 ADS GUI thread 串行运行；
  R0 不应另建执行线程。若 Python/AEL 在该线程中跨 deadline 执行，调用端只能得到 completion-unknown，
  不能声称已取消宿主脚本。

## 证据与状态

| 能力 | 当前依据 | R0 状态 | live 验收所需 |
| --- | --- | --- | --- |
| ADS 内嵌 Python / Python Addon | ADS 2025 Addon 机制与 R0-01 live probe | 已验证 | `exec`、PDE、workspace、Python 3.12.2 均成功 |
| GUI thread dispatch | 官方 `execute_in_main_thread()` 证据、M1/D0 live 与 R0-01 thread ID | 已验证 | R0-01 thread `140200546966976` 与 D0 GUI thread 相同 |
| Python stdout/stderr/异常 | R0-01 在内嵌 Python 使用 bounded-target 等价的 `redirect_stdout/redirect_stderr` | 已验证 | stdout、stderr marker 和 `RuntimeError` 均可回收 |
| Python current design context | D0/R0-01 raw source 读取当前 PDE/workspace | 已验证 | 当前 workspace `/home/userone/Desktop/MyWorkspace_wrk`，未修改或保存 |
| AEL named-function bridge | `ael.call.strcat()` live | 已验证 | 返回 `r0-ael-named-call` |
| 任意 AEL program source | `ael.call.execute(source, "CmdOp")` live | 已验证 | 无写入 program 完成且返回 `None` |
| AEL expression result | `ael.call.evaluate("3 * 8", "CmdOp")` live | 已验证 | 返回 `24` |
| AEL stdout/stderr/异常 | AEL device marker 未进入 Python redirect；`check_syntax()` 正反例 live 通过；Help 记录 `on_error()`/`geterror()` | 明确受限 | R0 不宣称捕获 AEL stdout/stderr；先以 `check_syntax()` 拒绝语法错误，runtime error 只返回 Python bridge 可得信息 |

## 已核实的仓库事实

- [manual_attach.py](../src/ads_bridge/manual_attach.py) 从 ADS Interactive Python Console 建立 endpoint，并加载
  `keysight.ads.de` 与 M3 read facade。
- [dispatcher.py](../src/ads_bridge/dispatcher.py) 对 handler 串行计数，要求回调运行于捕获的 GUI thread，且
  deadline 跨越执行时返回 `completion_unknown`。
- [ads2025-remote-control-feasibility](ads2025-remote-control-feasibility.zh-CN.md) 记录了 ADS 安装 XML-RPC
  示例、Python Addon、AEL Process API 的适用边界和候选 AEL 模块。
- `IC_Server:/opt/eda/agilent/ADS2025/tools/python/packages/keysight/ads/ael/__init__.py` 公开构造
  `call`/`decl`；同目录 `_ael/__init__.pyi` 声明私有 `eval(s)`。官方
  `ael/python/examples/ex_calling_ael_and_python.py` 只示范加载 AEL 文件和调用具名函数。
- `mcp_servers.ads2025-help` 的 AEL Help `execute()`、`evaluate()`、`check_syntax()`、`on_error()` 和
  `geterror()` 是当前 source/error 语义的主证据；安装文件只作为版本一致性交叉核验。

## R0 API 影响

R0-02 可以先实现 `script.execute` 的通用 envelope，但 adapter 必须按 language 独立声明能力：

- `language="python"` 只在 live Python context/输出/异常 probe 通过后注册。
- `language="ael"` 以 `ael.call.execute(source, "CmdOp")` 为 program 入口；只有 live probe 通过后注册。
- AEL program 本身返回 `None`；若调用方需要值，应约定表达式模式或结果约定，并以
  `ael.call.evaluate(...)` 取得可转换结果，不能伪造 Python `bridge_result` 语义。
- AEL `stdout`/`stderr` 是 AEL device，不预设能被 Python `redirect_stdout/redirect_stderr` 捕获；live 结果决定
  R0 是否返回捕获内容或明确的 unavailable 状态。

这避免了为统一 API 而虚构 ADS 语义。

## 无写入 live probe 结果

[R0-01 probe](../spikes/r0_01/live_raw_script_capability_probe.py) 已由用户在 ADS 2025 Interactive Python Console
显式运行。Python 与 AEL source 路径全部通过，且没有打开、切换、修改或保存设计。AEL `fputs(stdout/stderr)`
未进入 Python redirect，因此 R0 固定将 AEL stream capture 标记 unavailable；私有 `_ael.eval` 不进入 contract。
