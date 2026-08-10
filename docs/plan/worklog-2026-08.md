# 2026-08 工作记录索引

> 本文件是历史索引，不维护任务状态。当前状态只看 [`PLAN.md`](../../PLAN.md)。
> 拆分前逐条完整记录保存在[冻结快照](archive/full-plan-snapshot-2026-08-09.md)；按下列标题在快照中定位即可，
> 日常接管不得完整读取冻结快照。

## 2026-08-09

### 计划与范围

- 拆分 1723 行长计划：根 PLAN 保留唯一状态，分域规格保存范围/验收，完整历史冻结。
- 对照 `virtuoso-bridge-lite`：新增 M4A/M4B/M5A，扩展 M6/M8，生产 raw execution 仍关闭。
- 拟增 M4-00：持久 loader、verified activation、CAS、显式 rollback、fresh-start/restart，不再日常 Console bootstrap。

### M3

- M3-07 真实 fixture/parser 与 G3 通过：live 8/8，三类 CLI 重复稳定，workspace 七文件哈希不变。
- M3-07 adapter/deployment/probe：版本锁定 Window→Design，修正 `Design.lib_name` 和合法空 parameter string。
- M3-06 read facade/handlers/JSON CLI：四个 read handlers、typed facade、显式 socket CLI。
- M3-05 bounded filtering/pagination：10,000 scan limit、500 transfer page、256 KiB response hard cap。
- M3-04 target resolution：focused/explicit target、歧义拒绝、bounded candidates。

### M2

- G2 通过并完成 M2：tunnel/state reuse、profile isolation、loopback-only。
- M2-08 文件传输策略：`IC_Server_Local` 冻结为历史 alias；当前 `IC_Server` 支持受控直接 SCP。
- M2-07 failure/stale：五类 stale 矩阵、Addon 丢失、master failure、ADS exit 收敛。
- M2-06 lifecycle：六命令 CLI、真实 ADS start/restart/status/stop；使用显式 `ControlPersist=yes`。
- M2-05 state：profile/client 私有 atomic state、PID/UID/start ticks、stale identity。
- M2-04 forwarding：streamlocal/loopback、port conflict、ControlMaster forward/cancel。
- M2-03 deployment：内容寻址 release、created→reused、manifest/owner/mode/digest/link 复验。
- M2-02 SSH：无 shell runner、jump host、Git OpenSSH ControlMaster。
- M2-01 config/profile：无副作用 discovery、env precedence、case-sensitive isolation。

### M1 接力

- M1-08 local status 通过并关闭 M1；G1-01..G1-03 全部通过。
- M1-07 request replay cache、M1-06 admission limits 在真实 ADS 验证。

## 2026-08-08

- M1-05 local client、M1-04 Qt Addon/dispatcher、M1-03 result/report、M1-02 protocol、M1-01 package、M1-00 IPC 依次通过。
- H0 按维护者口径关闭；新电脑与 `IC_Server` 完成 M0 live 复现。
- 建立迁移/恢复基线和版本化文档；M0 完成并决定 M1 Qt IPC 路径。
- ADS/主机 restart 证明动态 Console bootstrap 不持久，成为后续 M4-00 输入。

## 2026-08-07

- 完成 F0 可行性、M0-01..M0-08 与 G0-01..G0-05。
- M0 health/session/schematic、dispatcher、SSH tunnel、deadline/concurrency/resilience 与无设计变化 live 验收通过。
- 多轮 runtime 部署和 Console bootstrap 是历史 spike 证据，不是当前推荐操作。

## 使用历史记录的规则

- 回归某个任务时，只在冻结快照中搜索精确任务 ID 或上述标题，不从头读取。
- 历史 socket/runtime/PID/port/token/path 不代表当前状态；使用前按当前 profile/state 和 identity 重新验证。
- 冻结快照内的 checkbox 是 2026-08-09 拆分时的历史画面，不得修改或作为当前状态读取。
