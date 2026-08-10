# Virtuoso 与 ADS Bridge 自启动机制对比

本文记录 `virtuoso-bridge-lite` 的自启动实现，并总结其中对
`ads-bridge-lite` 有价值的设计模式。本文是架构参考，不是任务状态源；任务状态仍以
仓库根目录的 `PLAN.md` 为准。

参考项目位置：

```text
D:\Users\Administrator\Documents\GitHub\virtuoso-bridge-lite
```

## 1. 结论

`virtuoso-bridge-lite` 并不是调用 Cadence 提供的某个完整“Bridge 自启动函数”。
它使用 Virtuoso 官方提供的启动入口和 SKILL 进程管理 API，并自行实现 Bridge、
启动函数、传输协议和状态管理。

其组合方式是：

- Virtuoso 官方提供：`.cdsinit`、SKILL `load()`、`ipcBeginProcess()` 及 IPC 回调。
- 参考项目自行实现：`virtuoso_setup.il`、`ramic_bridge.il`、`RBStart()`、Python
  daemon、客户端协议和 SSH tunnel 管理。

Virtuoso 的自启动基础设施比 ADS 当前已验证的 Python Addon 启动链更直接，
因此 Bridge 的进程内自动挂接相对容易；但参考项目的设计模式仍然很值得 ADS
借鉴。

## 2. Virtuoso 的完整自启动链

参考项目把本地客户端准备和 Virtuoso 进程内启动分成两部分：

```text
Windows 用户登录
  -> virtuoso-bridge start
  -> 部署 Python daemon 和 SKILL 文件
  -> 建立 SSH local-port forward

Virtuoso 启动
  -> 自动执行远端用户的 ~/.cdsinit
  -> load(".../virtuoso_setup.il")
  -> 设置 daemon 路径、Python 路径和端口
  -> load("ramic_bridge.il")
  -> ramic_bridge.il 文件末尾调用 RBStart()
  -> RBStart() 调用官方 SKILL ipcBeginProcess()
  -> Python daemon 作为 Virtuoso 子进程启动
```

对应代码和文档位置如下：

- `docs/autostart.md`：要求把生成的 `load(...)` 加入远端用户的 `~/.cdsinit`。
- `src/virtuoso_bridge/transport/tunnel.py`：生成 `virtuoso_setup.il`，设置
  `RB_DAEMON_PATH`、`RB_PYTHON_PATH`、`RB_PORT` 并加载 `ramic_bridge.il`。
- `src/virtuoso_bridge/virtuoso/basic/resources/ramic_bridge.il`：定义项目自己的
  `RBStart()`，用 `ipcBeginProcess()` 启动 daemon，并在文件末尾自动调用
  `RBStart()`。

因此，`.cdsinit` 和 `ipcBeginProcess()` 是 Virtuoso 官方能力，`RBStart()` 及其
内部逻辑则是参考项目自行实现的。

## 3. 为什么 Virtuoso 的实现相对容易

Virtuoso 原生提供了一条成熟且可观察的启动链：

```text
.cdsinit -> SKILL load() -> ipcBeginProcess()
         -> stdout/stderr/exit callbacks
```

这条链具有以下优势：

1. `.cdsinit` 是稳定、明确的应用启动入口。
2. 启动脚本直接使用 Virtuoso 原生的 SKILL 语言。
3. `ipcBeginProcess()` 专门用于启动和管理子进程。
4. CIW 可以直接显示 `printf()` 输出和 SKILL 错误。
5. daemon 的 stderr、退出状态和 ready banner 都能通过 IPC 回调处理。

参考项目的 `RBIpcErrHandler()` 会缓存最多约 8 KiB 的 daemon stderr；
`RBIpcFinishHandler()` 在 daemon 非零退出时把错误输出到 CIW。daemon 的启动
banner 还被当作权威 ready 信号。这些机制避免了仅凭“已经调用启动函数”推断
Bridge 已经可用。

## 4. 与 ADS Python Addon 的差异

ADS 当前采用的进程内自动加载链更长：

```text
ADS Addon 发现
  -> 导入 Python 模块
  -> 调用项目实现的 setup_addon()
  -> loader/config 自校验
  -> activation 与 release 校验
  -> 导入已激活 release
  -> 排队 GUI callback
  -> 创建 QLocalServer endpoint
```

其中任何阶段都可能在 endpoint 建立前失败。ADS 启动弹窗通常只展示最外层
异常，而 loader 的 fail-closed 包装还可能隐藏内部异常链，所以当前诊断体验
明显弱于 Virtuoso 的 CIW、stderr 和退出回调组合。

此外，`ads-bridge-lite` 还要求：

- release 摘要、权限和激活状态必须通过验证；
- 支持原子升级和失败恢复；
- 生产接口只开放 allowlisted operations；
- 永久禁止远程任意 Python、AEL 或 shell 执行。

这些安全和升级要求也使 ADS loader 比参考项目的启动脚本复杂。

## 5. 值得借鉴的设计模式

以下模式可以迁移到 ADS：

### 5.1 稳定且极薄的持久入口

Virtuoso 使用固定 `.cdsinit` 加载路径。ADS 应继续采用固定、最小化的 Addon
loader，把可升级的实现放在独立 release 中。

### 5.2 部署与进程内挂接分离

外部 CLI/SSH 负责部署、校验和版本切换；ADS Addon 只负责在当前 GUI 进程中
验证并加载已经激活的 release。

### 5.3 幂等启动

Virtuoso 的 `RBStart()` 会识别已经运行的 daemon。ADS 的 `setup_addon()` 和
runtime 启动同样必须支持重复调用，不应创建重复 endpoint 或破坏现有实例。

### 5.4 权威 ready 信号

“进入 setup”或“开始启动”不等于 Bridge 可用。ADS 应在 GUI dispatcher、
QLocalServer 和 endpoint 均准备完成后，才记录 ready 状态。

### 5.5 启动诊断通道

借鉴 stderr 缓存和退出回调，ADS loader 应在重新抛出稳定错误码之前，将启动
阶段和异常写入本地诊断记录。建议满足以下约束：

- 使用固定 fallback 路径，即使配置读取失败也能记录；
- 文件权限为 owner-only（Linux `0600`）；
- 原子写入并限制文件大小、数量或只保留最近记录；
- 记录 loader 摘要、启动阶段、异常类型和 traceback；
- 正式远程 API 仍只返回稳定错误码，不暴露原始 traceback；
- 允许通过 SSH 在 ADS 启动失败后读取诊断记录，无需反复进入 Python Console。

## 6. 不应照搬的部分

Virtuoso 参考项目的正常请求路径最终会通过 `evalstring(...)` 执行客户端提交的
SKILL。该安全边界与 `ads-bridge-lite` 不同。

ADS 不应为了简化启动而增加任意 Python/AEL 执行能力，也不应把
`.cdsinit`、SKILL `load()` 或 `ipcBeginProcess()` 当作可以直接移植的 ADS
机制。ADS 应继续使用官方 Python Addon 生命周期，并只借鉴稳定入口、幂等性、
ready 信号和可观察性等架构模式。

## 7. 对当前 M4 启动问题的直接启示

在继续进行 ADS fresh-start 测试前，应先补齐 loader 的进程内启动诊断：

1. 将 `VERIFY_LOADER` 等大阶段细分为稳定的子阶段代码。
2. 在 `setup_addon()` 最早可执行的位置初始化 fallback 诊断文件。
3. 在 fail-closed 外层异常被抛出前保存详细 traceback。
4. 通过 SSH 验证诊断文件可读、权限正确且内容有界。
5. 当前 ADS 会话内的精确 verifier preflight 通过后，再进行下一次 fresh start。

这样可以把目前的“弹窗只有外层错误码”变成可远程诊断的确定性启动流程，同时
不放松生产 Bridge 的 allowlist 和禁止任意代码执行原则。
