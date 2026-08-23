# 架构决策、知识来源与风险

> **HISTORICAL / SUPERSEDED:** 本文记录 typed-only 三通道架构时期的决策快照。尤其 D-001、D-006、D-016
> 及 M4A–M8 路线不再描述当前产品；当前 core 是在运行中的 ADS Python runtime 执行调用方 Python。
> 当前规则只看 [`PLAN.md`](../../PLAN.md) 和 [`AGENTS.md`](../../AGENTS.md)。

> 本文件保存架构状态，不保存任务 checkbox、当前任务或活跃认领。任务状态只看 [`PLAN.md`](../../PLAN.md)。

## 决策记录

| 编号 | 决策 | 状态 | 依据 |
| --- | --- | --- | --- |
| D-001 | 采用 GUI Bridge、Automation Worker、Simulator Worker 三条执行通道 | 已接受 | F0 调查 |
| D-002 | GUI Bridge 首选 ADS Python Addon，不以 AEL Process busy-loop 为主桥 | 已接受 | Keysight 示例与 AEL Process 限制 |
| D-003 | RPC 仅绑定 loopback，远程统一经 SSH tunnel | 已接受 | 宿主代码与共享服务器安全边界 |
| D-004 | GUI DE/UI 调用必须串行进入 ADS 主线程 | 已接受 | ADS Python 文档与 live 证据 |
| D-005 | `[x]` 表示验收通过，不表示仅完成编码 | 已接受 | 跨对话协作规则 |
| D-006 | 生产 Bridge/loader/workers 永久关闭 raw Python/AEL；agent 不控制或键鼠自动化 ADS Console；用户可执行固定、文档化的 manual attach bootstrap | 已接受 | 生产能力只以受限 typed operation 扩展，手工 attach 不构成远程执行通道 |
| D-007 | M0 使用有界 JSON/HTTP `POST /rpc`，不复刻 XML-RPC 示例 | 已接受 | M0-01 协议评审 |
| D-008 | M0 即使仅监听 loopback 也强制每实例 256 bit bearer | 已接受 | 共享服务器 loopback 不提供用户隔离 |
| D-009 | GUI 请求全局串行；deadline 后不宣称已取消，request ID 防重复 | 已接受 | GUI thread 与 dispatcher 边界 |
| D-010 | M0 后先执行 H0 迁移门，再启动 M1 | 已接受 | 新电脑/服务器迁移要求 |
| D-011 | M1 采用 user-only `QLocalServer` + `Qt.QueuedConnection`，外部 bridge 独立进程 | 已接受 | M1-00 live 验收 |
| D-012 | request 使用 `ads-bridge/1` exact envelope、canonical UUID、不可变 registry 和标准库 schema | 已接受 | M1-02 验收 |
| D-013 | response 使用统一 9 字段 envelope；timeout 区分 `not_started`/`completion_unknown` | 已接受 | M1-03 验收 |
| D-014 | M4 写前先完成持久 loader；只按 SHA-256 选择并复验 DeploymentManager release | 已由 D-023 取代 | 自动启动与 release lifecycle 不再阻塞核心 Bridge 功能 |
| D-015 | activation 使用 quiesce、隔离验证、原子 handler swap、CAS state 和显式 rollback | `DEFERRED` 到 M8-15 | 仅在可选自动 Addon/release lifecycle 重新 GO 后继续 |
| D-016 | 不在生产解除 D-006；M8-08 只评估隔离 break-glass，允许 NO-GO | 已接受 | 保留研究自由度而不把生产桥变成通用 RCE |
| D-017 | 与参考项目追求工作流层 ADS 等价/增强，不复制 API 数量、名字或 SKILL/Maestro 语义 | 拟议，待路线图确认 | 两套 EDA 对象和公开入口不同 |
| D-018 | M4 保持最小写门；logical authoring 进入 M4A，layout/stream 进入 M4B，并继承 typed/preview/CAS/save/audit | 拟议，待路线图确认 | 原 M4 无法覆盖完整设计工作流 |
| D-019 | 使用 ADS-native simulation plan；M5 单 job、M5A plan/sweep/optimization/waveform、M6 artifact/fleet | 拟议，待路线图确认 | 不强套 Maestro/ADE，同时保持 provenance |
| D-020 | 产品内置 capability catalog、docs/API finder、分域 skills 和 golden workflows | 拟议，待路线图确认 | 基本可发现性不能依赖当前会话 MCP |
| D-021 | Visio、digital import、Verilog-A 等先走 M8-14 GO/NO-GO | 拟议，待路线图确认 | 控制范围并要求价值/API/安全/测试证据 |
| D-022 | 根 `PLAN.md` 是唯一任务状态源；规格分域、历史冻结，接管只读 PLAN + 当前规格 | 已接受 | 降低每次接管上下文而避免状态漂移 |
| D-023 | 每个新 ADS 进程由用户执行一次固定 bootstrap 是正式启动基线；自动 Addon、verified activation、原子升级/rollback 为 M8-15 可选增强 | 已接受 | 手工 attach 后 Bridge 功能不变，且 Console 保留完整启动错误；优先先跑通再逐层加固 |

## 知识来源与参考实现

- ADS 2025 API、Addon、DE/PDE、GUI、layout、simulation 和 dataset 行为优先查询 ADS2025 Help RAG MCP。
- ADS Help 仍需用安装源码和 isolated live fixture 处理版本/文档差异；不能将示例当成当前版本事实。
- Virtuoso IC25 API 与行为优先查询 Virtuoso IC25 MCP。
- 参考项目固定为 `D:\Users\Administrator\Documents\GitHub\virtuoso-bridge-lite`，保持只读；迁移机器后重新确认路径。
- 参考实现只用于架构/能力/失败语义对照，Virtuoso 语义未经 ADS 证据不得移植。

## 已知风险与处理

| 编号 | 风险/问题 | 处理阶段 | 当前处理 |
| --- | --- | --- | --- |
| R-001 | `_pde_app.ui.execute_in_main_thread()` 是 private API | M0/M1 | M0 已隔离/live；M1 优先 Qt slot，只保留版本锁定 fallback |
| R-002 | `execute_in_main_thread()` 无直接返回值 | M0 | 已用 result mailbox + Event live 验证 |
| R-003 | GUI task 通用安全取消能力未知 | M0/M6 | queued 可取消；running 返回 completion unknown，不强制声明取消 |
| R-004 | PDK/CDF 影响参数修改和 netlist | M4/M5 | 只在专用 workspace/PDK fixture 验证 |
| R-005 | SSH login shell 的 `hpeesofsim` 动态库环境不完整 | M5 | 实现 install/runtime resolver 与每命令 boot environment |
| R-006 | 服务器上的 user-level ads-bridge Addon autoload 未验收且可能在启动时弹错 | M4-00/M8-15 | ADS 停止时只精确停用/移除本工具注册；当前使用 manual attach，自动 Addon 仅在 M8-15 重新评估 |
| R-007 | 多窗口编辑计划产生竞争 | 全程 | 唯一状态源、活跃认领和最小修改范围 |
| R-008 | 历史 ic-transfer upload 认证失败 | M0/M2 | 已解除；当前正式部署使用 DeploymentManager，直接 SCP 有明确边界 |
| R-009 | 历史 ic-transfer/ADS 用户交接权限 | M0/M2 | 已通过用户组会话物化；长期文件闭环由 M2/M6 负责 |
| R-010 | embedded Python background listener 突发调度暂停 | M0/M1 | M0 HTTP 不生产化；M1 Qt IPC 已 live 验证并可恢复 |
| R-011 | M0 validation error identity 不完整 | M1 | M1 strict protocol 已保证 identity 后错误回显 |
| R-012 | Help/probe 中存在机器相关路径/alias/端口 | H0/M2 | M2 profile/config 消除硬编码；历史值只作证据 |
| R-013 | ADS 退出可能残留 filesystem socket node | M1/M2 | 结合 profile、PID/start、owner/type/mode/connect 精确判 stale，不盲删 |
| R-014 | 若未来启用持久 loader，它会成为长期 trust root，弱验证会重新引入代码执行 | M8-15 | 当前 manual attach 不依赖该 gate；未来 GO 后再恢复摘要/manifest/UID/mode/link 验证 |
| R-015 | 同进程 release 切换可能残留旧 module/handler | M8-15 | 当前不要求动态 activation；未来 GO 后再验收 quiesce、隔离导入和原子 swap |
| R-016 | ADS user Addon discovery/start/exit/recovery 可观察性不足 | M8-15 | 已有失败证据保留；当前由 manual attach 在 Console 暴露错误，未来自动化前先实现本地启动诊断 |
| R-017 | CPython/AEL blacklist 不是安全沙箱 | M8-08 | 必须 OS/process/filesystem/network 隔离；证明不足即 NO-GO |
| R-018 | ADS 公开 API 可能不覆盖全部 library/schematic/symbol authoring | M4A | 逐 action capability/live；unsupported/NO-GO，不退回 raw execution |
| R-019 | 多对象 authoring 可能无真正 atomic undo，timeout 后可能 partial | M4/M4A/M4B | preview/CAS/save boundary/逐项 result/re-read/snapshot；不虚假声明 atomic |
| R-020 | layout unit/technology/layer/via/stream map 错误可能严重损坏设计 | M4B | disposable fixture、technology-aware preflight、snapshot/digest、失败不覆盖 |
| R-021 | ADS GUI controller 配置可能无法完整 round-trip | M5A | 保留 unsupported fragments 并 fail closed；plan/netlist/dataset provenance 核对 |
| R-022 | 大型复杂 dataset 无法安全装入 DataFrame/JSON | M5A/M6 | metadata 先行、slice/page/chunk/stream、artifact digest 和硬上限 |
| R-023 | fleet 上 ADS/PDK/model/license 环境可能不等价 | M6-11 | placement 绑定 environment digest；禁止静默 fallback |
| R-024 | 本地 autostart/reconnect 可能重复 tunnel、泄漏 secret 或连 stale ADS | M8-12 | singleton/private state/process identity/no-secret argv-log/bounded backoff |
| R-025 | 参考能力对齐显著扩大范围并拖延核心闭环 | M4A..M8 | M4-00 不扩展；独立阶段门；optional 走 M8-14；证据不足允许 NO-GO |
| R-026 | 拆分计划后可能出现状态漂移或漏读安全边界 | 全程 | checkbox/认领/依赖只在 PLAN；安全不变量保留在 PLAN；规格无状态；自动检查链接/ID |
