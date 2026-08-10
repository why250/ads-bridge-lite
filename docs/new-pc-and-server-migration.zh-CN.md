# 新本地电脑与新 ADS 服务器迁移手册

> 更新日期：2026-08-08
>
> 目标：在不依赖旧电脑绝对路径、旧服务器账户或旧 token 的前提下，恢复 M0 证据基线并为
> M1-00 建立可验收的新环境。

## 1. 迁移原则

- 先冻结 Git 基线，再配置新机器；聊天记录、旧 runtime 目录和未提交工作区都不是交付物。
- 新环境使用新 SSH identity、新 host key 核验和新 bearer token；秘密信息不通过 Git 搬迁。
- 旧服务器保持只读参考，直到新环境通过验收；不要同时在两个环境修改同一设计。
- M0 runtime 是 disposable spike。迁移它只为复核证据，不把它注册为长期服务。
- ADS、PDK 和许可证使用组织批准、厂商授权的安装来源和许可方式。

## 2. 参考环境与兼容策略

下表记录的是 M0 已验证基线，不自动表示唯一支持版本。任何变化都需要重新跑对应 capability
probe，并把结果写入 `PLAN.md`。

| 层 | M0 参考基线 | 新环境要求 |
| --- | --- | --- |
| 本地操作系统 | Windows + PowerShell | 记录版本；需有 Git、Python、OpenSSH client |
| 本地 Python | 3.11、3.13 | 至少一个版本跑完 46 个 M0 测试；建议保留双版本矩阵 |
| SSH | `IC_Server_Local` alias | 使用新的、可辨识的 alias；BatchMode key auth 可用 |
| ADS | ADS 2025，PDE 610 | 优先匹配；不匹配时重新做版本/能力验证 |
| ADS bundled Python | 3.12.2 | 记录实际版本，确认 `keysight.ads.de` 可导入 |
| GUI | Linux 图形桌面，M0 为 `DISPLAY=:1` | X11 或 Wayland/XWayland 可用；不得依赖无 DISPLAY 的 SSH shell |
| GUI adapter | PySide2 + `_pde_app` fallback | M1-00 先验证 Qt；private API 必须 capability-gated |
| 网络 | ADS listener 远端 loopback + SSH tunnel | 继续只允许 loopback，不直接开放远端端口 |

## 3. 迁移变量清单

先复制 [`../config/migration-values.example.env`](../config/migration-values.example.env) 为本地、
不提交的 `config/migration-values.local.env`，填写并人工核对以下值：

| 变量 | 含义 | 是否秘密 |
| --- | --- | --- |
| `ADS_BRIDGE_CONFIG` | 可选的本地配置文件路径 | 可能敏感 |
| `ADS_BRIDGE_PROFILE` | 可选的大小写敏感 profile 名 | 否 |
| `ADS_BRIDGE_SSH_TARGET` | 新服务器的 SSH alias | 否 |
| `ADS_BRIDGE_REMOTE_USER` | 运行 ADS GUI 的远端用户 | 否 |
| `ADS_BRIDGE_JUMP_HOST` | 可选 SSH jump host alias | 否 |
| `ADS_BRIDGE_JUMP_USER` | 可选 jump host 用户 | 否 |
| `ADS_BRIDGE_REMOTE_ROOT` | 未来 bridge 的用户私有目录 | 否 |
| `ADS_BRIDGE_REMOTE_SOCKET` | 正式 lifecycle 使用的 ADS-local Unix socket | 否 |
| `ADS_BRIDGE_REMOTE_PORT` | 仅兼容旧 M0 的远端 loopback listener 端口 | 否 |
| `ADS_BRIDGE_LOCAL_PORT` | 本地 forwarding 端口 | 否 |
| `ADS_BRIDGE_REMOTE_TOKEN_FILE` | 新服务器 token 文件路径 | 路径否、内容是 |
| `ADS_INSTALL_ROOT` | ADS 2025 安装根目录 | 否 |
| `ADS_TEST_WORKSPACE` | 专用只读/测试 workspace | 可能敏感 |
| `ADS_HELP_REPO` | 新电脑 ADS Help MCP 仓库路径 | 否 |
| `VIRTUOSO_HELP_REPO` | 新电脑 Virtuoso Help MCP 仓库路径 | 否 |

M2-01 已将 bridge 相关变量实现为正式、无副作用的 profile loader。上表中的字段默认属于无后缀 profile；
命名 profile 必须给每个字段增加大小写精确的 `_<profile>` 后缀，并可用 `ADS_BRIDGE_PROFILE` 选择。例如
`IC_Server` 读取 `ADS_BRIDGE_SSH_TARGET_IC_Server`，不会回退到 `_IC_SERVER` 或无后缀值。新增的可选字段
`ADS_BRIDGE_JUMP_HOST`、`ADS_BRIDGE_JUMP_USER` 和 `ADS_BRIDGE_REMOTE_SOCKET` 分别承接 jump host 和当前
ADS-local Unix socket。M2 lifecycle 的 `start/status/stop` 要求 remote socket 与 local port；remote port 只为
旧 M0 TCP endpoint 保留。`ADS_HELP_REPO`、`VIRTUOSO_HELP_REPO` 仍只是 Help MCP 迁移盘点输入。

`config/migration-values.local.env` 不是默认发现文件名：调用 `load_profile(config_path=...)` 或设置
`ADS_BRIDGE_CONFIG` 才会读取它。自动发现依次检查显式路径、`ADS_BRIDGE_CONFIG`、从当前目录向上的相关
`.env` 和 `~/.ads-bridge/.env`；进程环境字段优先于文件字段，但解析不会修改 `os.environ`。Windows 的环境
变量名本身不区分大小写，命名 profile 的字段集应放在 `.env` 中，以保留后缀大小写语义。

## 4. 阶段 A：冻结旧环境

### A1. 审查工作区

```powershell
git status --short
git diff --check
git diff --stat
```

逐项确认哪些是 M0 最终成果、哪些是个人配置。特别检查 `.codex/config.toml`、`.env`、token、
私钥、许可证、日志和 runtime 输出。不要使用 `git add .` 跳过审查。

另外检查 Git 历史中是否已经跟踪 `__pycache__/` 或 `*.pyc`。`.gitignore` 只能阻止新的未跟踪
缓存，不能自动取消已有文件的跟踪；冻结提交前应审查并从版本控制基线移除这些生成物，然后重跑
测试，确认测试只产生被忽略的本地缓存。

### A2. 重跑本地验收

```powershell
py -3.11 -W error -m unittest discover -s tests/m0 -v
py -3.13 -W error -m unittest discover -s tests/m0 -v
```

如果某版本未安装，记录实际使用的版本和结果，不要把“未运行”写成通过。

### A3. 冻结 Git 基线

在人工确认 diff 后创建一个明确提交、推送到受控远端，并建议创建 annotated tag，例如
`m0-complete`。随后记录：

```powershell
git rev-parse HEAD
git status --short
git tag --points-at HEAD
```

迁移基线必须满足：工作区干净、没有被跟踪的 Python 缓存/秘密生成物、commit 可从新电脑获取、
tag 指向同一 commit。提交和推送属于仓库发布动作，应由有权限的维护者明确执行。

### A4. 保留旧环境

- 记录旧 ADS/服务器版本和只读证据位置。
- 不把旧 token 复制到备份包；新环境通过后再按组织流程撤销或删除。
- 不删除旧 runtime 或 workspace，直到新服务器验收完成并确认无需对照。

## 5. 阶段 B：准备新本地电脑

### B1. 安装基础工具

需要：

- Git；
- PowerShell 7（Windows 推荐）或能够等价执行命令的 shell；
- Python 3.11 和/或 3.13；
- OpenSSH client 与专用 SSH key；若需要 M2 ControlMaster，必须确认客户端实际支持 Unix socket multiplexing，
  不能只看 `ssh -G` 是否接受选项。Win32 OpenSSH 10.0p2 截至 2026-08-09 仍不支持，Windows 可显式选择
  Git for Windows 的 `usr/bin/ssh.exe` 或其他经过批准、实测可用的兼容客户端；
- Codex 及 ADS/Virtuoso Help MCP（继续进行研发时需要）。

记录每项的实际版本。不要假定新电脑与旧电脑的盘符、用户名或仓库父目录相同。

### B2. 获取冻结源码

```powershell
git clone <REPOSITORY_URL> ads-bridge-lite
Set-Location ads-bridge-lite
git checkout m0-complete
git rev-parse HEAD
git status --short
```

若最终标签采用其他名称，以交接记录为准。`HEAD` 必须与阶段 A 记录一致。

### B3. 验证本地代码

运行阶段 A2 的单元测试。预期基线为 46/46；失败时先比较 Python 版本和 Git commit，不要直接
修改测试来适配环境。

### B4. 配置 Help MCP

根据新电脑真实路径编辑 `.codex/config.toml`。可参考
[`../.codex/config.example.toml`](../.codex/config.example.toml)，但不要复制旧电脑的绝对路径。

分别验证：

- ADS 2025 Help MCP 能返回 `keysight.ads.de`、Addon、PySide2/Qt 或 hpeesofsim 相关文档；
- Virtuoso Help MCP 能正常查询 SKILL/Spectre，作为架构类比知识源；
- MCP 使用各自隔离的虚拟环境，不依赖 ads-bridge 仓库的 Python。

### B5. 配置 SSH alias

在新电脑的用户 SSH config 中创建新 alias，例如：

```sshconfig
Host ads-server-new
    HostName <SERVER_ADDRESS>
    User <ADS_USER>
    IdentityFile <PRIVATE_KEY_PATH>
    IdentitiesOnly yes
```

首次连接必须通过可信渠道核对 host key 指纹。随后验证非交互认证：

```powershell
ssh -o BatchMode=yes -o ConnectTimeout=15 ads-server-new "printf 'connected\n'"
```

不要在仓库脚本中继续硬编码这个 alias；M2 profile 会承接它。

### B6. 冻结文件传输通道

`IC_Server_Local` 是 M0 历史 alias，不应复制到新环境或在不可达时自动回退。当前环境使用大小写精确的
`IC_Server` profile，直接 SSH/SCP 已获维护者批准；正式 release 仍必须走 `DeploymentManager`，不得用 SCP
覆盖内容寻址部署目录。新环境在上传任何文件前必须阅读并执行
[M2 文件传输策略](m2-file-transfer-policy.zh-CN.md)中的 alias、完整性、权限、ownership、失败保留和精确清理门。

## 6. 阶段 C：准备新 ADS 服务器

### C1. 操作系统与账户

- 使用受支持的 64 位 Linux 和图形桌面；记录发行版、内核、SELinux/AppArmor 状态。
- 为 ADS 操作者创建独立普通用户，runtime/token 目录仅该用户可读写。
- 配置 SSH key authentication；确认 `id`、主目录和 umask 符合组织策略。
- 为 bridge 选择用户私有根目录，禁止以 `/`、共享 workspace 或 ADS 安装目录作为清理根。

### C2. ADS 2025 与许可证

通过 Keysight/组织批准的安装介质和许可证部署 ADS 2025，记录：

- ADS 安装根目录和具体 build/PDE 版本；
- `HPEESOF_DIR`、`PATH`、`ADS_LICENSE_FILE` 等由谁、在哪里配置；
- 官方 FlexNet/许可证服务的主机、端口、启动方式和负责人；
- 服务器重启后许可证服务与 ADS GUI 是否能恢复。

若使用 systemd 管理经授权的许可证服务，检查服务状态和日志；在 SELinux enforcing 环境中，
应修复正确的文件标签和服务策略，而不是关闭 SELinux。若厂商二进制报告缺少 LSB loader 或运行库，
优先安装发行版/厂商支持的兼容包，并用 `file`/`ldd` 确认实际依赖，不盲目复制旧服务器文件。

本手册不授权许可证绕过、二进制修改或来源不明的 license 文件。

### C3. 图形会话

- 从真实桌面会话启动 ADS，确认 X11 或 Wayland/XWayland 正常。
- 在 ADS 内部 Python Console 记录 `DISPLAY`、ADS bundled Python 和 Qt 版本。
- 从无 `DISPLAY` 的普通 SSH shell 启动失败不代表 bridge 代码失败；先区分 GUI 环境问题。

### C4. ADS Python 只读 capability probe

在新的 ADS Python Console 中仅执行以下只读检查：

```python
import os
import sys
from keysight.ads import de
from PySide2 import QtCore

try:
    import _pde_app
    private_dispatcher_available = bool(
        getattr(getattr(_pde_app, "ui", None), "execute_in_main_thread", None)
    )
except Exception:
    private_dispatcher_available = False

{
    "python": sys.version,
    "hpeesof_dir": os.environ.get("HPEESOF_DIR"),
    "display": os.environ.get("DISPLAY"),
    "is_pde_app": bool(de.is_pde_app()),
    "workspace_is_open": bool(de.workspace_is_open()),
    "qt_version": QtCore.qVersion(),
    "private_dispatcher_available": private_dispatcher_available,
}
```

预期 `is_pde_app=True`。`private_dispatcher_available=False` 不应通过不安全方式强行修复；它表示
private fallback 不可用，M1-00 应专注验证公开 Qt event-loop 路径或将 GUI capability 标为
unavailable。

### C5. 专用测试 workspace

- 创建或复制一个明确允许测试的 workspace，记录 owner、路径和恢复来源。
- M1-00 只做只读 probe；验证前后对关键设计文件计算摘要。
- 不把用户生产设计作为 dispatcher、timeout 或异常恢复测试目标。

### C6. 网络和凭据

- 选定无冲突的远端端口，listener 必须只绑定 `127.0.0.1`。
- 使用密码学安全随机源生成全新、至少 256 bit 的 bearer token，文件权限设为 `0600`。
- token 不进入 Git、shell history、进程参数、日志、截图或聊天记录。
- 防火墙不需要开放 bridge RPC 端口；访问路径是 SSH local forwarding。
- 新环境验证完成后，按组织流程撤销旧 token。

## 7. 阶段 D：新环境联合验收

| 编号 | 检查 | 通过标准 |
| --- | --- | --- |
| D-01 | Git 基线 | 新电脑 `HEAD` 与冻结 commit/tag 一致，工作区干净 |
| D-02 | 本地测试 | 至少一个支持的 Python 为 46/46；差异有明确记录 |
| D-03 | SSH | 新 alias 的 BatchMode 连接成功，host key 已核验 |
| D-04 | ADS/许可 | ADS GUI 正常启动，授权许可证可检出，重启恢复已验证 |
| D-05 | GUI/Python | `is_pde_app=True`，Python/Qt/安装根/DISPLAY 已记录 |
| D-06 | Help MCP | ADS 与 Virtuoso 两个知识源可在新电脑查询 |
| D-07 | 安全 | RPC 不暴露非 loopback；使用新 token；仓库秘密扫描无命中 |
| D-08 | 测试设计 | 专用 workspace 明确，基线摘要已保存 |
| D-09 | 计划接力 | `PLAN.md` 记录新环境并认领 M1-00 |

D-01 至 D-09 全部通过后，才能认为迁移完成。随后执行
[M0→M1 交接文档](m0-to-m1-handoff.zh-CN.md)中的 M1-00，而不是重新扩展 M0 HTTP listener。

## 8. 失败与回退

- 新服务器 ADS/许可/GUI 未就绪：停止 bridge 工作，先由相应管理员修复基础环境。
- Git 或测试基线不一致：回到冻结 commit/tag，不从聊天或旧 runtime 拼装源码。
- Qt/private capability 不同：记录版本和 probe 输出，M1-00 保持未勾选并 fail closed。
- 新 token 疑似泄露：立即停止 listener、轮换 token，并确认日志与 Git 历史没有秘密。
- 新环境未通过：旧环境保持只读参考；不得通过双环境同时修改设计来“绕过”问题。

回退和诊断都不得删除不具备明确 ownership 证明的目录、workspace 或仿真产物。
