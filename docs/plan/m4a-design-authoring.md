# M4A：ADS logical design authoring

> **HISTORICAL / SUPERSEDED:** 这是把 ADS authoring 扩展为 typed operation 平台的旧提案，不是当前 roadmap。
> 高层 authoring 默认由本地 Python 通过 `AdsSdk.execute_python()` 编排；不要按本文恢复 backlog。

> 本文件只定义范围和验收，不维护 checkbox、认领或动态依赖。权威任务状态与依赖只看 [`PLAN.md`](../../PLAN.md)。

## 目标与原则

在 M4 单参数写不变量上提供真实 ADS logical design 工作流：library/cell/view、schematic、symbol 和 netlist interchange。
每类 object/field/action 先建立 ADS 2025 capability matrix，明确 risk、precondition、transaction/save/undo、PDK 影响和失败语义。
没有公开且可验证入口时返回稳定 `UNSUPPORTED_CAPABILITY` 或形成经审查 NO-GO；不得回退到 raw Python/AEL、Console 或键鼠。

数据操作不隐式打开 GUI 窗口，也不读取 GUI current selection。所有 target 使用 canonical identity 或与 design fingerprint 绑定的引用。

## 任务规格

### M4A-01：capability matrix

- 查询 ADS2025 Help RAG、安装源码和官方示例；仅在 disposable workspace 做 live spike。
- 锁定 library/cell/view、category/membership、technology/PDK binding、schematic、symbol、netlist import/export 的公开入口。
- 记录 GUI-thread、open/close/save、transaction/undo、version/PDK 限制、数据类型、单位和并发边界。
- 每个 action 标记 GO、受限或 NO-GO，并定义 typed schema/error；不以 Virtuoso API 推定 ADS 支持。

### M4A-02：library/cell/view lifecycle

实现 list/create/copy/rename/delete、category/membership 和 technology/PDK binding。固定 target identity、existence/current fingerprint、
destination collision、显式 overwrite/replace policy 和 destructive confirmation。copy/rename/delete 后独立 catalog/reopen 验证；
unknown object、跨 PDK/technology 不兼容或 unsupported view fail closed。

### M4A-03：schematic authoring

覆盖可证明的 instance、pin/port、wire/net、label、parameter、placement/orientation、rename/delete。每类对象有 canonical identity、
typed properties、单位/坐标和 deterministic result ordering。禁止隐式 current design/selection；reference resolution 歧义返回有界候选。

### M4A-04：batch change set

实现有界 batch、dry-run diff、expected design fingerprint/CAS、单一 transaction/save boundary 和 completion-unknown 查询。
每个 child operation 有 identity/result；中途失败不能把整体标为 success。若 ADS 无真正 atomic rollback，必须返回 partial state、
已执行集合、未执行集合、save 状态和恢复 snapshot。

### M4A-05：symbol

实现 symbol 结构化读取、pin/terminal/label/order schema，以及 ADS 支持的 create/modify 和 schematic→symbol generation。
验证 schematic terminal 与 symbol terminal 的名称、方向、顺序和 semantic label；只支持子集时逐能力报告，不伪造完整成功。

### M4A-06：netlist interchange

实现明确列举格式/dialect 的 schematic netlist import/export facade。执行前验证 encoding、大小、include/model/PDK 路径、目标冲突、
overwrite 和 destination ownership。使用唯一 staging、日志终态、manifest/digest 与原子发布；import 的临时 view/replace/cleanup 必须
有精确 ownership 证明，失败保留诊断并不覆盖既有成功设计。

### M4A-07：golden workspace

建立 create→modify→save→close/reopen→inspect、copy/rename/delete、symbol generation 和 netlist round-trip fixtures。
每个 destructive case 有前置 snapshot、设计/文件 digest、expected diff、失败注入和恢复证明。正式 live 不使用用户设计。

## 阶段门判定

- G4A-01：公开 authoring 均为 typed/allowlisted operation；raw/Console/隐式 selection 关闭。
- G4A-02：dry-run、执行、重放 identity 稳定；conflict/timeout/partial 不误报完整成功。
- G4A-03：create/modify/save/reopen 回读一致；replace/delete/rename 显式、可预览、可审计、可恢复。
- G4A-04：每个声明能力有 fixture/live 证据；unsupported/NO-GO 明确且不伪装成兼容。
