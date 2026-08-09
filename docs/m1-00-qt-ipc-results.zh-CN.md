# M1-00 Qt event-loop IPC 验收结果

> 验收日期：2026-08-08
>
> 环境：新本地 Windows 电脑 + `IC_Server`（RHEL 9.7、ADS 2025/PDE 610、Python 3.12.2、
> PySide2/Qt 5.15.10）

## 1. 结论

M1-00 通过。ADS GUI thread 中的 `PySide2.QLocalServer` 可以作为薄 GUI adapter 的 IPC
入口；外部 Python 进程通过同主机 Unix-domain socket 发出有界请求，请求再经显式
`Qt.QueuedConnection` 进入固定 GUI slot。整个 live 验收不依赖
`_pde_app.ui.execute_in_main_thread()`，也没有 raw Python/AEL fallback。

该方向解决了 M0 将 HTTP listener 和后台 Python 调度长期放在 ADS embedded Python 内的问题。
M1 后续可以把 Qt endpoint/dispatcher 生产化，但不能直接把本 spike 当作正式包或服务。

## 2. 验证结构

```text
IC_Server 外部 Python 3.9 进程
        │  user-only Unix socket，JSON line，bounded request/deadline
        ▼
ADS GUI：PySide2 QLocalServer（socket 0600，父目录 0700）
        │  Qt.QueuedConnection
        ▼
固定只读 GUI slot（ADS bundled Python 3.12.2）
```

实现与证据代码：

- `spikes/m1_00/protocol.py`：固定 registry、严格 JSON、大小/deadline/sleep 上限、typed envelope；
- `spikes/m1_00/client.py`：外部 Unix socket client 和 stale/unavailable 分类；
- `spikes/m1_00/capability.py`：PySide2、Qt application、GUI thread fail-closed gate；
- `spikes/m1_00/qt_endpoint.py`：QLocalServer、queued slot、异常/deadline/lifecycle；
- `spikes/m1_00/live_probe.py`：single、suite、stale 三类结构化 live probe；
- `tests/m1_00/`：无需 ADS 的协议、client 和 capability 回归。

远端 disposable runtime：
`/home/userone/ads-bridge-lite-m1-00-20260808-220853`。部署的 10 个源文件/测试文件与本地
SHA-256 逐项一致。

## 3. 验收结果

| 验收项 | 结果 | 证据摘要 |
| --- | --- | --- |
| Console 空闲、main/schematic 切换 | 通过 | 外部 single probe 依次返回 `MAIN_WINDOW`、`SCHEMATIC_WINDOW`，endpoint 连续响应 |
| queued slot thread identity | 通过 | 所有 live 响应的 slot/gui thread ID 均为 `140312527932864`，`qt_thread_matches=true` |
| intentional exception 与恢复 | 通过 | `probe.raise` 返回 typed `HANDLER_ERROR/failed`，下一 `probe` 成功 |
| 四并发串行 | 通过 | 每轮 4/4 caller 成功，`max_active_handlers=1`、`gui_concurrency=1` |
| 100 ms deadline | 通过 | 固定 200 ms handler 返回 `DEADLINE_EXCEEDED/completion_unknown`，未宣称取消 |
| 5 s / 30 s deadline | 通过 | 两者均稳定成功；完整 suite 重复三轮均 10/10 checks 为 true |
| clean stop/restart | 通过 | 首实例 22 个请求后 clean stop，socket 被移除；stale check 通过；重启和重复 start 幂等 |
| ADS 退出 stale session | 通过 | `hpeesofde` 消失，外部 client 返回 `endpoint_unavailable=true`、`fallback_used=false` |
| Qt 失败 fail closed | 通过 | 无 PySide2/Qt application/GUI thread 时 capability unavailable，fallback 恒为 `None` |
| 文件不变性 | 通过 | 7 个关键 OA/design/dataset 文件在 M1-00 前、中、ADS 退出后 SHA-256 逐项一致 |

本地 Python 3.12 与 3.14 各 12/12 单元测试通过；`IC_Server` 系统 Python 3.9 也为 12/12。
源码同时通过 Python 3.9 AST 语法检查和 `git diff --check`。

## 4. 安全与协议边界

- socket 父目录由 `userone` 所有且为 `0700`，socket 类型经 `stat` 确认并强制为 `0600`；
- 已存在或 stale 路径不会被 endpoint 自动覆盖；
- registry 只有 `probe`、`probe.raise`、`probe.sleep`，其中 sleep 固定上限为 250 ms；
- request 64 KiB、response 256 KiB，deadline 100 ms..30 s；严格 UTF-8 JSON，拒绝重复 key；
- fixed probe 只读取 PDE/workspace/current-window identity，不打开、保存或修改设计；
- exception 只输出 bounded 类型/安全消息，不跨 IPC 传 traceback；
- GUI handler 开始后不做强制取消，deadline 后使用 `completion_unknown`；
- Qt capability 失败时不切换到 private dispatcher、raw Python 或 AEL。

## 5. 文件不变性摘要

以下 SHA-256 在前置、live 中间和 ADS 退出后三次一致：

| 相对路径 | SHA-256 |
| --- | --- |
| `BJT_IV_Gm_PowerCalcs.dds` | `598aa390042e9742909560ebb34fc0b50ac0614114b7ab57ae85d32910905028` |
| `MyLibrary_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/itemdef.ael` | `d75b62c3bbf6047b71ca68210e13c54dce4820f0a4448c4107d065317495eaab` |
| `MyLibrary_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/schematic/sch.oa` | `d543919bf6e1d62e4203f4d3d7a0c47b9730a632b5a6959abca6f75fefea9e53` |
| `MyLibrary_lib/cell_1/schematic/sch.oa` | `91dc34555712e4be4a27b8bda02226c6778f7738b84fe5e3de874a566c8cb001` |
| `MyLibrary_lib/tech.db` | `20b511f33225f589f0f73dc0301b932d00ce85324b718da559d9913977cfcd31` |
| `data/BJT_IV_Gm_PowerCalcs.ds` | `30cee0619c84284454f62958d8d97dc68922f3238b8493f52a7e6a8e6321ad7a` |
| `lib.defs` | `dcdd1fc28062468126db6668842c3a4aba3df62ff826738da0d7b123fbbfd559` |

## 6. 已知限制与后续输入

ADS 正常退出后，OS 已关闭 IPC，外部 client 能正确识别 stale session，但本次观察到 filesystem
socket 节点仍然存在。这说明 ADS 退出路径没有可靠触发 Python 侧连接的 `aboutToQuit` 清理；节点
经 owner、mode、file type、ADS PID 和连接失败五项验证后已安全删除。

该现象不影响 M1-00 的 stale-session 验收，但必须进入 M2 lifecycle 设计：外部层应结合 ADS
PID/session identity、socket owner/type/mode 与连接结果识别 stale path，且只清理明确属于当前
profile 的 socket。不得盲目 `unlink` 未知路径，也不得让 ADS endpoint 自动覆盖现存节点。

`probe.sleep` 仅为验证 running deadline 而短时阻塞 GUI；生产 handler 不应保留这种测试操作。
M1-01 可以开始建立正式包结构，M1-04 再将已验证的 Qt 方向生产化。

