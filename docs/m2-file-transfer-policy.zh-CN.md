# M2 文件传输策略

> 状态：M2-08 冻结；2026-08-09  
> 范围：历史 `IC_Server_Local`、当前 `IC_Server`、直接 SSH/SCP、正式 release 部署和旧
> `ic-transfer` 证据通道。

## 1. Alias 与环境基线

`IC_Server_Local` 是 M0 旧环境的历史 alias。它仍出现在 M0 文档、spike 和测试证据中，但不是当前
profile 的默认值，也不得被新实现硬编码。2026-08-09 的本机只读检查中，该名字没有用户级 SSH 映射，
只会按字面主机 `ic_server_local` 解析且 DNS 不可达。

当前 M2 profile 使用 `IC_Server`。它通过用户 SSH config 解析到 ADS 操作者 `userone`，BatchMode key
authentication 返回 UID 1000；本机同时提供 OpenSSH `ssh.exe` 和 `scp.exe`。用户已经明确批准本项目对
`IC_Server` 的直接 SSH、SCP 和后续上传。

历史 alias 不可达时不得静默改写 M0 证据，也不得猜测地址、用户或把它自动回退到 `IC_Server`。当前任务必须
从大小写精确的 M2 profile 或显式参数取得 SSH target。

## 2. 传输通道职责

| 内容 | 唯一/允许通道 | 规则 |
| --- | --- | --- |
| 正式 `ads_bridge` release | `DeploymentManager` 经受限 SSH stdin | 使用内容寻址 manifest/tar、owner/mode/digest 回读和原子发布；不得用 SCP 写入 `staging/` 或 `releases/` |
| ADS Console bootstrap、只读 live probe、一次性验收文件 | 经明确授权的直接 SCP | 只写新的、版本化的用户私有目录；传输后验证 owner、mode、大小和 SHA-256；不得覆盖运行中或已加载目录 |
| lifecycle/RPC 请求与响应 | owner-only Unix socket + SSH loopback forwarding | 不把 RPC payload 改走文件传输，也不开放非 loopback listener |
| M0 `ic-transfer` staging | 仅作历史证据，或目标环境再次明确要求时使用 | 不因该旧通道不可用而私自换通道；当前 `IC_Server` 已批准直接 SSH/SCP，因此新 M2 工作不依赖它 |
| 后续仿真输入/产物 | 尚未冻结 | M5/M6 前不得把临时 SCP 约定冒充 artifact/job 接口 |

直接 SCP 的批准不改变正式部署边界：包源码必须继续由 `DeploymentManager` 验证和发布。也不得将直接 SCP
理解为可覆盖 ADS 安装根、用户设计 workspace、现有 release、token、许可文件或未知远端对象。

## 3. 上传前检查

1. 从 `load_profile()` 或显式参数取得大小写精确的 target、remote user、remote root 和测试 workspace；不从
   历史文档复制 alias、地址或路径。
2. 使用 BatchMode、严格 host-key policy 和非交互认证；连接身份必须与预期 ADS 操作者一致。
3. 本地源必须是已知 regular file，不是 symlink/reparse point；不得包含 `.env`、token、私钥、许可证、缓存或
   未审查的生成物。
4. 目标必须位于明确的用户私有根下，且与 ADS 安装根、测试 workspace、runtime socket 和现有 immutable
   release 隔离。目标已存在时停止，不覆盖、不 chmod、不先删除。
5. 远端目录使用 0700，文件使用 0600；上传后回读类型、UID/owner、mode、大小和 SHA-256，与本地逐项比较。

## 4. 下载与清理

- 下载到新建的本地临时目录，先验证远端对象是预期 owner 的 regular file 且不是链接，再比较下载前后的
  SHA-256。未验证文件不得作为 fixture、输入或验收证据。
- 清理只能作用于本次明确创建、路径精确匹配且重新确认 ownership/type/entry set 的临时文件或目录。优先删除
  精确文件后用非递归 `rmdir` 删除空目录。
- 任一校验失败、身份不确定、出现未知 entry 或链接时 fail closed：保留现场，在 `PLAN.md` 记录路径和证据，
  不扩大删除范围，不换更强删除命令。
- 运行中 ADS 加载的目录、未知 staging、现有 release 和用户设计永不由通用传输清理逻辑自动删除。

## 5. 最小验收流程

对每个新环境至少完成一次非秘密 regular file 的上传/下载 round trip：

1. 确认目标目录尚不存在，再创建唯一用户私有目录；
2. 直接 SCP 上传并设定 0600；
3. 回读目标 owner/type/mode/size/SHA-256；
4. SCP 下载到新本地临时目录并再次比较 SHA-256；
5. 重新确认远端目录只含该文件，再删除精确文件和空目录；
6. 确认本地临时目录、远端 probe、listener、ControlPath 和 SSH 进程均无残留。

验收输出不得包含 token、私钥内容、完整 SSH config 或其他秘密。策略变更必须先更新本文件和 `PLAN.md`，
不能以临时命令绕过已冻结通道。
