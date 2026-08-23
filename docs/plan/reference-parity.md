# 与 `virtuoso-bridge-lite` 的最终能力对照

> **HISTORICAL / SUPERSEDED:** 本文的“最终路线”已被 core execution 产品定位取代；参考项目不是 parity target，
> 表中的未实现能力不是 backlog。

> 本文件是能力范围说明，不是任务状态源，也不是当前 backlog。
> 任务状态、依赖和阶段门只看根目录 [`PLAN.md`](../../PLAN.md)。
> 不要把 M4A/M4B/M6/M7/M8 当作现在要做的事。

## 对照原则

比较的是最终可完成的用户工作流，不复刻 Virtuoso 的模块名、SKILL API 或 Maestro 语义。ADS 等价能力必须先由
ADS2025 Help、ADS 2025 安装源码或隔离 live fixture 证明。ADS 没有可靠公开入口时，允许形成有证据的受限实现或
`NO-GO`，不得用 raw Python/AEL、Console 自动化或虚假兼容层补洞。

## 能力矩阵

| 参考能力域 | 当前基线 | 最终路线 | 定位 |
| --- | --- | --- | --- |
| local/remote transport、SSH/profile、版本化部署 | M1/M2 已完成；每个 ADS 进程 manual attach | M4-00 固化手工 attach；M8-12 补 tunnel 重连；M8-15 可选评估 ADS autoload | 核心覆盖，自动 attach 可选 |
| raw SKILL/`.il`/stdin 任意执行 | 生产通道关闭 | 永久禁止；M8-08 只评估完全隔离的 break-glass，允许 `NO-GO` | 有意不复制 |
| schematic 结构化读取 | M3 已完成 | M8 冻结 schema、兼容矩阵和公开接口 | 已覆盖 |
| schematic create/modify/delete/rename/wire/pin | M4 仅有单参数安全写 | M4A typed authoring、batch change set、save/rollback 和冲突保护 | ADS 等价待实现 |
| symbol 读取、编辑和 schematic→symbol | 当前未实现 | M4A symbol schema、terminal order、生成/编辑 capability | 待实现/调查 |
| layout geometry/layer/net 读取与编辑 | 当前未实现 | M4B reader、typed geometry mutation、technology/layer/via 验证 | 待实现/调查 |
| GDS/XStream 等 stream interchange | 当前未实现 | M4B 使用 ADS 支持的 GDSII/OASIS、stream map、日志、摘要和原子发布 | ADS-native interchange |
| library/cell/view/category 与 technology binding | M3 只有 catalog 读取 | M4A 生命周期、copy/rename/delete、category 和 PDK/technology binding | ADS 等价待实现 |
| schematic netlist import/export | M5 原来只有 generation/staging | M4A 负责设计 interchange；M5 负责可仿真 netlist provenance/staging | ADS-native 分层实现 |
| Maestro/ADE 配置、run/wait、结果 | 没有 ADS 等价配置模型 | M5A 建 ADS controller/analysis/sweep/corner/optimization plan；M5/M6 执行恢复 | ADS-native，不复制 Maestro API |
| standalone simulator 与并行提交 | M5 规划单机 `hpeesofsim` | M5/M5A 完成执行语义；M6-11 增加跨 profile/server 与 license quota | ADS 等价待实现 |
| dataset、waveform、scalar metric、大数据 | M5 原来只有 DataFrame/CSV summary | M5A 增 axis/unit/complex/shape、metric、slice/export 和大数据策略 | ADS 等价待实现 |
| upload/download、snapshot/log/provenance | M2 有部署传输，M6 有基础 job artifact | M6-08..M6-12 增产品 facade、sanitization、snapshot、fleet、trace | 等价并强化安全 |
| window/screenshot/modal recovery | 参考项目有窗口/focused snapshot | M7 建 ADS 独立观察与恢复通道 | ADS 侧增强 |
| CLI、文档查找、Agent skills、examples | 原 M8 过于笼统 | M8-09..M8-14 增分域 skills、finder、golden workflow 和 optional matrix | 产品层待补齐 |

## 最终仍存在的明确差异

- 生产 raw execution 是永久安全差异，不作为“功能缺失”通过弱化边界来修复。
- 不承诺 API 数量或命名逐项相等；ADS schema 只表达 ADS 可证明的真实对象和语义。
- schematic→Visio、digital import、Verilog-A 辅助流、viewer integration 和其他参考项目特有能力先进入 M8-14；
  只有 ADS 用户价值、公开入口和可测试边界同时成立才建立后续实现任务。
- 参考仓库已有大规模成熟测试面；本项目通过 capability/compatibility/coverage manifest 按公开能力覆盖验收，
  不机械追求测试数量相同。

## 预期优势

- 固定 manual bootstrap、owner-only endpoint 和清晰 attach 边界优先保证当前可用性；verified loader/CAS activation 仅在未来确有收益时恢复。
- typed operation、preview、target fingerprint、save boundary 和审计优先于通用代码执行自由度。
- request/job/artifact trace、失败保留、原子发布、sanitized derivative 和 fleet environment identity 形成统一证据链。
- ADS GUI Bridge、headless simulator、artifact worker 和 X11 恢复通道职责分离。

参考仓库固定路径：`D:\Users\Administrator\Documents\GitHub\virtuoso-bridge-lite`。该仓库只用于架构和能力对照，
不得修改；迁移到新电脑后需重新确认路径。
