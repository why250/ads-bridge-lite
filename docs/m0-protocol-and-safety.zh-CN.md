# M0 只读 RPC 协议与安全边界

> 状态：**M0 冻结**  
> 协议标识：`ads-bridge/1`  
> 适用范围：`PLAN.md` 的 M0-02 至 M0-08  
> 冻结日期：2026-08-07

本文定义 `ads-bridge-lite` 在 M0 阶段的最小互操作合同。M0 的目标不是提供通用 ADS
自动化接口，而是证明本地客户端能够经 SSH tunnel 到达**现有 ADS 2025 GUI 进程**，
在 GUI 主线程中完成四种只读查询，并得到有界、可判定的 JSON 响应。

本文中的“必须”“禁止”“应”是实现约束。M0 实现不得通过增加隐藏字段、动态函数名或
原生代码字符串来绕开本合同。破坏兼容性的变更必须修改协议标识，不能静默改变
`ads-bridge/1` 的语义。

## 1. 冻结结论

| 项目 | M0 决策 |
| --- | --- |
| 网络 | ADS 端仅绑定 IPv4 `127.0.0.1`，远程访问只经 SSH local forwarding |
| 应用认证 | 每次 server 实例使用至少 256 bit 随机 bearer token；所有 RPC 都必须认证 |
| 传输 | HTTP/1.1 单请求连接，唯一入口 `POST /rpc` |
| 编码 | UTF-8 JSON；不使用 XML-RPC、pickle、Python marshal 或对象句柄 |
| 协议 | 请求和响应都带 `protocol`、`request_id`、`operation` |
| 操作 | 只允许四个固定操作；全部风险级别为 `read` |
| 宿主执行 | 所有 `keysight.ads.de`、`keysight.ads.de.app`、AEL/UI 调用必须串行进入 GUI 主线程 |
| 原生脚本 | 禁止 `eval`、`exec`、动态 import、任意 Python、任意 AEL 和动态 `getattr` 调度 |
| 并发 | 最多一个 GUI 操作运行；有界等待队列；队列等待计入 deadline |
| deadline | 相对时间预算；过期不等于已经取消 GUI 主线程中的任务 |
| 数据 | 无文件上传、下载、streaming 或 artifact；响应只含 JSON 基本类型 |
| 写操作 | 禁止创建、修改、保存、关闭或删除 ADS 设计和数据 |

Keysight ADS 2025 Help MCP 确认了 `keysight.ads.de.is_pde_app()`、
`keysight.ads.de.app.current_window()`、`WindowType` 和 Python Addon 加载入口。服务器安装中的
官方示例 `$HPEESOF_DIR/de/python/app/examples/ex_xml_rpc_server.py` 进一步证明可以从 Addon
线程调用 `_pde_app.ui.execute_in_main_thread()`。该示例同时存在监听 `0.0.0.0`、无认证、
无返回值和无界线程等问题，因此这里只借用宿主主线程切换机制，不继承示例的网络协议。

## 2. 传输合同

### 2.1 ADS 端 listener

- bind host 必须是字面值 `127.0.0.1`；配置为 `0.0.0.0`、`::`、主机名或网卡地址时必须
  启动失败；
- 端口可由 M0 启动参数指定，但必须处于 `1024..65535`；端口选择不属于 RPC payload；
- 重复启动不得创建第二个 listener；
- server stop 后必须关闭监听 socket，并拒绝新请求；
- M0 不承诺 TLS，因为连接只在 loopback 和 SSH 加密通道内传输。

SSH tunnel 的两端都必须显式绑定 loopback，等价形式为：

```text
ssh -L 127.0.0.1:<local_port>:127.0.0.1:<remote_port> IC_Server_Local
```

不得使用 `-g`，也不得把本地转发端口绑定到 `0.0.0.0` 或 `::`。

### 2.2 HTTP 请求

唯一合法入口为：

```text
POST /rpc HTTP/1.1
Content-Type: application/json
Authorization: Bearer <ephemeral-token>
Content-Length: <bytes>
Connection: close
```

约束如下：

- 必须有有效 `Content-Length`；禁止 chunked transfer；
- `Content-Encoding` 必须为空；M0 不接受压缩请求；
- 一个 TCP 连接只处理一个 RPC，响应后关闭；
- 非 `POST` 方法返回 `405`；非 `/rpc` 路径返回 `404`；
- 非 `application/json` 返回 `415`；
- bearer token 使用常量时间比较，token 不得出现在 URL、请求 JSON、日志或错误消息中；
- 未认证请求只返回通用 `401 UNAUTHORIZED`，不返回 ADS 版本、PID、UID、workspace 或
  server instance identity。

传输失败可能没有 JSON 响应。客户端必须把 SSH、connect、socket read 和非法 HTTP 响应
归类为 transport error，不能伪装成 ADS domain error。

## 3. 请求 envelope

一个合法请求必须是 JSON object，并且只允许以下七个顶层字段：

```json
{
  "protocol": "ads-bridge/1",
  "request_id": "8ae65965-e735-4a22-b23e-9c62cd0b2201",
  "operation": "session.inspect",
  "risk": "read",
  "deadline_ms": 5000,
  "target": {
    "server_instance_id": "1995ab2a-17bb-4f25-903e-43505060876f"
  },
  "payload": {}
}
```

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| `protocol` | string | 必须精确等于 `ads-bridge/1` |
| `request_id` | string | 必须是小写或大写均可的标准 UUID 文本，最长 36 ASCII 字符 |
| `operation` | string | 必须是第 6 节白名单中的精确名称，区分大小写 |
| `risk` | string | M0 必须精确等于 `read`；server 仍以内部注册表为权威，不信任客户端标注 |
| `deadline_ms` | integer | 必须在 `100..30000`；不能是浮点数、字符串或布尔值 |
| `target` | object | 只能含可选的 `server_instance_id`；空 object 合法 |
| `payload` | object | 必须符合具体 operation 的 schema；未知字段一律拒绝 |

其他规则：

- 所有六个顶层字段都必须存在；`target` 和 `payload` 即使为空也不能省略；
- JSON duplicate key、`NaN`、`Infinity`、尾随数据和顶层 array 一律拒绝；
- `server_instance_id` 存在时必须匹配当前 server 实例，不匹配返回
  `TARGET_MISMATCH`，且操作不得入队；
- client 第一次可用空 `target` 调用 `health`，获得 instance ID 后，后续请求应携带它；
- `request_id` 是去重键，不是认证凭据；不得复用同一个 ID 表示不同请求。

## 4. 响应 envelope

只要 server 已经能够生成 JSON，响应必须使用下列统一结构：

```json
{
  "protocol": "ads-bridge/1",
  "request_id": "8ae65965-e735-4a22-b23e-9c62cd0b2201",
  "operation": "session.inspect",
  "ok": true,
  "status": "succeeded",
  "data": {},
  "error": null,
  "warnings": [],
  "meta": {
    "server_instance_id": "1995ab2a-17bb-4f25-903e-43505060876f",
    "bridge_version": "0.0.0+m0",
    "ads_version": "2025",
    "pid": 12345,
    "uid": 1001,
    "received_at": "2026-08-07T15:30:00.000+08:00",
    "completed_at": "2026-08-07T15:30:00.014+08:00",
    "timing_ms": {
      "queue": 2,
      "execution": 10,
      "total": 14
    },
    "execution_state": "completed",
    "replayed": false
  }
}
```

成功响应必须满足：

- `ok=true`、`status="succeeded"`；
- `data` 是 operation 定义的 object；
- `error=null`；
- `execution_state="completed"`。

失败响应必须满足：

- `ok=false`、`status="failed"`；
- `data=null`；
- `error` 是第 5 节结构；
- `request_id` 或 `operation` 无法从请求安全取得时可以为 `null`；
- 未认证响应的 `meta` 只能包含空 identity 和总耗时，不得泄漏宿主信息。

客户端判断业务成功时必须读取 `ok`，不能只检查 HTTP status。`warnings` 最多 16 条，
每条最长 1024 个 Unicode code point；warning 不改变 `ok`。

## 5. 错误 schema

错误 object 的固定结构为：

```json
{
  "layer": "dispatcher",
  "code": "DEADLINE_EXCEEDED",
  "message": "The request deadline expired after GUI execution started.",
  "retryable": false,
  "details": {
    "phase": "running"
  }
}
```

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| `layer` | enum | `transport`、`protocol`、`auth`、`policy`、`queue`、`dispatcher`、`ads`、`server` |
| `code` | string | 下表中的稳定机器码；客户端不得解析 `message` 做控制流 |
| `message` | string | 面向人的安全摘要，最长 2048 code point |
| `retryable` | boolean | 只表示使用**新请求**重试是否可能有意义，不代表可自动重试 |
| `details` | object | 只允许错误码定义的安全字段；不得含 traceback、token 或完整请求/响应 |

M0 必须支持以下错误码：

| HTTP | code | layer | execution_state | 语义 |
| --- | --- | --- | --- | --- |
| 400 | `INVALID_JSON` | protocol | `not_started` | JSON 无法严格解析 |
| 400 | `INVALID_REQUEST` | protocol | `not_started` | 字段、类型、duplicate key 或 operation payload 不合法 |
| 400 | `UNSUPPORTED_PROTOCOL` | protocol | `not_started` | `protocol` 不受支持 |
| 400 | `OPERATION_NOT_ALLOWED` | policy | `not_started` | operation 不在固定白名单 |
| 400 | `RISK_MISMATCH` | policy | `not_started` | `risk` 不是 `read` 或与注册表不符 |
| 400 | `DEADLINE_OUT_OF_RANGE` | protocol | `not_started` | deadline 不在允许范围 |
| 401 | `UNAUTHORIZED` | auth | `not_started` | token 缺失或不匹配；响应不得泄漏 identity |
| 409 | `TARGET_MISMATCH` | policy | `not_started` | 目标 server instance 已变化 |
| 409 | `REQUEST_IN_PROGRESS` | queue | `not_started` | 相同 request ID 的同一请求仍在运行 |
| 409 | `REQUEST_ID_CONFLICT` | protocol | `not_started` | 相同 request ID 对应不同规范化请求 |
| 408 | `DEADLINE_EXCEEDED` | queue/dispatcher | 见下文 | deadline 已耗尽 |
| 413 | `PAYLOAD_TOO_LARGE` | protocol | `not_started` | HTTP request body 超限 |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | protocol | `not_started` | Content-Type 不合法 |
| 429 | `QUEUE_FULL` | queue | `not_started` | 有界队列没有容量 |
| 503 | `DISPATCHER_UNAVAILABLE` | dispatcher | `not_started` | GUI main-thread dispatcher 不可用 |
| 503 | `NOT_PDE_APP` | ads | `not_started` | 当前宿主不是 ADS PDE GUI |
| 409 | `NO_ACTIVE_WORKSPACE` | ads | `completed` | 操作要求 active workspace，但当前没有 |
| 409 | `NO_ACTIVE_SCHEMATIC` | ads | `completed` | 当前窗口不是可读取 schematic |
| 500 | `ADS_API_ERROR` | ads | `completed` | 白名单 ADS API 抛出异常 |
| 500 | `RESPONSE_TOO_LARGE` | server | `completed` | 结构化结果超过响应上限 |
| 503 | `SERVER_SHUTTING_DOWN` | server | `not_started` | server 已进入停止流程 |
| 500 | `INTERNAL_ERROR` | server | `completed` 或 `completion_unknown` | 未分类 server 错误 |

`ADS_API_ERROR.details` 最多返回经过白名单过滤的 `exception_type` 和截断后的安全摘要。
完整 traceback 只进入受保护的 server 诊断日志，不能回传客户端。

## 6. M0 操作白名单

server 必须使用静态 operation registry 映射到四个已导入 handler。禁止按请求内容做
`import_module()`、`getattr()`、`eval()`、`exec()` 或 AEL 函数名拼接。

### 6.1 `health`

用途：确认连接到正确的 ADS GUI server 实例，并暴露最小健康状态。

- payload：必须是 `{}`；
- 默认 deadline：3000 ms；
- ADS/DE 查询必须通过 dispatcher；
- 即使某项探测失败也可以返回 `state="degraded"`，但 M0 gate 只有在
  `is_pde_app=true` 且 dispatcher 可用时才通过。

成功 data：

```json
{
  "state": "ready",
  "is_pde_app": true,
  "process": {
    "pid": 12345,
    "uid": 1001,
    "username": "userone"
  },
  "ads": {
    "version": "2025",
    "pde_version": "610"
  },
  "server": {
    "instance_id": "1995ab2a-17bb-4f25-903e-43505060876f",
    "started_at": "2026-08-07T15:25:00.000+08:00",
    "bind_host": "127.0.0.1",
    "bind_port": 48765
  },
  "workspace": {
    "name": "MyWorkspace1_wrk",
    "path": "/home/userone/MyWorkspace1_wrk"
  },
  "dispatcher": {
    "available": true,
    "backend": "_pde_app.ui.execute_in_main_thread",
    "private_api": true
  }
}
```

没有 active workspace 时 `workspace=null`，但 health 本身仍可成功。`health` 不执行
workspace 打开、窗口切换或任何恢复动作。

### 6.2 `capabilities`

用途：让客户端在调用前发现确实启用的能力和限制。

- payload：必须是 `{}`；
- 默认 deadline：3000 ms；
- 返回值必须来自 server 的静态注册表与实际探测，不能声明尚未验证的操作。

data 至少包含：

```json
{
  "protocols": ["ads-bridge/1"],
  "operations": [
    {"name": "health", "risk": "read"},
    {"name": "capabilities", "risk": "read"},
    {"name": "session.inspect", "risk": "read"},
    {"name": "schematic.inspect_active", "risk": "read"}
  ],
  "limits": {
    "max_request_bytes": 65536,
    "max_response_bytes": 524288,
    "min_deadline_ms": 100,
    "max_deadline_ms": 30000,
    "max_pending_requests": 8,
    "gui_concurrency": 1
  },
  "security": {
    "loopback_only": true,
    "bearer_token_required": true,
    "raw_python": false,
    "raw_ael": false,
    "write_operations": false
  },
  "dispatcher": {
    "available": true,
    "backend": "_pde_app.ui.execute_in_main_thread",
    "private_api": true
  }
}
```

### 6.3 `session.inspect`

用途：读取 active workspace 和当前 ADS window/design identity，不遍历完整设计。

- payload：必须是 `{}`；
- 默认 deadline：5000 ms；
- 当前没有 window 时返回 `current_window=null`，不是 server error；
- 当前没有 workspace 时 `workspace=null`，不是自动打开 workspace 的请求。

data 至少包含：

```json
{
  "is_pde_app": true,
  "workspace": {
    "name": "MyWorkspace1_wrk",
    "path": "/home/userone/MyWorkspace1_wrk"
  },
  "current_window": {
    "type_code": 1,
    "type_name": "SCHEMATIC_WINDOW",
    "lcv_name": "MyLibrary:BJT:schematic"
  }
}
```

`type_name` 必须使用 ADS `WindowType` 的稳定枚举名；无法映射的值表示为
`"UNKNOWN_<integer>"`。`lcv_name` 不可用时为 `null`，不得返回 Python/ADS 对象表示或
内存地址。

### 6.4 `schematic.inspect_active`

用途：读取当前 schematic 的 instance、net 和 parameter 有界摘要。

payload schema：

```json
{
  "max_items_per_section": 200,
  "include_parameter_values": true
}
```

- 两字段都必须存在；`max_items_per_section` 必须是 `1..500` 的 integer；
- `include_parameter_values` 必须是 boolean；
- 默认 deadline：15000 ms；
- 当前 window 不是 schematic 或无法得到 active design 时返回
  `NO_ACTIVE_SCHEMATIC`，不得自动切换窗口或打开设计；
- items 按稳定、区分大小写的名称顺序返回；达到上限后设置 truncated flag；
- 参数值只转换为有界字符串，不求值表达式、不修改 CDF/parameter、不调用 update；
- 不返回可跨请求使用的 object handle。

data schema：

```json
{
  "target": {
    "workspace_path": "/home/userone/MyWorkspace1_wrk",
    "library": "MyLibrary",
    "cell": "BJT",
    "view": "schematic",
    "lcv_name": "MyLibrary:BJT:schematic",
    "selection": "current_window"
  },
  "counts": {
    "instances": 12,
    "nets": 8,
    "parameters": 24
  },
  "instances": [
    {
      "name": "R1",
      "definition_lcv": "ads_rflib:R:schematic",
      "parameter_count": 2
    }
  ],
  "nets": [
    {
      "name": "net1",
      "pin_count": 2
    }
  ],
  "parameters": [
    {
      "owner_kind": "instance",
      "owner": "R1",
      "name": "R",
      "value": "50 Ohm"
    }
  ],
  "truncated": {
    "instances": false,
    "nets": false,
    "parameters": false
  }
}
```

`selection` 说明只读目标如何确定：当前 design window 为 schematic 时是
`current_window`；ADS Python Console 占据 current window、且会话中恰好只有一个已打开的
schematic window 时是 `only_open_schematic`。该兼容分支只枚举窗口，不切换 GUI、不打开设计；
零个或多个已打开 schematic 均返回 `NO_ACTIVE_SCHEMATIC`，避免猜测目标。

如果 ADS 2025 public API 无法提供示例中的非关键派生字段，字段值可以为 `null`，但字段
不能静默省略。`counts` 表示完整集合大小，数组表示受上限约束的摘要。

## 7. 精确资源上限

M0 实现必须采用以下硬上限；不得仅依赖客户端自律：

| 项目 | 上限 |
| --- | ---: |
| HTTP request line | 2048 bytes |
| HTTP headers total | 16384 bytes |
| request body | 65536 bytes |
| response body | 524288 bytes |
| JSON nesting | 12 levels |
| 单个输入 string | 16384 code point |
| deadline | 100..30000 ms |
| 同时运行的 GUI operation | 1 |
| dispatcher pending queue | 8 requests |
| active HTTP handlers | 8 |
| completed-response cache | 32 entries、300 秒，先达到者淘汰 |
| schematic 每 section items | 默认 200，最大 500 |
| error message | 2048 code point |
| warnings | 16 条，每条 1024 code point |

序列化结果超过 response 上限时，server 必须丢弃大结果并发送一个有界的
`RESPONSE_TOO_LARGE` envelope。不得截断 JSON 字节流，也不得悄悄返回不完整数组；
schematic 的正常有界截断只能通过 `truncated` 显式表达。

## 8. Deadline、队列和重复请求

### 8.1 deadline 语义

- deadline 从 server 完整接收 request body 后开始，使用 monotonic clock；
- authentication、schema validation、排队、GUI 执行和序列化都计入预算；
- server 不得把 deadline 静默扩大或截断；越界直接拒绝；
- 各 operation 的“默认 deadline”供客户端构造请求使用，因为 envelope 中
  `deadline_ms` 始终必填；
- client socket timeout 应大于 request deadline，为接收结构化 deadline 响应预留少量时间。

若 deadline 在入队前或 handler 尚未开始时耗尽，任务必须被移出队列，返回
`execution_state="not_started"`。若 GUI handler 已经开始，M0 没有安全的通用取消 API；
server 返回 `DEADLINE_EXCEEDED` 时必须使用 `execution_state="completion_unknown"`，并让
只读 handler 在宿主中自然结束。绝不能向整个 ADS 进程发送 signal，也不能声称任务已取消。

### 8.2 串行和 backpressure

- 所有触碰 ADS DE/UI/AEL 的 handler 进入同一个 FIFO dispatcher；
- 同一时刻最多一个 handler 在 GUI 主线程运行；
- 队列满时立即返回 `QUEUE_FULL`，不得创建无界线程或第二条旁路队列；
- `health` 不能跳过已在运行的 GUI handler 去直接调用 DE API；只允许不触碰 ADS API 的
  process/server 静态信息在 RPC thread 中读取。

### 8.3 request ID 去重

server 对规范化请求计算 fingerprint，并在有界 cache 中记录 request ID：

- 同一 ID、同一 fingerprint、仍在 queued/running：返回 `REQUEST_IN_PROGRESS`，不重复执行；
- 同一 ID、同一 fingerprint、已经完成：重放缓存的最终响应，并设置 `replayed=true`；
- 同一 ID、不同 fingerprint：返回 `REQUEST_ID_CONFLICT`；
- 已经开始但 client 端超时的 handler 继续运行，完成后把最终结果放入 cache；client 只能用
  **相同 request ID 和完全相同请求**查询/重放结果；
- client 不得对 `completion_unknown` 使用新 request ID 自动重试。

此规则是 M0-07 验证“client timeout 不造成重复执行”的协议基础。cache 过期后 server
不再承诺识别旧 ID，因此 M0 client 的自动重试默认关闭。

## 9. 安全与无副作用边界

### 9.1 认证与身份

- token 必须由密码学安全随机源生成，熵不少于 256 bit；
- token 生命周期不超过当前 server instance；restart 后必须失效；
- M0 live spike 可以用一次性人工安全交接 token；正式 state/token 分发属于 M2；
- token 不得作为 CLI 参数暴露在进程列表中，也不得写入设计 workspace；
- client 在 bootstrap health 后必须核对 PID、UID、用户名、ADS version、workspace 和
  `server_instance_id`，避免 tunnel 连到错误或 stale 实例；
- loopback 不是多用户认证边界，bearer token 不能省略。

### 9.2 固定拒绝项

M0 server 中不得存在以下可达能力：

- 任意 Python source、module、callable 或表达式执行；
- 任意 AEL source 或函数名调用；
- shell command、subprocess、文件上传下载或任意路径读取；
- 打开、创建、修改、保存、关闭、删除 workspace/library/cell/view/design；
- 修改 instance、net、pin、parameter、selection、zoom 或当前窗口；
- 启动 netlist、simulation、DDS、Momentum 或其他 job；
- 反射式对象遍历和跨请求 ADS/Python object handle。

server stop/restart 是 ADS Console/Addon lifecycle 行为，不是 M0 RPC operation。

### 9.3 日志与敏感信息

M0 日志只记录：时间、request ID、operation、HTTP status、error code、queue/execution/total
耗时、response size 和 server instance 的短标识。默认禁止记录：

- Authorization header 或 token；
- 完整 request payload、response data 或 traceback；
- PDK 私有内容、license 信息和 parameter values；
- 超出诊断必要范围的 workspace/design 文件内容。

## 10. 实现不变量

后续 M0-02/M0-03 实现必须满足：

1. operation registry 是固定 dict，不接受动态注册的 RPC 方法；
2. HTTP parser 在读取 body 前先验证 Content-Length 上限；
3. JSON parser 拒绝 duplicate key 和非标准数字；
4. auth 和 schema validation 在 dispatcher 入队前完成；
5. `MainThreadDispatcher` 是 `_pde_app.ui.execute_in_main_thread()` 的唯一引用点；
6. ADS API 对象只在 GUI handler 内使用，并在返回前转换为 JSON basic types；
7. RPC thread 不持有可变 ADS object，也不直接调用 `keysight.ads.de`/AEL/UI；
8. shutdown 先拒绝新请求，再清空未开始任务，等待有限时间并关闭 listener；
9. 不对运行中的 ADS GUI handler 做强制线程终止或进程 signal；
10. server 异常不得导致 ADS GUI 退出。

## 11. M0-01 验收矩阵

| 要求 | 本文位置 | 结果 |
| --- | --- | --- |
| 定义 `health` | 6.1 | 已定义 |
| 定义 `capabilities` | 6.2 | 已定义 |
| 定义 `session.inspect` | 6.3 | 已定义 |
| 定义 `schematic.inspect_active` | 6.4 | 已定义 |
| 操作白名单和 read-only 边界 | 1、6、9 | 已定义 |
| 请求/响应 envelope | 3、4 | 已定义 |
| 错误 schema 和稳定机器码 | 5 | 已定义 |
| request/response payload 上限 | 7 | 已定义 |
| deadline、队列和重复请求语义 | 8 | 已定义 |
| loopback、SSH、token 和日志安全 | 2、9 | 已定义 |
| GUI main-thread 隔离约束 | 1、8、10 | 已定义 |

## 12. M0 不冻结的内容

下列内容明确留给后续阶段，不能被误解为 `ads-bridge/1` 已承诺：

- Addon 的最终安装目录、打包形式和自动启动方式；
- profile/state/scratch 的正式磁盘布局与 token 自动分发；
- production CLI 和 Python API 名称；
- write、raw AEL/Python、artifact、job、streaming、cancel 和 simulation；
- `_pde_app` 的长期兼容性以及 Qt queued signal 降级实现；
- 团队服务、多租户授权、TLS 或非 SSH 网络部署。

这些内容不能在 M0 中以私有/隐藏 RPC 形式提前加入。需要调整本合同的实现事实时，应在
`PLAN.md` 的决策记录和 M0 工作记录中留下证据。
