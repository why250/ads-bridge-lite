# M4-00 ADS 2025 Addon loader 调查与安全设计

> 2026-08-10 状态说明：本文是自动 Addon 的历史调查证据。当前正式启动方式已改为每个新 ADS 进程一次的
> manual Console attach；自动 Addon、verified activation 和原子升级/rollback 已移至 M8-15 `DEFERRED`。

> 日期：2026-08-09  
> 范围：M4-00A，只读调查与设计冻结；未安装 Addon、未修改 ADS 配置、未变更运行中 ADS 进程。  
> 任务状态只以根目录 [`PLAN.md`](../PLAN.md) 为准。

## 结论

ADS 2025 提供正式的 Python Addon 启动扩展机制，能够在 ADS 启动时自动导入一个 Python package，调用 `setup_addon(addon)`，并在卸载或正常退出时调用 `shutdown_addon(addon)`。因此 M4-00 可以实现为一个固定、极小的 user Addon loader；日常运行不需要 ADS Interactive Python Console，也不需要 Console、键鼠或 raw Python/AEL 自动化。

生产方案采用以下边界：

- 外部 `ads-bridge runtime install/check/uninstall` 管理唯一、固定名称的 user Addon 注册项；
- loader 本身是固定 trust root，只从 profile/client 固定根和完整 SHA-256 推导 release 路径；
- loader 每次 fresh start 和 activation 都重新验证 release manifest、文件集合、UID、mode、文件类型、link 状态和逐文件摘要；
- release 只允许暴露版本化、typed、allowlisted operation registry；raw Python/AEL、任意 import、任意路径和 shell 永久不进入生产接口；
- activation 使用显式 CAS 和原子状态文件，不猜测版本、不静默降级；失败时保留当前 handler、endpoint 和 release identity。

## ADS 2025 证据

### 官方 Help

ADS 2025 Help 的 “Managing ADS Application Features and User Addons” 与 “Managing Data Display Application Features and User Addons” 说明：

- App Manager 可添加 Python Addon package/file，并配置为 startup enabled；
- `add_user_addon()` 将 Addon 添加到 user Addon 列表，并在 enabled 时加载；
- `remove_user_addon()` 从 user Addon 列表移除，并在 enabled 时卸载；
- `enable_addon()` 控制启停和 override；
- Python Addon package 可定义 `setup_addon(addon)`、`shutdown_addon(addon)`、`generate_menu(addon, win_def)`；
- `setup_addon` 和 `shutdown_addon` 不应直接操作 UI。

对应安装文档：

- `/opt/eda/agilent/ADS2025/doc/ads/Content/ads2025/ael/Managing_ADS_Application_Features_and_User_Addons.html`
- `/opt/eda/agilent/ADS2025/doc/ads/Content/ads2025/data/Managing_Data-Display_Application_Features_and_User_Addons.html`

### ADS 安装源码

服务器上的 ADS 2025 Python 源码进一步确认：

- Addon load 注册 smart package、导入 module、调用 `setup_addon`；
- unload 先调用 `shutdown_addon`，再注销 module callbacks、smart package 和 module；
- user、site、install 三层注册文件分别为：
  - `$HOME/hpeesof/config/eesof_addons.xml`
  - `$HPEESOF_DIR/custom/config/eesof_addons.xml`
  - `$HPEESOF_DIR/config/eesof_addons.xml`
- 安装层 XML 给出的 canonical schema 为：

```xml
<?xml version="1.0" ?>
<EESof_Addons>
    <Addon Name="..." FilePath="..." Enabled="0|1" />
</EESof_Addons>
```

`FilePath` 的语义是 Addon **startup file**，不是 package 目录。`Addon.startup_file`/`root_directory`
分别表示启动文件及其父目录；`_addon_support._get_effective_package_name()` 只在 startup file 后缀为 `.py`
时按 Python Addon 处理，并将根目录中的 `__init__.py` 归一为 package module。因此本项目的 canonical
注册必须指向 `ads_bridge_loader/__init__.py`。

对应源码：

- `/opt/eda/agilent/ADS2025/tools/python/packages/keysight/ads/de/app/addon.py`
- `/opt/eda/agilent/ADS2025/tools/python/packages/keysight/ads/de/app/_addon_support.py`
- `/opt/eda/agilent/ADS2025/tools/python/packages/keysight/ads/de/app/__init__.py`
- `/opt/eda/agilent/ADS2025/config/eesof_addons.xml`

### 首次真实 fresh-start 反证与修正

首次 live 安装错误地把 `FilePath` 指向 `ads_bridge_loader` 目录。ADS 2025 在 import 前显示
“Only AEL and Python Addons are supported”，未创建 endpoint；用户选择禁用后，ADS 只把精确注册改为
`Enabled="0"`。该反证确认目录路径不可用，修正后的安装器固定写 `ads_bridge_loader/__init__.py`，并且只允许在
ADS 完全停止时把本工具精确旧目录注册或精确 disabled 注册迁移为新的 enabled 注册；任何其他 XML 差异继续
fail closed。

### 第二次 fresh-start 反证与 queued GUI startup

修正 startup file 后，ADS 已能导入固定 loader，但 `setup_addon()` 同步调用 `start_addon()` 时显示
`ADS Bridge loader failed closed: INTERNAL_ERROR`，没有创建 endpoint。官方 Help 对 `setup_addon` 和
`shutdown_addon` 的签名均明确标注 “Do not invoke UI elements here”；而正式 endpoint 又要求
`QCoreApplication` 的 GUI thread。两条证据共同证明 Addon lifecycle 回调不是直接创建/停止 Qt endpoint 的安全阶段。

修正架构保持 setup 的同步信任链验证，但把 endpoint start/stop 通过固定、可取消的 PySide2 queued signal 排队到
ADS GUI event loop。loader 在排队前写 owner-only `startup.json=starting`；GUI callback 成功创建 endpoint 并复验状态后
写 `ready`，失败则先停止任何部分创建的 endpoint，再写带 allowlisted code 的 `failed`。状态不含 traceback、异常文本、
任意路径或环境值；tampered/unknown 状态拒绝覆盖。shutdown 可取消尚未运行的 callback，或排队精确 stop，不在 lifecycle
回调中直接操作 Qt 对象。

### 当前服务器基线

只读检查确认 `userone` 的 `.config`、`.local/share` 和 `~/hpeesof` 中没有已有 user Addon 注册文件。该结果只描述调查时基线；install/check/uninstall 仍必须在每次执行时重新验证真实文件和目录，不依赖该历史观察。

## App Manager、ADS API 与外部安装器的边界

官方文档建议用户通过 App Manager 管理 user Addon，而不是日常手工编辑 XML。M4-00 不把 XML 作为运行时控制面，也不允许 agent 拼接任意 Addon 条目。受控安装器生成 canonical XML 的理由是：首次安装必须在 ADS 未运行时可重复、可审计地完成，且后续 fresh start 不应要求 Console 或键鼠操作。

因此正式决策是：

- 安装器只管理固定 `Name`、固定 loader `__init__.py` startup file 和 `Enabled=1` 的一个条目；
- 首次安装仅接受“文件不存在”或“文件与 canonical 内容逐字节一致”；唯一迁移例外是本工具精确旧目录路径以及
  ADS 写回的精确 `Enabled=0` 形式，且必须在 ADS 停止时完整复验其他 trust-root 对象后做保留旧文件的原子替换；
  其他 existing-but-different 一律 fail closed；
- 不合并、不重排、不删除未知 Addon 条目；如果用户已有不同 XML，停止并要求通过 App Manager 或未来的安全迁移流程处理；
- `check` 只读且逐项验证；`uninstall` 只删除带有本工具 ownership manifest 且内容完全匹配的对象；
- ADS 运行期间不得安装、卸载或直接修改注册 XML；需要 fresh-start 验收时明确要求用户退出/启动 ADS；
- ADS 内部的 loader 绝不写 user Addon XML。

这既遵守官方“不推荐手工编辑”的意图，也避免把 App Manager GUI/Console 自动化引入生产链路。

## Threat model

### 受保护资产

- ADS 进程、GUI thread 和当前用户设计；
- active/previous release identity 与 handler mapping；
- owner-only IPC endpoint；
- user Addon 注册、loader trust root、release 和 activation state；
- profile/client 隔离，以及请求/响应审计身份。

### 可信根

- 固定、版本化 loader 文件集合和安装 manifest；
- profile/client 固定根；
- canonical 64 字符小写 SHA-256 release identity；
- ADS 进程的实际 UID、PID/start ticks 和 GUI thread identity；
- allowlisted protocol/schema/capability 版本。

环境变量、当前工作目录、`sys.path` 上的同名 package、调用方路径、请求中的路径、未知 XML 条目和已存在但无 ownership 证明的文件都不可信。

### 主要威胁与防护

| 威胁 | 防护与失败语义 |
|---|---|
| release/package/manifest 被替换 | 每次加载逐文件验证 UID、0700/0600、regular type、无 link、entry set 和 SHA-256；任何差异拒绝加载 |
| symlink、hard-link、reparse point 或路径穿越 | 对每一层做 `lstat`/canonical boundary 检查；拒绝 link、非普通文件、越界和根目录目标 |
| 环境变量或 `sys.path` 劫持 | loader 使用固定绝对根和 SHA 推导路径，以隔离 module namespace 加载；不接受 import path |
| stale/并发 agent 覆盖 activation | `expected_current_release` CAS；私有锁和原子 replace；冲突返回稳定 typed failure |
| 新 release import 或 schema 不兼容 | 隔离验证 version/protocol/capability/handler registry；不触及 current mapping |
| handler 尚有 active/pending 请求 | quiesce 有界等待；超时拒绝切换，保持 current endpoint/handler |
| 状态损坏或缺失 | fresh start fail closed，不猜测最新目录、不扫描并执行候选 release |
| 安装器覆盖用户文件 | 只修复精确 legacy/disabled 自有注册；existing-but-different 拒绝，不合并或清理未知对象 |
| fixed loader 升级覆盖未知代码、cache 或不兼容 release | 仅接受代码内冻结的旧 source 及精确 bytecode 名称/SHA-256/metadata；重建旧 manifest 并完整复验新旧 release。active release 改变时强制显式 expected-current CAS；package/manifest/activation 任一步失败均恢复旧三者 |

固定 loader 的父 `loader/` 保持 owner 0700，`ads_bridge_loader/` package 安装后固定为 owner 0500，内部
`__init__.py`/`config.json` 为 0600。0500 仍允许 Python 读取和进入 package，但阻止 CPython 在 source import 时创建
`__pycache__`。一次性旧环境迁移只接受现场冻结的 `__init__.cpython-312.pyc` 及精确摘要、UID、mode、link 和 entry set；
先在 0700 staging package 写入并复验，原子 rename 到 canonical 位置后、替换 manifest 前立即锁为 0500。
| Addon setup 直接触碰 Qt/UI | setup 只验证并写 `starting`，endpoint 创建经 queued signal 进入 GUI event loop；异步结果由 canonical startup state 观测 |
| uninstall 误删 | 只删除 canonical 目标，且 ownership manifest、内容和 metadata 全匹配；首次不匹配立即停止 |
| raw execution 借 loader 绕过 | control plane 只含 `runtime.activate/status/rollback`；不转发源码、AEL、Python、shell 或任意参数 |
| 审计泄露路径/环境秘密 | 只记录 allowlisted release/request/result、ADS identity、loader/handler identity；不记录源码、任意路径或环境值 |

## 生命周期与状态机

### 安装状态

```text
ABSENT --install(valid, ADS stopped)--> INSTALLED_DISABLED/INSTALLED_ENABLED
INSTALLED_ENABLED --ADS fresh start--> LOADER_STARTING
INSTALLED_* --check mismatch----------> CORRUPT (fail closed)
INSTALLED_* --uninstall(exact proof)--> ABSENT
```

当前最小版本安装 `Enabled=1`，但模型保留 disabled 状态用于精确报告 ADS/App Manager 造成的变化。install 是幂等的：完全一致返回 already-installed；任何部分一致或额外对象都不是成功。

### loader/activation 状态

```text
LOADER_STARTING
  -> validate loader + activation state
  -> validate selected release in isolated namespace
  -> atomically publish startup=starting
  -> queue callback to ADS GUI event loop
  -> publish fixed handler mapping + owner-only endpoint + startup=ready
  -> ACTIVE(release=A)

ACTIVE(A) --activate(B, expected=A)--> QUIESCING(A)
QUIESCING(A) --pending drains-------> VALIDATING(B)
VALIDATING(B) --all checks pass----> SWAPPING(A->B) -> ACTIVE(B, previous=A)
QUIESCING/VALIDATING/SWAPPING --failure--> ACTIVE(A)

ACTIVE(B) --rollback(A, expected=B)--> 与 activate 相同的验证、quiesce、CAS 和 swap
```

- 没有有效 activation state：loader 保持 `FAILED_CLOSED`，不创建可误认为 ready 的 endpoint；
- 重复相同 request ID 和完全相同请求：返回缓存的同一正式结果；同 ID 不同 payload：conflict；
- 重复 activate 当前 release：验证后返回幂等 success，不改 previous；
- exception：被转换为稳定、无 traceback/秘密的 typed failure；current mapping 不变；
- 正常退出：`shutdown_addon` 停止接收连接，完成有界 drain，关闭 endpoint，清除进程内对象；持久 activation state 保留；
- crash：不在退出路径猜测性写状态；owner-only socket 残留只可在下次启动核验 ownership/type 后清除；
- restart：只按持久 state 中的完整 SHA 重新验证和加载；损坏时 fail closed。

## Activation state

持久状态是 user-only canonical JSON，至少含：

- schema/version；
- profile scope、client ID；
- `generation`；
- active release 完整 SHA-256；
- previous release 完整 SHA-256或 `null`；
- 最后成功 request ID 和有限 audit identity；
- loader/protocol/schema compatibility identity。

文件及父目录分别为 0600/0700，拒绝 symlink/reparse point 和非当前 UID。写入使用同目录新文件、`fsync`、原子 replace 和目录 `fsync`；更新必须比较 generation 和 expected current release。state 不保存 release 的调用方路径。

## Startup state

`runtime/startup.json` 是与 activation 分离的 owner-only canonical JSON，只允许：

- `starting`：setup 已完成同步验证并准备排队，GUI thread/error 均为空；
- `ready`：GUI callback 已创建 endpoint，记录真实 GUI thread ID；
- `failed`：未留下可服务 endpoint，只记录 `GUI_DISPATCH_UNAVAILABLE`、`GUI_CAPABILITY_UNAVAILABLE`、
  `STARTUP_CANCELLED`、`STARTUP_FAILED`、`INTERNAL_ERROR`，或八个固定
  `INTERNAL_ERROR_<VERIFY_LOADER|READ_ACTIVATION|READ_PREVIOUS_STARTUP|LOAD_RELEASE|CREATE_RUNTIME|BUILD_STARTING_STATE|WRITE_STARTING_STATE|QUEUE_GUI_START>`
  之一。stage code 不携带异常文本、参数、traceback、源码、环境值或路径。

状态同时绑定 loader/profile/client、startup release/generation 和进程 PID。旧进程退出后它可保留作为证据；下次 setup 只在旧状态
schema、identity、metadata 和 canonical bytes 全部有效时以 CAS 替换为新的 `starting`。installer/check 支持首次启动前 absent，
但存在时必须完整复验；不扫描日志或 traceback 猜测启动结果。

## Live 验收方案

1. ADS 已退出时运行 `runtime install`，随后 `runtime check`；记录 loader 和注册文件摘要及 metadata。
2. 用户启动 ADS，不执行 Console 代码；等待 owner-only endpoint，调用 health 并核对 loader/release、ADS PID/UID/start ticks、GUI thread。
3. 在同一会话发布 A/B 两个合法 release，执行 A→B activation；切换前后运行 session/catalog/schematic smoke，并核对 response release identity。
4. 重复 request、同 ID conflict、stale CAS、pending/active request、incompatible schema/import 和 manifest/file/mode/link 篡改测试必须保持原 handler。
5. 显式 B→A rollback，再做 smoke。
6. 用户正常退出并重新启动 ADS；不得执行 Console；验证自动恢复 A。
7. 在 ADS 已退出且 ownership 证明完整时运行 uninstall；未知或被篡改对象必须拒绝删除。
8. live mutation 不属于 M4-00，G4-00 通过前禁止执行。

## M4-00A 判定

Addon autoload 入口、生命周期、注册格式、可信边界、失败语义、状态机和 live 验收路径均已锁定，可以进入 M4-00B。尚未由实现和 live 证据证明的行为不得标为 G4-00 通过。
