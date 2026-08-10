# 规划文档索引

根目录 [`PLAN.md`](../../PLAN.md) 是唯一任务状态源。这里的文档只定义规格、验收、决策、风险和历史证据；
不得在本目录维护任务 checkbox、当前任务或活跃认领。

## 日常接管

先完整读取根 `PLAN.md`，然后只读取其中“当前规格”链接的一个文档：

| 文档 | 用途 |
| --- | --- |
| [M4 手工 attach 与安全写](m4-loader-and-safe-write.md) | M4-00..M4-07、G4；自动 Addon 为后续可选增强 |
| [M4A design authoring](m4a-design-authoring.md) | library/schematic/symbol/netlist authoring |
| [M4B layout 与 stream](m4b-layout-and-stream.md) | layout reader/mutation、GDSII/OASIS 等 interchange |
| [M5/M5A 仿真与数据](m5-simulation-and-data.md) | runtime/netlist/job/dataset、plan/sweep/optimization/waveform |
| [M6 jobs 与 artifacts](m6-jobs-and-artifacts.md) | job state/recovery、transfer/snapshot/sanitization/fleet/trace |
| [M7/M8 产品化](m7-m8-productization.md) | X11 recovery、安全/接口/skills/docs/autostart/release |

## 按需阅读

| 文档 | 何时读取 |
| --- | --- |
| [参考能力对照](reference-parity.md) | 评审最终范围、参考项目差距或 optional GO/NO-GO |
| [决策与风险](decisions-and-risks.md) | 当前规格明确引用、架构变更或风险复核 |
| [M0–M3 已完成摘要](completed-m0-m3.md) | 回归已完成阶段或确认既有能力 |
| [2026-08 工作记录索引](worklog-2026-08.md) | 调查历史失败、部署或接力证据 |

## 冻结归档

[拆分前完整计划快照](archive/full-plan-snapshot-2026-08-09.md) 保留 2026-08-09 的逐任务说明和完整工作记录。
它不是状态源，默认不得完整读取；只在审计或回归时搜索精确任务 ID/标题。
