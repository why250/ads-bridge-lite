# M4-00 第三次 fresh-start 失败复盘

> 2026-08-10 状态说明：本文保留自动 Addon 调查证据，但该路径已移至 M8-15 可选增强；当前正式基线改为
> 每个新 ADS 进程由用户执行一次固定 manual bootstrap。本文中的“无需 Console”验收不再是当前 M4 gate。

> 日期：2026-08-09；诊断方案更新：2026-08-10  
> 范围：M4-00D 的第三次真实 ADS fresh-start 失败。本文是故障证据与方案讨论稿，不维护任务 checkbox；任务状态只看根目录 [`PLAN.md`](../PLAN.md)。  
> 当前处置：v2 已精确复现根因：fixed loader 升级后持久 activation 仍选择缺少 `queue_gui_callback` 的旧 release。当前保持 ADS 会话不变，先修复并验证 stopped-ADS 的原子兼容迁移。

## 结论摘要

这次失败不是因为 ADS User Addons 只支持 AEL。ADS 2025 官方 Help 明确说明 Python Addon 与 AEL Addon 都受支持；Python package 的
`__init__.py` 可以定义 `setup_addon(addon)`、`shutdown_addon(addon)` 和 `generate_menu(addon, win_def)`。官方同时要求
`setup_addon`/`shutdown_addon` 不直接调用 UI。

现场也已经给出更直接的反证：ADS 成功导入了本工具的 `ads_bridge_loader/__init__.py`，并进入
`setup_addon()`；弹窗栈最终落在该函数的统一 `INTERNAL_ERROR` 包装处。如果 Python Addon 类型或 startup file 不受支持，执行不会到达这里。

当前真正卡点是启动早期的**不可观察性**：第三次启动在 `startup.json=starting` 写出前抛出了一个未分类普通异常，而固定 loader
把所有这类异常压缩成同一个 `INTERNAL_ERROR`。因此当前证据只能把失败收敛到一小段同步代码，不能区分具体 stage；继续原样重启不会产生新信息。

## 三次失败时间线

| 次数 | 现场表现 | 已确认根因或结论 | 已采取修正 | 仍未覆盖的缺口 |
| --- | --- | --- | --- | --- |
| 1 | ADS 在 import 前提示仅支持 AEL/Python Addon | 注册 XML 的 `FilePath` 错指向 package 目录；ADS 要求 startup file | 改为明确的 `ads_bridge_loader/__init__.py`，并安全迁移 ADS 写回的精确 disabled 注册 | 尚未进入 Python loader 生命周期 |
| 2 | loader 已导入，`setup_addon()` 报 `INTERNAL_ERROR`，无 endpoint | 同步在 lifecycle callback 内创建 Qt endpoint 是已确认的设计缺陷，但不能再视为已证明的唯一根因 | setup 只同步验证，再用 queued GUI callback 创建 endpoint；新增 `starting/ready/failed` 状态 | 离线 probe 使用合成 callback/runtime，没有覆盖真实 ADS smart-package 启动时序 |
| 3 | 升级后的固定 loader 仍在 `setup_addon()` 报 `INTERNAL_ERROR`；无 endpoint、无 `startup.json` | 失败发生在写出 `starting` 之前，queued callback 尚未运行；宽泛异常包装丢失了 stage | 方案 A 的固定 stage code 已在本地实现并通过离线验证，但未部署 | 先用当前会话的一次性 trace probe 取得异常链；不能再用同一 binary 重启碰运气 |

## 第三次失败的现场证据

ADS 弹窗报告：

```text
Warning: Failed to load the ADS Addon:
"ADSBridgeLiteLoader".

RuntimeError: ADS Bridge loader failed closed:
INTERNAL_ERROR.

At:
.../ads_bridge_loader/__init__.py(1131): setup_addon
.../_addon_support.py(85): load_addon
```

2026-08-09 22:21 +08:00 的 SSH 只读复核结果：

- ADS PDE PID 为 `69886`，Data Display PID 为 `70335`；未读取进程启动参数；
- `~/hpeesof/config/eesof_addons.xml` 仍为 `Enabled="1"`，且 `FilePath` 明确指向 Python
  `ads_bridge_loader/__init__.py`；
- 现场 loader SHA-256 为
  `7f079f03aaa9c0ee3538947a861c2eda99da2c11881cf9ff1ff3e6ef44e16bca`，与本地正式 `loader_template.py` 完全一致；
- activation 仍为 generation 1，active release 为
  `f6ea421e6024fce183569daaaa37990eb459df2dd54caa959955b0b6975ce2b6`，previous 为 `null`；
- `runtime/startup.json` 不存在，派生 endpoint 不存在；
- 之前的正式 `runtime check` 能完整验证 loader、activation 和 release，报告 `startup_phase=null`、`state=checked`。

这些证据证明 Addon 注册、Python startup-file 类型、固定 loader 文件版本和持久 activation identity 都不是“尚未部署”的状态；失败来自
ADS 进程内真实调用 `setup_addon()` 时的同步启动路径。

## 当前代码能证明什么

[`loader_template.py`](../src/ads_bridge/loader_template.py) 的同步路径依次执行：

```text
VERIFY_LOADER
  -> READ_ACTIVATION
  -> READ_PREVIOUS_STARTUP
  -> LOAD_RELEASE
  -> CREATE_RUNTIME
  -> BUILD_STARTING_STATE
  -> WRITE_STARTING_STATE
  -> QUEUE_GUI_START
```

只有 `WRITE_STARTING_STATE` 成功后，`runtime/startup.json` 才会存在。当前文件缺失，因此第三次失败位于该提交之前或提交过程中；
`QUEUE_GUI_START` 之后的 Qt receiver、endpoint bind 和 GUI-thread handler 尚不能作为这次失败的直接根因。

第三次失败时已安装 loader 的外层异常处理为：

```python
except _LoaderError as error:
    raise RuntimeError(f"ADS Bridge loader failed closed: {error.code}.") from None
except BaseException:
    raise RuntimeError("ADS Bridge loader failed closed: INTERNAL_ERROR.") from None
```

已知安全错误会保留固定 code；只有没有被 `_LoaderError` 归类的普通异常才会落入第二个分支。它没有记录 stage、异常类型或 traceback，
所以无法从现有弹窗继续缩小到具体语句。该 loader 使用 `raise ... from None` 隐藏显示链，但 Python 异常对象的
`__context__` 仍可由进程内受控诊断显式遍历；这为不再重启 ADS 的一次性 trace probe 提供了入口。

本地候选 loader 现已实现八个固定 stage 的 `INTERNAL_ERROR_<STAGE>`，并在 loader/config/activation 已验证时尽力写入
owner-only `failed` startup state。它不会记录异常文本、参数、traceback、源码、环境值或任意路径。该候选已通过 ADS bundled
Python 3.12 的 loader/installer 33/33、activation/recovery 17/17，以及双 Python unit 各 222/222；但它尚未安装到真实 ADS，
因此不能用这些离线结果替代当前失败的根因证据。

## 离线 probe 覆盖与真实 ADS 缺口

现有证据仍然有效，但不能替代这次 live 失败：

- ADS bundled Python 3.12 loader/installer probe：31/31；
- activation/recovery probe：16/16；
- 本地 unit：219/219；M0：46/46；M1-00：12/12；Ruff 与 strict mypy 通过；
- fixed loader 的旧 `.pyc` 精确迁移、权限、manifest、摘要和正式 `runtime check` 已通过。

关键覆盖缺口是 [`offline_activation_probe.py`](../spikes/m4_00/offline_activation_probe.py) 使用合成 release：它用普通 Python
对象模拟 `queue_gui_callback()`、endpoint 和 ADS handlers，并手工调用 queued handle 的 `deliver()`。它没有加载正式 active release 的
`create_ads2025_runtime()`，也没有运行 ADS App Manager / smart-package 的真实启动阶段、真实 PySide2 application/thread 状态或 ADS 模块初始化顺序。

因此“31/31、16/16”证明文件系统状态机和合成 activation 行为正确，不证明真实 ADS startup lifecycle 已兼容。

## 候选根因矩阵

| 候选 | 当前可能性 | 支持证据 | 反证或限制 | 如何区分 |
| --- | --- | --- | --- | --- |
| 同步 loader/activation/release 校验在 ADS 进程内触发未包装异常 | 中 | 失败在 `starting` 前；外部 `runtime check` 与 ADS 进程内环境不同 | 大部分预期失败已转换为 `_LoaderError` | 报告 `VERIFY_LOADER` / `READ_ACTIVATION` / `LOAD_RELEASE` stage |
| 正式 release runtime 构造与 ADS startup 初始化顺序不兼容 | 中 | 离线 probe 未加载正式 `create_ads2025_runtime()`；它会构造 ADS read facade 并导入 ADS 模块 | `_load_release()` 设计上应把普通异常转换为 `RELEASE_INCOMPATIBLE`，与现有 `INTERNAL_ERROR` 不完全吻合 | 报告 `LOAD_RELEASE` stage，并增加真实模块可用性的 allowlisted 子码 |
| `_LoaderRuntime` 构造或正式 package entry-point 绑定抛出普通异常 | 中 | 位于 `starting` 写入前；此构造不在合成 probe 与真实 package 组合中充分覆盖 | 多数缺失 entry point 会成为 `RELEASE_INCOMPATIBLE` | 报告 `CREATE_RUNTIME` stage |
| startup state 构造/原子保存出现未包装边界 | 低到中 | 当前没有 `startup.json`，且写入前后是分界点 | 常见文件系统错误已映射为 `INVALID_STATE`；正式 check 验证 runtime 目录安全 | 报告 `BUILD_STARTING_STATE` / `WRITE_STARTING_STATE` stage；检查是否留有本次私有临时文件 |
| queued Qt callback 或 endpoint 创建失败 | 当前第三次失败低 | 第二次确实暴露过 lifecycle/Qt 时序问题 | 第三次没有 `starting` 状态，说明尚未到 queue；即使 callback 后失败也应写 `failed` | 只有 stage 到达 `QUEUE_GUI_START` 后才重新评估 |
| ADS 不支持 Python User Addon | 已排除 | 官方 Help 明确支持；现场已执行 Python `setup_addon()` | 无 | 无需继续验证 |

矩阵中的概率是当前证据优先级，不是最终根因结论。在拿到 stage 前，不应把某一个候选宣称为已证实。

## 可讨论的诊断方案

### 方案 A：有界、allowlisted stage code（推荐）

在 fixed loader 内维护一个局部 stage，只允许以下冻结值：

```text
VERIFY_LOADER
READ_ACTIVATION
READ_PREVIOUS_STARTUP
LOAD_RELEASE
CREATE_RUNTIME
BUILD_STARTING_STATE
WRITE_STARTING_STATE
QUEUE_GUI_START
```

外层捕获普通异常时只报告 `INTERNAL_ERROR@<STAGE>`；在 loader/config 已验证且可以安全写状态后，可把同一个 stage 作为
allowlisted `startup.json` 诊断字段或固定 error code 保存。禁止记录异常文本、异常参数、traceback、源码、环境值和调用方路径。

优点：一次 fresh start 就能把根因收敛到一个阶段；信息量足够，泄露面很小；不需要 Console。  
代价：需要在 ADS 停止后升级一次 fixed loader，再由用户正常启动一次 ADS。

### 方案 B：owner-only raw traceback 文件

把完整 traceback 写入 0600 文件。定位速度最高，但可能包含 ADS 内部路径、模块名、环境值或对象文本，扩大生产 loader 的诊断与
泄露面，也会让后续清理和 schema 变复杂。

结论：不推荐作为第一步；只有方案 A 仍不能定位，且重新做数据最小化评审后才考虑。

### 方案 C：多轮删减/二分 loader

通过逐步绕过 release/runtime/startup 子步骤来观察哪一版能启动。它会需要多次 ADS 退出/启动，而且每版行为不同，容易把时序问题误判为
功能问题。

结论：不推荐；不应继续消耗用户的手工重启次数。

### 方案 D：一次性、受控 Interactive Python Console trace probe（已批准）

直接再次调用现有 `setup_addon()` 并无价值：它仍会把异常显示为 `INTERNAL_ERROR`，并可能真正排队 endpoint。批准的 probe
必须由用户手工执行一条固定 `exec(...)` 命令，并满足以下边界：

- 只接受现场已冻结 SHA-256 的 `ads_bridge_loader/__init__.py`；路径形态、owner、mode、link 或摘要不一致立即拒绝；
- 开始前要求 `_RUNTIME`、`_PENDING_RUNTIME`、`_PENDING_HANDLE` 均为空，否则不调用 setup；
- 只在当前模块对象内临时替换 `_LoaderRuntime.queue_gui()`，使其在 endpoint callback 真正排队前抛出唯一 probe sentinel；
- 调用真实 installed loader 的 `setup_addon(None)`，因此完整覆盖 loader/config、activation、release import/runtime construction、
  startup-state 构造和 canonical `startup.json` 原子写入；
- loader 到达 queue stage 时只会把 startup state 收敛为 `failed/GUI_DISPATCH_UNAVAILABLE`，不会创建 listener 或 endpoint；
- `finally` 无条件恢复原方法，并复核 runtime/pending globals 仍为空；任何不满足立即报告 probe failure，不做补救性启动；
- 显式遍历捕获异常及全部 suppressed `__context__`，在 Console 显示 traceback。raw traceback 可能包含本机 ADS/loader 路径，
  不写入生产状态、Git 或自动日志；是否复制给协作者由用户决定；
- probe 不修改 activation、Addon XML、release、设计、workspace 或仿真数据，不开放远程 raw Python/AEL，也不成为生产能力。

结果有两种明确解释：如果原始失败在 Console 中复现，异常链直接给出具体语句；如果唯一底层异常是 probe sentinel，说明整个
同步 pre-queue 路径在当前 GUI 会话已经成功，根因进一步收敛为 App Manager fresh-start 初始化时序差异。后一结论仍不能代替
最终 fresh-start 验收，但可以避免第四次无信息重启。

这是用户手工触发的临时诊断，不是 agent 控制 Console，也不改变 M4-00/G4-00“正式启动、升级、rollback、恢复无需 Console”
的验收条件。probe 在版本化 `spikes/` 目录上传，上传后回读 owner、mode、size 和 SHA-256；使用一次后不注册为 Addon、不进入
release、不由生产 loader 调用。

#### v1 安全拒绝证据

首版 probe 已上传至：

```text
/home/userone/.local/share/ads-bridge/spikes/m4-00-console-trace-20260810-000926/
```

目录为 owner `userone`、0700、link count 2；精确 entry set 和回读证据为：

| 文件 | mode/link/size | SHA-256 |
| --- | --- | --- |
| `console_startup_trace_probe.py` | 0600 / 1 / 8783 bytes | `6671716499f8a290198b1b59ef6a7f9b6ef99d33151840e657d848223d87d118` |
| `offline_console_trace_probe.py` | 0600 / 1 / 3741 bytes | `c83ccf327ad203e6192e72a9db7230c9cc4cfb037932f3e2734663c824f0474e` |

本地 Python 3.12、Python 3.14 和 ADS bundled Python 3.12 均通过同一 3/3 合成回归；ADS Python 执行后目录仍只有
上述两文件，无 `__pycache__`，SHA-256 未变化。现场真实 loader 也已重新回读为预期
`7f079f03aaa9c0ee3538947a861c2eda99da2c11881cf9ff1ff3e6ef44e16bca`、owner 0600、单链接。

用户执行首版后得到：

```text
status=probe_refused_or_failed
ModuleNotFoundError: No module named 'ads_bridge_loader'
```

该结果发生在 `_load_exact_failed_loader()` 的 import 阶段，尚未调用 `setup_addon()`；因此没有写 startup state、没有 queue endpoint、
没有修改任何正式状态。它证明 ADS 在 Addon load failure 后会从 `sys.modules` 和导入路径清除失败模块。首版不得重试；此前“模块仍可
直接 import”的假设已撤销。

#### v2 冻结路径隔离加载与唯一命令

v2 不依赖 `sys.path` 或原模块残留。它先从 canonical trust-root 绝对路径读取 loader，复验 owner/mode/link/SHA-256，再用唯一
probe-only module name 和 no-bytecode 隔离加载；`finally` 只清除该精确 module object。v2 已上传至：

```text
/home/userone/.local/share/ads-bridge/spikes/m4-00-console-trace-v2-20260810-002328/
```

精确 entry set 与回读证据为：

| 文件 | mode/link/size | SHA-256 |
| --- | --- | --- |
| `console_startup_trace_probe.py` | 0600 / 1 / 10461 bytes | `35ac987b174641f55bebd6615e4538b36e0e74246d48f539ce4aa1d604d4adfb` |
| `offline_console_trace_probe.py` | 0600 / 1 / 4405 bytes | `ffbc698d46ee2f0f2c69194e3e5a06edfc37e1d8dab44b8f503bc018b226dd45` |
| `offline_exact_loader_preflight.py` | 0600 / 1 / 1944 bytes | `fb539a99d03d0c9db1b8323c96f863c18917c67e96cddbd7f0e0eea312f15e64` |

本地 Python 3.12/3.14 和 ADS bundled Python 3.12 合成回归均为 5/5。真实路径 preflight 也为 5/5：冻结摘要匹配、
probe-only 模块成功加载、原 `ads_bridge_loader` absent、runtime globals 全空、probe-only 模块成功清理；该 preflight 未调用 setup。

用户只在当前 ADS Interactive Python Console 执行以下 v2 一行，不要另外调用 `setup_addon()`、`stop_addon()` 或操作 App Manager：

```python
from pathlib import Path; _p=Path("/home/userone/.local/share/ads-bridge/spikes/m4-00-console-trace-v2-20260810-002328/console_startup_trace_probe.py"); exec(compile(_p.read_bytes(), str(_p), "exec"), globals())
```

执行后复制完整的 `ADS_BRIDGE_M4_00_CONSOLE_TRACE_RESULT=...` 单行结果。`status=startup_failure_reproduced` 表示原始异常已复现，
应检查 `exception_chain` 最深的非 probe 异常；`status=prequeue_path_succeeded` 表示同步路径在当前会话全部成功，且 endpoint 仍未 queue，
根因收敛为 fresh-start 初始化时序；`status=probe_refused_or_failed` 表示安全前置不满足，不得手工绕过或重试。

#### v2 结果与已确认根因

v2 实际返回：

```text
status=startup_failure_reproduced
endpoint_queued=false
queue_boundary_reached=false
runtime_clear_after=true
RuntimeError: ADS Bridge loader failed closed: RELEASE_INCOMPATIBLE.
_LoaderError: A required release entry point is unavailable.
```

最深 traceback 精确落在 `_LoaderRuntime.__init__`：

```python
self._queue_gui = _callable_attribute(package, "queue_gui_callback")
```

因此根因已经确认，不再是候选矩阵：现场 fixed loader `7f079f03…` 属于 queued GUI startup 版本，但持久 activation 仍为
generation 1 / active `f6ea421e…`；该旧 release 创建于 `queue_gui_callback` 进入 release API 之前。此前 loader upgrade 只原子替换
loader package 与 manifest，外部 `_verify_release()` 只验证文件/manifest/摘要，未把 active release 同步迁移到与新 loader 兼容的
新部署。loader 正确 fail closed，未 queue endpoint，但安装状态机缺少跨 loader/release API 版本的原子迁移。

修复不得通过 Console 手工改 activation，也不得放宽 loader entry point。正式修复限定为：ADS/Data Display 已停止；旧 loader source
命中冻结 allowlist；旧 loader/activation/release/XML 与新目标 release 全量复验；调用方提供与旧 active 完全一致的
`expected_current_release`；loader package、manifest 与 activation 在同一恢复流程中提交。activation 精确 bytes CAS、generation 加一、
`last_request_id` 清空；旧 release 已与新 loader 不兼容，因此不写为可 rollback 的 `previous_release_sha256`。

上述修复现已实现并通过隔离门：Python 3.14 unit 224/224、M0 46/46、M1-00 12/12、strict mypy 60 files；ADS bundled
Python 3.12 的 loader/installer/corruption/migration probe 38/38，activation/rollback/recovery probe 17/17。正式兼容 release
`c7d2321608e17b1878ba4e6f206b4111a9db5cd086a3c1a8146d48f38712c550` 已由 `DeploymentManager` 发布；现场 activation 仍保持
generation 1 / active `f6ea421e…`，尚未在 ADS 运行时修改。下一步只在 ADS/Data Display 正常退出后执行带
`expected_current_release=f6ea421e…` 的正式安装迁移。

用户正常退出 ADS/Data Display 后，正式 install 已返回 `upgraded`：generation 2、active `c7d23216…`、previous null；
随后独立 `runtime check` 返回 `checked`。现场 loader SHA-256 为 `162ce60a…`，与本地最终 source 一致；package 0500、
固定文件 0600/link=1，且没有 replacement/backup/tmp。下一检查点是用户正常启动 ADS，不执行 Console bootstrap。

## 建议决策与后续顺序

当前顺序已调整为先利用仍在运行的 ADS 会话，避免第四次无信息重启：

1. 方案 A 的 stage 映射和离线回归已完成，但先不部署；
2. 实现并离线验证上述一次性 Console probe，上传后回读完整性；
3. 用户只执行一条固定命令并返回完整 probe 输出；不直接调用 `setup_addon()`，不操作 Addon Manager；
4. 根据异常链修复根因；若结果仅为 sentinel，则以 fresh-start lifecycle 时序为唯一剩余方向；
5. 只有修复和离线门再次通过后，才安排 ADS 正常退出、升级 loader 和一次有信息的 fresh-start 验收；
6. 在根因确认前不开始 M4-01，不执行任何设计写操作。
