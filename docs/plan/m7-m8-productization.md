# M7/M8：独立观察恢复、产品化与发布

> **HISTORICAL / SUPERSEDED:** X11 recovery、通用审计/skills/capability catalog、release lifecycle 等平台路线
> 不属于当前 core Bridge，也不是待实现 backlog。

> 本文件定义范围和验收，不维护 checkbox。权威状态在 [`PLAN.md`](../../PLAN.md)。M7 前置 M6/G6；M8 前置 M7/G7。

## M7：X11 观察与模态恢复

目标是建立不依赖主 RPC 的观察/恢复通道。默认只观察；操作窗口必须使用用户显式指定的 window ID 和 allowlisted action，
不得使用模糊标题匹配自动点击，也不得把 screenshot/OCR 当作设计数据读取接口。

### M7-01/M7-02：window discovery

适配 ADS/hpeesofde/hpeesofdds X11 class，返回 stable bounded JSON：window ID、PID（可得时）、class、title、geometry、mapped/modal/focus。
不依赖 shell 拼接或 locale；拒绝 ambiguous/stale ID。

### M7-03：screenshot

评估 PySide2/Qt 或 X11 capture，记录 window identity、dimensions、format、timestamp 和 digest。截图路径明确依赖和权限；
不隐式安装系统包，不捕获未指定 desktop/window，不将图像上传到外部服务。

### M7-04..M7-06：dismiss policy

`dismiss-window ID --action ...` 仅支持经 live 验证的 close/cancel/acknowledge 等动作。策略按 ADS version、class、title pattern、geometry、
modal relation 和 safe action 建表；默认 observe-only。自动 dismiss 必须显式 opt-in、bounded、带 audit，并在 identity 变化时停止。

阶段门：主 RPC 被 modal 阻塞时仍能列出窗口；只操作明确 ID/action；截图/恢复不依赖未声明系统包。

## M8：安全、接口、知识层和发布

### M8-01：identity/audit/redaction

完成 token/session/release/profile/ADS process identity、audit schema、secret/path redaction、private runtime paths 和 fail-closed defaults。
审计有 size/retention，不能成为源码、设计、凭据或环境秘密的副本。

### M8-02/M8-03：compatibility 与 public API freeze

capability negotiation 精确映射 ADS/PDK/version/backend/operation/schema。冻结 CLI、Python API、JSON schemas、errors、exit codes、
pagination、timeout/partial semantics 和 deprecation policy；unsupported capability 明确可查询。

### M8-04：文档

完成安装、manual attach、profile/reconnect、read/author/simulate/artifact、故障排查、恢复和安全说明；若 M8-15
决定继续自动 Addon，再补充 autoload、升级/rollback/uninstall 文档。
命令示例不包含用户路径、token、私钥、生产 PDK 数据或任意 raw execution。

### M8-05/M8-09：Agent skills

建立公共 read-first/capability/preview/risk/recovery 基础，并拆分 `ads-design`、`ads-simulator`、`ads-netlist-data`、`ads-optimizer`。
每个 skill 只调用公开 typed API，明确触发条件、最小读取、危险动作门、timeout/partial 处理和恢复。用户完成固定 manual
attach 是进程启动前提；skill/agent 不把 Console 当作可控制的执行 fallback。

### M8-06/M8-07：tests 与 release

建立 daemon-free unit、recorded ADS fixtures、parser corruption、contract、CLI/Python schema 和最小 live smoke suites。
完成 version/license/package/wheel/entrypoint/clean install/manual attach/secret/generated-file/reproducibility 检查；自动
upgrade/rollback/uninstall 只在 M8-15 GO 后进入发布门。

### M8-08：隔离 break-glass 研究

这是 DEFERRED 的独立 GO/NO-GO 评估，不属于 M4..M7 依赖链。若进入 GO spike，必须使用独立 ADS 测试进程、disposable workspace、
独立 endpoint、专用低权限 OS identity 和隔离 filesystem/network/license；不得复用生产 loader、进程、endpoint、凭据、release state 或用户设计。

默认关闭且不能由远程请求启用。每次需要用户本地一次性授权，绑定脚本 canonical SHA-256、解释器/ADS identity、短 TTL 和单次 request ID。
脚本执行前可审查，stdout/stderr/time/memory/process/artifact 有硬上限，不隐式 retry。若 OS 级隔离无法独立证明，必须 `NO-GO`；
CPython/AEL blacklist 不算沙箱。无论结论如何，生产 capability 继续报告 raw Python/AEL unavailable。

### M8-10：内置 docs/API finder

离线搜索 CLI/Python/schema/error/example/ADS-version/capability 映射。ADS2025 Help RAG 是开发权威来源，但发布产品的基本可发现性
不依赖当前 Codex 会话配置外部 MCP。索引记录来源/version/digest，不复制无权分发的厂商全文。

### M8-11：golden workflows

为 inspect→author→simulate→analyze→artifact、layout stream、sweep/corner 和 optimization 建小型 examples、prompt templates 和
机器可检查 expected outputs。全部使用 disposable assets，不含用户路径、PDK 机密或生产凭据。

### M8-12：本地 tunnel autostart/reconnect

实现 Windows 登录自启、profile-scoped singleton、private state、health、bounded exponential backoff、SSH interruption reconnect 和 clean stop/uninstall。
它可以等待并明确报告 `manual_attach_required`，但不能操控 ADS Console；用户 attach 后自动恢复 health。不得连接 stale/wrong
instance，不在 argv/log 泄漏 secret。

### M8-13：coverage manifest

每个公开 operation 映射 schema、risk class、fixture、live smoke、ADS/PDK version、docs/example 和 compatibility status。
发布按能力覆盖验收，不机械追求参考仓库测试数量。

### M8-14：optional GO/NO-GO

评估 schematic→Visio、digital import、Verilog-A 辅助流、viewer integration 和未覆盖 interchange format。
只有 ADS 用户价值、公开入口、安全边界和可测试性都有证据且维护者确认 GO，才在根 PLAN 新增稳定任务编号；否则记录 NO-GO。

### M8-15：可选 ADS Addon autostart 与 release lifecycle

这是 `DEFERRED` 且不阻塞核心 Bridge 发布的 GO/NO-GO 评估。只有 manual attach 已稳定、存在明确无人值守需求且本地
启动诊断可以在不进入 Console 的情况下保留阶段和 traceback，才继续最小自动 attach。随后再分别评估摘要/权限复验、
activation/CAS/rollback、原子升级和失败恢复；不得再次把全部能力捆绑成一个不可诊断的 fresh-start gate。

## 最终发布门

- 新环境可从零安装并 smoke；公开接口 schema/example/failure semantics 稳定。
- Agent 默认 inspect/preview 后修改，危险动作不隐式执行。
- 生产 raw execution 永久关闭；M8-08 不污染生产边界。
- Windows 登录和 SSH 中断可恢复；ADS restart 后用户可重复执行正式 manual attach。自动 Addon 只在 M8-15 GO 后另行验收。
- 分域 skills、finder 和 golden workflows 能引导到可验证结果与恢复。
- 参考能力每项有 live/fixture 证据、明确受限项或 NO-GO；design/layout/simulation/artifact-fleet 在新环境可复现。
