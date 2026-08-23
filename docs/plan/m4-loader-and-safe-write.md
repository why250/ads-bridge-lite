# M4：正式手工 attach 与第一个安全写闭环

> **HISTORICAL / PARTIALLY SUPERSEDED:** M4 参数写入保留为已验证 proof/convenience；本文的 typed-only 产品路线、
> raw execution 禁令和后续 M8 loader 路线已被当前 core `AdsSdk.execute_python()` 定位取代。当前边界只看
> [`PLAN.md`](../../PLAN.md)。

> 本文件定义范围和验收，不维护任务状态。当前任务、checkbox 和认领只看 [`PLAN.md`](../../PLAN.md)。

## 目标与前置

先把“每个新 ADS 进程由用户执行一次固定 bootstrap”固化为正式、稳定、可诊断的启动方式，再完成
“读取明确目标 → 修改一个白名单参数 → 保存 → 回读验证”。前置为 M3 和 G3 全部完成。
M4-00/G4-00 通过前不得实现或 live 执行任何设计写操作。

当前 typed SDK disposable fixture 的固定 attach、smoke、恢复与证据步骤见
[M4 typed SDK live runbook](../m4-typed-sdk-live-runbook.zh-CN.md)。

ADS user Addon 自动启动、verified activation、原子 loader/release 升级和自动 rollback 不再是 M4 前置门；
它们保留为 M8-15 的可选增强。决策背景见
[手工 Console attach 作为正式启动基线](../manual-console-attach-decision.zh-CN.md)。

## 生产安全边界

- 正式 GUI Bridge、loader、Automation Worker 和 Simulator Worker 永久不提供 raw Python/AEL、任意 import path 或任意 shell。
- Agent 不操控 ADS Interactive Python Console，也不通过键鼠粘贴代码。
- 用户只在每个新 ADS 进程中手工执行一次固定、文档化、可审查的 bootstrap；不得把它扩展为远程代码输入通道。
- agent 可通过 SSH/CLI 部署、离线校验和检查 endpoint，但不能代替用户向 Console 输入代码。
- bootstrap 不自动打开设计，不隐式 modify/update/save；设计 operation registry 继续只接受 typed allowlist。
- M8-08 隔离研究通道不得由 bootstrap、生产 endpoint 或现有 ADS 进程启用、加载或转发。

## M4-00：正式手工 Console attach

### 当前基线

手工 attach 的正式契约保持最小：

1. bootstrap 使用固定、文档化入口，上传后回读 owner、mode、size 和 SHA-256。
2. 用户在 ADS Interactive Python Console 中执行一条固定命令；同一 ADS 进程不需要为每次请求重复执行。
3. bootstrap 在 ADS GUI Python 环境中创建 owner-only `QLocalServer` endpoint，并注册当前正式 allowlisted handlers。
4. 重复执行必须幂等：已有正确 runtime 时返回 `already_running`，不得创建重复 endpoint 或替换未知实例。
5. 成功输出结构化 ready 结果；失败在 Console 保留可定位的 exception/traceback，不用只有外层错误码的弹窗盲猜。
6. endpoint ready 后由 agent 通过 SSH/CLI 完成 health、session、catalog 和 schematic smoke。
7. ADS 正常退出后 endpoint 消失；若宿主退出跳过 Qt/Python cleanup，下一次 attach 只能在进程级排他锁、私有目录、
   socket owner/mode/link/device/inode 和无 listener 全部验证后精确恢复 stale 节点，不得按路径名或仅凭一次连接失败删除；
   下一次 ADS 启动仍由用户重新执行同一 attach 流程。
8. stopped-ADS 时精确停用或移除本工具当前未验收成功的自动 Addon 注册；不覆盖未知 XML、其他 Addon 或未知文件。

### 既有 loader 资产

此前形成的 Addon lifecycle 调查、trust-root/install/check、activation/rollback/CAS 和迁移代码用于历史证据和
未来 M8-15 评估；其任务状态只看根 `PLAN.md`。这些资产当前：

- 不作为 M4-00D/G4-00 的依赖；
- 不要求继续 fresh-start、A→B→A 或 corruption/recovery live 验收；
- 不宣称已经达到生产自动启动或升级/rollback 验收；
- 不清理 loader/release 源码或既有证据；只允许按前述边界精确停用本工具现场注册。后续若恢复开发，必须先解决
  启动诊断和真实 Addon context 差异。

### M4-00D：离线与 live 验收

离线覆盖：bootstrap 固定入口、owner/mode/digest 回读、幂等启动、重复 endpoint 拒绝、结构化成功标记有界、
失败保留本地原生 traceback、生产 registry 无 raw Python/AEL/shell operation，以及 package import 无网络/进程副作用。

真实 ADS 只覆盖最小闭环：

1. 精确退出本工具未验收自动注册后，ADS clean start 不再出现该 loader 的启动错误。
2. 新 ADS 进程中用户执行一次固定 bootstrap 后产生 owner-only endpoint。
3. health 精确报告 ADS PID/UID、GUI thread、backend 和 allowlisted operations。
4. session/catalog/schematic 正式 CLI smoke 通过，测试 workspace 关键文件摘要不变。
5. 同一进程重复 bootstrap 返回幂等结果，endpoint 和 handler identity 不变。
6. ADS 正常退出后 endpoint 不再服务；再次启动 ADS 并执行同一 bootstrap 可恢复服务。
7. lint/type/unit/regression/diff/generated/secret 与生产 raw-execution 门通过。

## M4-01..M4-07：第一个设计写闭环

### M4-01：风险分类和 policy

定义 `read/modify/replace/destructive`，每个 operation 固定 risk class、target kind、required precondition、是否需要 preview、save、
confirmation token 和 audit fields。默认 deny；capability negotiation 只公开当前版本实际注册的 operation。

### M4-02：参数验证

目标必须是 canonical workspace/library/cell/view/object/parameter identity；验证存在性、当前值 fingerprint、ADS/PDK 参数类型、单位、
允许枚举、范围和只读属性。错误在进入 mutation 前返回稳定 typed failure。

### M4-03：transaction/save boundary

区分内存修改、design update、save、reopen/re-read；记录 ADS transaction/undo 的真实边界。不能证明原子性时不得宣称 atomic，
必须返回逐阶段状态和恢复要求。

### M4-04：dry-run/change preview

preview 固定显示 target/current/proposed/normalized value、单位转换、risk、precondition、save impact 和 expected design fingerprint；
preview identity 绑定实际执行，stale preview 拒绝。

### M4-05：单参数 modify/save/re-read

只实现一个白名单参数 operation。执行必须重验 target/current fingerprint，修改后显式 save，再通过独立读取路径 re-read；
返回 before/after、save/result identity 和 audit trace。

### M4-06：失败与恢复

覆盖 invalid target/value/unit/range、PDK rejection、stale fingerprint、save failure、timeout/completion-unknown 和 re-read mismatch。
任何失败不得误报 success；不能回滚时保留精确 partial state、snapshot 和人工恢复步骤。

### M4-07：专用测试 workspace

创建 disposable、版本化、小型 workspace/design fixture。mutation live test 前后保存关键文件 digest、design snapshot 和恢复副本；
不打开或修改用户当前设计，不把 runtime/state/artifact 写入 design workspace。

## 阶段门判定

- G4-00：ADS 不再触发未验收自动 loader；每个新进程执行一次固定 bootstrap 后 endpoint、health 和 M3 read smoke 稳定；重复 attach 幂等，生产 raw execution 关闭。
- G4-01：mutation 只命中精确目标和白名单字段。
- G4-02：save 后 re-read 一致；错误、timeout、partial 不误报成功。
- G4-03：release、request、设计 diff、snapshot、artifact 和恢复过程可审计。

每一门的通过状态只在根 `PLAN.md` 勾选。
