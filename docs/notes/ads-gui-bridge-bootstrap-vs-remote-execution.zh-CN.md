# ADS GUI Bridge 的自举与远程脚本执行边界

> 日期：2026-08-15  
> 结论：远程脚本执行解决的是 Bridge 启动后的调用问题，不能反过来启动尚未加载的 Bridge。

## 问题

如果能够实现以下能力：

> 本地 Python 通过 SSH，远程调用 ADS GUI 进程内嵌的 Python 运行环境，在 GUI 主线程执行代码，并把结构化结果或错误返回本地。

为什么每次启动 ADS 后，仍需要用户在 ADS Interactive Python Console 中手工执行一次 Bridge bootstrap？

## 核心原因：这是两个不同层次的问题

整个链路分为两层：

```text
第一层：把 Bridge 加载到当前 ADS GUI 进程中（bootstrap / attach）
        ↓
第二层：通过已经运行的 Bridge 远程执行 ADS Python（script.execute）
```

`script.execute` 属于第二层。它依赖 Bridge endpoint、协议处理器和 GUI-thread dispatcher 已经存在，因此不能用
它来启动自身。试图“通过 `script.execute` 执行 Bridge bootstrap”会形成循环依赖：

```text
调用 script.execute
  → 需要 Bridge endpoint 已运行
  → 启动 Bridge endpoint 又想依赖 script.execute
```

## 为什么 SSH 本身不能完成 attach

ADS 刚启动、Bridge 尚未加载时，SSH 只能进入远端操作系统，不能直接进入一个已经运行的 ADS GUI 进程的内嵌
Python 环境。

通过 SSH 启动的普通 Python 进程与 ADS GUI 是两个独立进程。普通 Python 进程不能自然获得：

- 当前 ADS GUI 进程内的 session、workspace、window 和 design 对象；
- ADS GUI 主线程及其 Qt event loop；
- 只存在于当前 ADS 进程内存中的 Python/Qt 状态；
- 将代码安全调度到该 GUI 主线程的现成入口。

因此，必须先使用 ADS 自身提供的进程内入口，把 Bridge bootstrap 加载到当前 ADS 进程。

## 当前手工 attach 实际做了什么

当前可靠流程是：

```text
用户启动 ADS
  → ADS GUI 和 Qt event loop 完成启动
  → 用户在 Interactive Python Console 执行一次固定 bootstrap
  → Bridge 在 ADS 进程内创建 owner-only local socket endpoint
  → 本地客户端建立 SSH loopback tunnel
  → 后续脚本经 Bridge 串行调度到 ADS GUI 主线程执行
  → ADS 退出后，进程内 Bridge 和 endpoint 一同消失
```

手工命令只负责为本次 ADS 进程“打开远程入口”。attach 成功以后，本次 ADS 会话中的后续 Python 脚本都可以
从本地提交，不需要继续手工粘贴到 Console。

远程提交的 source 也不会显示或粘贴到 Interactive Python Console。Console 只是当前经过验证的 bootstrap
入口；真正的远程脚本由 Bridge handler 在 ADS 进程内接收，并经 Qt dispatcher 在 GUI 主线程执行。

## 之前自启动为什么困难

ADS Addon 自启动发生在 ADS 的启动生命周期中，而“Addon setup 已被调用”不等于“GUI 和 Qt event loop 已经处于
可安全创建 Bridge endpoint 的状态”。已知约束包括：

- Addon setup/shutdown 阶段不适合直接执行 UI 操作；
- Bridge 的 Qt endpoint 和 dispatcher 必须属于正确的 ADS GUI 线程；
- 启动过早时，GUI event loop 可能尚未 ready；
- queued 调度还需要证明事件最终一定执行，并且启动失败可以从进程外可靠观察和恢复；
- fresh start、正常退出、再次启动和异常残留都必须有一致行为。

手工 Console attach 避开了这段不确定时序：用户执行 bootstrap 时，ADS GUI 已经启动完成，Qt event loop 正在
运行，当前 ADS/Python 上下文也可以立即验证。因此它目前是最小且已经证明可靠的自举方式。

## Raw Script Bridge 能解决和不能解决的事情

能够解决：

- attach 后从本地经 SSH 提交 Python source；
- 在现有 ADS GUI 进程及 GUI 主线程中运行代码；
- 读取当前 ADS/session/workspace/design 上下文；
- 把 JSON-compatible 结果或结构化异常返回本地；
- 在一次 ADS 会话中避免重复操作 Interactive Python Console。

不能解决：

- 在 endpoint 尚不存在时进入 ADS 进程；
- 自动找到可靠的 ADS GUI-ready 时机；
- 让外部普通 Python 进程自动拥有 ADS GUI 的进程内上下文；
- 在 ADS 重启后自动恢复进程内 Bridge；
- 替代 Addon autostart、官方 attach API 或用户手工 bootstrap。

## 当前决策

现阶段将两项能力解耦：

1. 以手工 Console bootstrap 作为正式、明确、每个 ADS 进程一次的 attach 边界。
2. 先完成 attach 后的 Python raw execution 闭环，不让 Addon 自启动继续阻塞核心功能验证。
3. 不通过模拟键鼠或自动粘贴 Console 命令绕过 bootstrap。
4. ADS 退出或重启后，由用户再次执行固定 bootstrap。

这不是认为自启动无法实现，而是把它识别为独立的生命周期问题，而不是 raw execution 的组成部分。

## 未来重新评估自启动的条件

只有在手工 attach 和远程执行已经稳定、且确有无人值守需求时，再单独重新评估 Addon autostart。至少需要证明：

- ADS 官方支持或可重复验证的 GUI-ready 回调/延迟调度机制；
- loader 在 setup 阶段只做最小工作，不提前访问 UI；
- endpoint 始终在正确的 GUI thread 创建；
- fresh start、stop、restart 和失败恢复可以重复通过；
- 外部能够区分 `starting`、`ready` 和 `failed`，不会把启动未知误报为成功；
- 自动启动失败不会修改设计、阻塞 ADS 或破坏手工 attach 的恢复路径。

在这些条件满足前，手工 bootstrap 是有意保留的显式信任与生命周期边界。

## 一句话总结

> SSH 提供到远端主机的通道，Bridge 提供到 ADS GUI 进程内部的通道；在 Bridge 被加载之前，SSH 并不能直接进入
> ADS 的内嵌 Python。手工 bootstrap 的作用，就是建立这条最初并不存在的进程内通道。

## 相关资料

- [手工 Console attach 作为正式启动基线](../manual-console-attach-decision.zh-CN.md)
- [当前任务计划](../../PLAN.md)
- [M4-00 Addon loader 调查](../m4-00-addon-loader-investigation.zh-CN.md)
