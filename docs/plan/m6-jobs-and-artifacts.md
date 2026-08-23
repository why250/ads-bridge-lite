# M6：jobs、artifacts、恢复与 fleet

> **HISTORICAL / SUPERSEDED:** job framework、artifact manifest、recovery、fleet 和 scheduler 是旧平台路线，
> 不属于当前 core Bridge，也不是待实现 backlog。

> 本文件定义范围和验收，不维护 checkbox。权威状态在 [`PLAN.md`](../../PLAN.md)。前置为 M5A/G5A 全部通过。

## 目标与不变量

建立可靠的长任务、文件闭环和跨 profile/server 编排。清理、覆盖、发布和取消都需要 ownership/identity 证明；
transport/client timeout 不等于远端任务已停止；任何失败都不得覆盖上一次成功产物。

## 任务规格

### M6-01：owned workdir 与 retention

workdir 只能位于 profile/client-owned canonical root，名称由 job identity 派生并防碰撞。创建后验证 UID/mode/type/link/ancestor；
state/manifest 记录 owner token、created time、retention class。禁止清理未知、无 manifest 或 identity 不匹配的目录。

### M6-02：staging 与原子发布

输入 stage 生成精确 entry set、role、size/digest；执行前复验。输出先进入 job-private staging，验证终态、type/size/digest 和 provenance，
再以同 filesystem 原子 publish。existing destination 默认拒绝；显式 replace 先保留旧版本并验证 recovery。

### M6-03/M6-04：job state 与查询

canonical 状态机为 queued/running/succeeded/failed/timed_out/cancelled，并允许明确的 completion_unknown/reconciling 边界。
原子 state 记录 job/process/host/profile/release/input identity。公开 status、bounded log tail、artifact manifest；查询无副作用。

### M6-05/M6-06：取消与 timeout

验证 `hpeesofsim` graceful signal、等待期和精确 process-group forced stop。强制停止前重验 PID/UID/start ticks/cmd/workdir ownership；
失败不升级到更宽目标。GUI task 继续遵守 queued 可取消、running completion unknown，不宣称 client timeout 已取消 host task。

### M6-07：failure retention 与 recovery

失败保留有界 log/input/state/partial artifact；成功按 retention 清理；restart 扫描只读取 owned manifest，结合 process identity、terminal log、
artifact digest 和 publication state 收敛 stale job。不自动重跑 completion-unknown job，不重复发布。

### M6-08：artifact transfer facade

提供 upload/download/list/verify；local/remote path translation 只允许 profile-owned roots。验证 regular file/directory、owner/mode/link、
size/digest 和边界；下载到唯一 temp 后重验 remote snapshot 与 digest，再原子发布。recursive transfer 使用 manifest，不跟随 link。

### M6-09：snapshot bundle

canonical manifest 记录 input/output/log/config/provenance 角色、相对路径、size/digest、producer identity、生成时间和 retention。
调用方显式选择 filter/roles；没有“打包整个目录”的隐式默认，顺序不依赖文件系统 enumeration。

### M6-10：sanitization

raw/sanitized artifact 明确区分。sanitized derivative 记录 source digest、sanitizer identity/version/config digest；二进制或未知格式 fail closed。
日志、example 和默认分享路径不发布未脱敏设计、模型、绝对环境路径或 secret。sanitizer 失败不改写 raw source。

### M6-11：fleet scheduler

请求指定 target pool；调度遵守 per-host/profile concurrency、ADS/PDK/model capability、license/resource quota、fairness 和 drain。
记录 placement reason/environment digest。partial outage、cancel、scheduler restart 后 reconcile；不得静默切换到语义不同环境。

### M6-12：trace

贯通 external request ID、GUI operation ID、job/subtask ID、artifact manifest 和 audit/log trace ID。从任一公开 identity 可定位有界执行链；
trace 不记录 bearer、SSH material、任意环境 dump 或源码。跨 process/server 的 identity 必须防碰撞、可验证并稳定序列化。

## 阶段门判定

- 失败不覆盖既有成功产物；清理只作用于 owned 目录。
- 客户端/scheduler restart 后 job state 可收敛，不重复执行或发布。
- upload/download/snapshot 的 digest、role、provenance 可验证；raw/sanitized 不混淆。
- fleet 遵守 environment/license/resource，主机故障和 cancel 可恢复。
- 结果可沿 trace 追到请求、release/profile、input/log/artifact 且不泄漏 secret。
