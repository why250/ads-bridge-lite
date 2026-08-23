# 规划文档索引

> **HISTORICAL / SUPERSEDED:** 根目录 [`PLAN.md`](../../PLAN.md) 是唯一当前产品边界和任务状态源。
> 本目录中的 M4A–M8、reference parity、job/artifact/fleet、fingerprint/CAS/provenance 等路线是旧架构资料，
> 不再是待实现 roadmap。不得从这些文档恢复 backlog。

## 当前接管

先读取根 `PLAN.md`。只有当前任务明确需要历史实现背景时，才按链接读取一份相关文档。

## 已冻结 proof / convenience 参考

| 文档 | 用途 |
| --- | --- |
| [M4 手工 attach 与安全写](m4-loader-and-safe-write.md) | 已完成 typed parameter proof 的历史设计背景 |
| [M5/M5A 仿真与数据](m5-simulation-and-data.md) | 已完成固定 M5 proof 及未采用 headless/job 路线的历史背景 |

## 已被当前 core 定位取代的路线

| 文档 | 历史用途 |
| --- | --- |
| [M4A design authoring](m4a-design-authoring.md) | library/schematic/symbol/netlist typed authoring 平台 |
| [M4B layout 与 stream](m4b-layout-and-stream.md) | layout mutation 与 stream job 平台 |
| [M6 jobs 与 artifacts](m6-jobs-and-artifacts.md) | job state/recovery、artifact、fleet 和 scheduler |
| [M7/M8 产品化](m7-m8-productization.md) | X11 recovery、审计、skills、autoload 和 release 平台化 |
| [参考能力对照](reference-parity.md) | 旧的最终能力/参考项目 parity 路线 |
| [决策与风险](decisions-and-risks.md) | typed-only 三通道架构的历史决策快照 |

## 按需阅读

| 文档 | 何时读取 |
| --- | --- |
| [M0–M3 已完成摘要](completed-m0-m3.md) | 回归已完成阶段或确认既有能力 |
| [2026-08 工作记录索引](worklog-2026-08.md) | 调查历史失败、部署或接力证据 |

## 冻结归档

[拆分前完整计划快照](archive/full-plan-snapshot-2026-08-09.md) 保留 2026-08-09 的逐任务说明和完整工作记录。
它不是状态源，默认不得完整读取；只在审计或回归时搜索精确任务 ID/标题。
