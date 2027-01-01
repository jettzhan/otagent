# otagent 使用指南

这是一份“看完就能用”的通俗版文档：先讲概念，再按任务给命令，最后列常见坑。
完整契约（每个字段、每个错误码的硬性定义）见 [CLI 规范 v1](cli-spec.md)；机器可读定义用 `otagent schema`。

---

## 1. 先理解四个词

一条命令长这样：

```
otagent <协议> <动词> [连接参数] <选择器>... [选项]
```

| 词 | 含义 | 例子 |
|---|---|---|
| **协议** | 和什么设备说话 | `modbus`、`opcua`、`bacnet`、`s7` |
| **动词** | 做什么 | `read`、`write`、`probe`、`browse`、`discover`、`watch`、`call` |
| **选择器** | 读/写哪个点 | `hr:0`、`"ns=2;s=Temp"`、`analog-input:1/present-value`、`DB1.DBD0` |
| **连接参数** | 设备在哪 | `--host 10.0.0.5`、`--endpoint opc.tcp://...`、`--device 100` |

同一个动词在四个协议里含义一样、输出结构一样；**不同的只有两处**：怎么连设备（连接参数）和怎么写点位（选择器）。

各协议选择器一览：

| 协议 | 选择器写法 | 例子 |
|---|---|---|
| Modbus | `区域:地址`，**0-based 地址** | `hr:0`、`coil:3`、`di:5`、`ir:2` |
| OPC UA | NodeId 字符串（shell 里通常加引号） | `"ns=2;s=Temp"`、`i=2258` |
| BACnet | `对象类型:实例/属性`（小写连字符） | `analog-input:1/present-value` |
| S7 | S7 绝对地址 | `DB1.DBD0`、`DB1.DBW4`、`DB1.DBX0.0`、`M0.0` |

四个区域对应的 Modbus 功能码是自动选的，不用记：`coil`=FC01、`di`=FC02、`hr`=FC03、`ir`=FC04。

---

## 2. 安装与自检

```bash
# 从源码安装（Python 3.11+）
pip install -e ".[dev]"

# 确认安装
otagent version
otagent --help

# 看某个命令的机器可读说明
otagent schema modbus.read
```

`--help` 是给人看的；`otagent schema` 是给程序和 AI 看的（参数、默认值、示例、错误码都在里面）。

---

## 3. 五分钟上手

### 3.1 读一个点

```bash
# Modbus：读 unit 1 的保持寄存器 0
otagent modbus read --host 10.0.0.5 --unit 1 hr:0

# OPC UA：读一个节点
otagent opcua read --endpoint opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"

# BACnet：device 100 的 analog-input 1 的 present-value
otagent bacnet read --host 10.0.0.20 --device 100 analog-input:1/present-value

# S7：DB1 中偏移 0 的双字，按 float32 解释
otagent s7 read --host 10.0.0.30 --rack 0 --slot 1 DB1.DBD0 --type f32
```

在终端里默认输出文本：

```text
target   modbus://10.0.0.5:502?unit=1
SELECTOR  TYPE  VALUE
hr:0      u16   230
```

### 3.2 写一个点（三步走）

**第一步：直接写会被拒绝**（这是设计好的）

```bash
$ otagent modbus write --host 10.0.0.5 hr:10 --value 25.5 --type f32
error: WRITE_NOT_ALLOWED — write requires --allow-write
hint: re-run with --allow-write: otagent modbus write --host 10.0.0.5 hr:10 --value 25.5 --type f32 --allow-write
# 退出码 3
```

**第二步：先预演**（不联网、不发包、不需要许可）

```bash
$ otagent modbus write --host 10.0.0.5 --dry-run hr:10 --value 25.5 --type f32
target   modbus://10.0.0.5:502?unit=1
SELECTOR  TYPE  VALUE  STATUS
hr:10     f32   25.5   dry-run 41cc0000
```

**第三步：确认无误再真写**，可加 `--verify` 写后回读校验

```bash
otagent modbus write --host 10.0.0.5 hr:10 --value 25.5 --type f32 --allow-write --verify
```

```text
target   modbus://10.0.0.5:502?unit=1
SELECTOR  TYPE  VALUE  STATUS
hr:10     f32   25.5   accepted verified
```

---

## 4. 四种协议速查

### 4.1 Modbus（TCP）

| 项 | 写法 |
|---|---|
| 连接 | `--host` / `-H` 必填；`--port` / `-p` 默认 502；`--unit` / `-U` 默认 1 |
| 选择器 | `coil:0`、`di:0`、`hr:0`、`ir:0`，地址为 **0-based PDU 地址** |
| 默认类型 | `coil`/`di` → `bool`；`hr`/`ir` → `u16` |
| 字节序 | `--layout abcd\|cdab\|badc\|dcba`，或 `--byte-order` / `--word-order` |
| 写 | `coil` 用布尔值；`hr` 必须指定 `--type`；`di`/`ir` 只读，不能写 |

```bash
# 读 2 个 u16
otagent modbus read --host 10.0.0.5 hr:0 --count 2 --type u16

# 读一个 f32，设备是 CDAB 字序
otagent modbus -H 10.0.0.5 hr:0 -t f32 --layout cdab

# 读线圈（布尔）
otagent modbus -H 10.0.0.5 coil:0 --count 4

# 写线圈
otagent modbus write -H 10.0.0.5 coil:5 --value true --allow-write --verify
```

小提示：读太多寄存器时 otagent 会自动拆成多个合法请求再拼回来，不需要你管 125 个寄存器上限；**写超限会直接拒绝**，不会偷偷拆。

### 4.2 OPC UA

| 项 | 写法 |
|---|---|
| 连接 | `--endpoint` / `-u` 必填，如 `opc.tcp://10.0.0.5:4840`；`--security` 默认 `none`；可选 `--username` + `--password-file` / `--password-stdin` |
| 选择器 | NodeId，如 `"ns=2;s=Temp"`、`i=2258` |
| 类型 | 服务端自带，不需要也不能给 `--type` / `--count` |

```bash
# 读多个节点
otagent opcua read -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp" "ns=2;s=Humidity"

# 浏览节点（默认从 Objects 文件夹 i=85 开始）
otagent opcua browse -u opc.tcp://10.0.0.5:4840 --depth 1 --limit 50

# 写多个节点：selector 与 --value 按顺序一一配对
otagent opcua write -u opc.tcp://10.0.0.5:4840 --allow-write \
  "ns=2;s=Setpoint" "ns=2;s=Enabled" --value 42.5 --value true --verify

# 调用方法：--arg 是 {"type":"OPC UA 类型名","value":值}
otagent opcua call -u opc.tcp://10.0.0.5:4840 --allow-write \
  --object "ns=2;i=1001" --method "ns=2;i=1002" \
  --arg '{"type":"Int32","value":2}' --arg '{"type":"Int32","value":3}'
```

说明：当前实现支持 `--security none`（含匿名、用户名密码）；需要证书的安全策略会返回 `UNSUPPORTED`。

### 4.3 BACnet/IP

| 项 | 写法 |
|---|---|
| 连接 | `--host` / `-H` 和 `--device` / `-D` 必填；`--port` / `-p` 默认 47808 |
| 选择器 | `对象类型:实例/属性`，全小写连字符：`analog-input:1/present-value`、`device:100/object-name` |
| 类型 | 属性自带，不需要 `--type` / `--count` |
| 写 | 需要 `--allow-write`；可选 `--priority 1..16` |

```bash
# 同对象读多个属性
otagent bacnet read -H 10.0.0.20 -D 100 \
  analog-input:1/present-value analog-input:1/units

# 浏览设备上有哪些对象
otagent bacnet browse -H 10.0.0.20 -D 100 --filter temp

# 写模拟量输出，带优先级
otagent bacnet write -H 10.0.0.20 -D 100 --allow-write \
  analog-output:1/present-value --value 42.5 --priority 8 --verify

# 发现设备（范围必须显式指定）
otagent bacnet discover --broadcast 10.0.0.255 --timeout 3s
```

### 4.4 S7

| 项 | 写法 |
|---|---|
| 连接 | `--host` / `-H` 必填；`--port` / `-p` 默认 102；`--rack` / `-r` 默认 0；`--slot` / `-s` 默认 1 |
| 选择器 | `DB1.DBX0.0`（位）、`DB1.DBB2`（字节）、`DB1.DBW4`（字）、`DB1.DBD0`（双字）、`M0.0`、`MB0`、`MW10`、`MD0`、`I0.0`、`Q0.0` |
| 默认类型 | 位→`bool`，`B`→`u8`，`W`→`u16`，`D`→`u32` |
| 覆盖类型 | 同宽度替换：`DBD` 可选 `i32` / `f32`；`DBW` 可选 `i16`；`DBB` 可选 `i8` |

```bash
# 读 int32 / float32 / int16 / 字符串
otagent s7 read -H 10.0.0.30 DB1.DBD0 -t i32
otagent s7 read -H 10.0.0.30 DB1.DBD4 -t f32
otagent s7 read -H 10.0.0.30 DB1.DBW8 -t i16
otagent s7 read -H 10.0.0.30 DB1.DBB27 -t string -n 3

# 读位
otagent s7 read -H 10.0.0.30 DB1.DBX24.0
otagent s7 read -H 10.0.0.30 I0.0 Q0.2

# 写并校验
otagent s7 write -H 10.0.0.30 --allow-write DB1.DBD4 --value 42.5 -t f32 --verify

# 探活（返回 CPU 型号、订货号、序列号等）
otagent s7 probe -H 10.0.0.30
```

注意：类型宽度必须和地址记号匹配；比如 `DB1.DBW0 -t f32` 会直接报 `INVALID_ARGUMENT`。

---

## 5. 常用任务

### 5.1 一次读多个点

选择器按顺序写，结果按同样顺序返回：

```bash
otagent modbus -H 10.0.0.5 hr:0 ir:2 coil:0
```

### 5.2 不同类型的点一起读：`--input`

命令行上的 `--type` / `--count` 对本次所有点都一样；要混合就用 JSON 文件（或 `--input -` 从 stdin 读）：

```json
[
  {"selector": "hr:0", "type": "f32"},
  {"selector": "hr:2", "type": "u16", "count": 3},
  {"selector": "coil:0", "count": 4}
]
```

```bash
otagent modbus -H 10.0.0.5 --input points.json
```

写入也可以用 `--input`，每项带自己的 `value`：

```json
[
  {"selector": "hr:0", "type": "f32", "value": 25.5},
  {"selector": "coil:0", "value": true}
]
```

```bash
otagent modbus -H 10.0.0.5 --allow-write --input writes.json --verify
```

`--input` 不能和位置选择器、`--value`、`--type`、`--count`、字节序选项混用；混用会报 `INVALID_ARGUMENT`。

### 5.3 先确认设备活着：`probe`

```bash
otagent modbus probe -H 10.0.0.5
otagent opcua probe -u opc.tcp://10.0.0.5:4840
otagent bacnet probe -H 10.0.0.20 -D 100
otagent s7 probe -H 10.0.0.30
```

返回是否可达、延迟、设备身份（厂商/型号/固件/序列号，取不到为 `null`）。

### 5.4 不知道点位叫什么：`browse`

```bash
otagent opcua browse -u opc.tcp://10.0.0.5:4840 --node "ns=2;s=Line1" --depth 2
otagent bacnet browse -H 10.0.0.20 -D 100 --filter temp --limit 50
otagent s7 browse -H 10.0.0.30 --kind db
```

分页是显式 `--limit` + `--offset`；结果里 `truncated: true` 时用 `next_offset` 继续翻。

### 5.5 在网段里找设备：`discover`

```bash
# BACnet Who-Is：必须给广播地址或本机地址
otagent bacnet discover --broadcast 10.0.0.255 --timeout 3s

# Modbus：必须给 unit 范围，不会默认全网扫
otagent modbus discover -H 10.0.0.5 --units 1-16

# OPC UA：列出端点、安全策略、令牌类型
otagent opcua discover -u opc.tcp://10.0.0.5:4840
```

### 5.6 连续看一段时间：`watch`

必须给 `--count` 或 `--duration` 至少一个，避免无限跑：

```bash
# 每 1s 采一次，共 5 次；NDJSON，一行一个采样
otagent modbus watch -H 10.0.0.5 hr:0 --interval 1s --count 5 --format ndjson

# OPC UA 用订阅，值变化时推送；持续 10 秒
otagent opcua watch -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp" --duration 10s --format ndjson
```

结束时会多一行 `"final": true` 和 `summary`（样本数、变化数、实际时长）。`watch` 不支持 `--format json`，也不接受 `--verify` / `--dry-run`。

---

## 6. 写入的安全规则（记住这几条就够）

1. **默认只读**：所有读取类动词都不可能改设备。
2. **写必须显式授权**：`write` / `call` 少 `--allow-write` 就在联网前报 `WRITE_NOT_ALLOWED`（退出码 3），`hint` 会给出补全后的命令。
3. **`--allow-write` 没有短选项**，也不会从其他参数推断出来。
4. **先预演**：`--dry-run` 不联网、不需要许可，输出要发送的十六进制值。
5. **写后可校验**：`--verify` 回读并比较，结果写入 `verified` 和 `readback`。
6. **写不重试、不拆分**：超过单次协议上限直接报错；`--retries` 用在写命令是非法的。
7. **部分失败要看清**：批量写里每个条目有 `accepted`：
   - `true`：设备已接受
   - `false`：设备拒绝（带 `error`）
   - `null`：连接中断，结果不确定（**不是失败也不是成功**）
   只要不是全部 `true`，整体 `ok: false`、退出码 4。

---

## 7. 快捷写法（工程师省事，输出不变）

规范长命令永远可用；下面是纯语法糖，解析后归一化成同一条规范命令，**输出、错误、退出码完全一致**。

```bash
# 省略 read（只对 read 生效，写永远不会被推断）
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2 -t u16

# @<profile> 是 --target <profile> 的位置简写
otagent @plc1 hr:0 -n 2 -t u16
otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write
otagent @plc1 probe
```

常用短选项：

| 短选项 | 长选项 | 适用 |
|---|---|---|
| `-H` | `--host` | modbus / bacnet / s7 |
| `-p` | `--port` | 全部 |
| `-U` | `--unit` | modbus |
| `-u` | `--endpoint` | opcua |
| `-D` | `--device` | bacnet |
| `-r` / `-s` | `--rack` / `--slot` | s7 |
| `-t` | `--type` | modbus / s7 |
| `-n` | `--count` | read |
| `-T` | `--timeout` | 全局 |
| `-o` | `--format` | 全局 |
| `-i` | `--input` | 全局 |
| `-d` | `--debug` | 全局 |
| 无 | `--allow-write` / `--dry-run` / `--verify` / `--target` | 故意不设短选项 |

---

## 8. 命名目标（Profiles）：把连接参数存起来

写进 `~/.config/otagent/config.toml`（或用 `OTAGENT_CONFIG` 指定别的文件）：

```toml
[targets.plc1]
protocol = "modbus"
host = "10.0.0.5"
unit = 1

[targets.line1-ua]
protocol = "opcua"
endpoint = "opc.tcp://10.0.0.5:4840"
username = "operator"
password_file = "/run/secrets/ua.pass"

[targets.ahu-1]
protocol = "bacnet"
host = "10.0.0.20"
device = 100

[targets.s7-line1]
protocol = "s7"
host = "10.0.0.30"
rack = 0
slot = 1
```

```bash
otagent modbus read --target plc1 hr:0 --count 2 --type u16
otagent @plc1 hr:0 -n 2 -t u16
otagent @plc1 --host 10.0.0.6 hr:0     # 临时覆盖单个连接参数
```

规则：

- 优先级：**命令行显式选项 > `--target`（目标名或 URI）> 协议默认值**。
- 目标里的 `protocol` 必须和命令的协议一致，否则 `INVALID_ARGUMENT`。
- 目标名不存在报 `INPUT_ERROR`，`hint` 会列出可用目标。
- 配置文件不允许明文 `password`；用 `password_file`，或 `--password-stdin`，或环境变量 `OTAGENT_PASSWORD`（优先级：stdin > file > 环境变量）。
- `--target` 也可以直接写规范 URI，例如 `--target "modbus://10.0.0.5:502?unit=1"`。

---

## 9. 输出、错误与退出码

### 9.1 文本还是 JSON？

`--format auto`（默认）：终端里是文本，管道/脚本里是 JSON。
**脚本和 AI 一定要显式写 `--format json`**（`watch` 用 `ndjson`），不要依赖终端探测。

```bash
otagent modbus -H 10.0.0.5 hr:0 --format json
```

```json
{
  "ok": true,
  "data": {
    "target": "modbus://10.0.0.5:502?unit=1",
    "points": [
      {"selector": "hr:0", "type": "u16", "value": 230, "quality": "good",
       "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": null}
    ]
  },
  "error": null,
  "meta": {"schema_version": 1, "command": "modbus.read", "version": "0.1.0", "duration_ms": 12}
}
```

无论成功、失败还是部分失败，顶层都是这四个键：`ok`、`data`、`error`、`meta`。

- `ok` 只有在**全部成功**时是 `true`；部分失败也是 `false`，但已成功的数据还在 `data` 里。
- `error` 是对象：`code`（稳定错误码）、`message`（一句话）、`hint`（怎么修）、`retryable`（读操作值不值得重试）、`details`（协议原生错误，如 Modbus 异常码、OPC UA 状态码）。
- 每个点有 `quality`：`good` / `uncertain` / `bad`；`bad` 的点带自己的 `error`。

### 9.2 退出码

| 退出码 | 含义 | 怎么办 |
|---|---|---|
| 0 | 全部成功 | — |
| 1 | 运行期失败 | 看 `error.code` |
| 2 | 用法/输入错误（含 `UNSUPPORTED`） | 看 `hint` 改命令 |
| 3 | 被只读策略拒绝 `WRITE_NOT_ALLOWED` | 确认命令后加 `--allow-write` |
| 4 | 部分成功 `PARTIAL_FAILURE` | 看 `data` 里逐项结果 |
| 130 | 被 Ctrl-C 中断 | — |

### 9.3 常见错误码一表看懂

| `code` | 通俗解释 | 下一步 |
|---|---|---|
| `INVALID_ARGUMENT` | 参数或选择器写错、互斥选项同时用了 | 看 `hint`，对照第 4 节语法 |
| `INPUT_ERROR` | `--input` / 配置文件读不了或格式不对 | 检查 JSON / TOML |
| `UNSUPPORTED` | 协议不支持，或该选项对协议无意义（如 OPC UA 上加 `--type`） | 看 `schema` 里该命令支持的参数 |
| `WRITE_NOT_ALLOWED` | 写操作没带 `--allow-write` | 确认目标后按 hint 补上 |
| `PARTIAL_FAILURE` | 一部分点成功、一部分失败 | 看 `data.points[]` 或 `data.writes[]` |
| `CONNECTION_FAILED` | 连不上（IP/端口/防火墙/设备离线） | 先 `probe`，检查网络 |
| `AUTH_FAILED` | 用户名密码/安全策略不对 | 检查凭据来源 |
| `TIMEOUT` | 超时 | 加大 `--timeout` 或检查网络 |
| `PROTOCOL_ERROR` | 返回帧不对、解码失败、非有限浮点等 | 看 `details`，必要时提 issue |
| `DEVICE_ERROR` | 设备明确拒绝（Modbus 异常、BACnet 错误、S7 返回码、OPC UA Bad） | 看 `details` 里的原生码 |
| `NOT_FOUND` | 节点/对象/属性不存在 | 用 `browse` 找正确点位 |
| `INTERNAL` | 程序自身 bug | 带命令和 `--debug` 输出反馈 |

排查口诀：**连不上先 `probe`，不知道点位先 `browse`，写之前先 `--dry-run`，结果不对先看 `details`。**

---

## 10. 给 AI / 脚本 / Claude Code 用

### 10.1 三个接口，一套契约

1. **CLI + `--format json`**：适合脚本、CI、任何能执行命令的 agent。
2. **`otagent schema`**：机器可读命令目录。AI 不需要读文档，读它就知道参数、默认值、选择器正则、返回结构、错误码、示例。
3. **`otagent mcp`**：内置 MCP Server（stdio）。Claude Code 等 MCP 客户端直接把它当工具用。

### 10.2 接入 Claude Code

在 MCP 配置里加一项（只读用默认参数；需要写再加 `--allow-write`）：

```json
{
  "mcpServers": {
    "otagent": {
      "command": "otagent",
      "args": ["mcp", "--allow-write"]
    }
  }
}
```

然后直接用自然语言提问，例如：

> 帮我查一下 127.0.0.1 的 Modbus 保持寄存器 1 的值，用 float32 解析。

> 读一下 S7 的 DB1.DBD4（f32）和 BACnet 设备 1234 的 analog-input:0/present-value，再把 OPC UA 的 ns=3;i=1005 写成 12 并回读确认，最后汇总成表。

Claude Code 会自动选择 `mcp__otagent__modbus_read` / `s7_read` / `bacnet_read` / `opcua_read` / `opcua_write`，自己组装 `host`、`selectors`、`type`、`verify` 等参数，收到统一 JSON 信封后再判断成功/失败、汇总结果。
实测记录与动图见 [docs/demo/claude-code-mcp.md](demo/claude-code-mcp.md) 和 `docs/demo/claude-code-mcp.gif`。

MCP 要点：

- 工具名 `<protocol>_<verb>`，如 `modbus_read`、`opcua_write`、`s7_probe`。
- 默认只注册只读工具（14 个）；加 `--allow-write` 或 `OTAGENT_MCP_ALLOW_WRITE=1` 才出现写工具（共 18 个，含 `opcua_call`）。
- `--protocols modbus,opcua` 可以只暴露部分协议，减少模型上下文占用。
- `watch` 是流式命令，不作为阻塞工具暴露在 MCP 里。
- 每个工具调用都是**一次性连接**：连上 → 操作 → 关闭，不复用长连接。

### 10.3 输出约定（写脚本时）

- stdout 只有结果；日志和诊断只会在 `--debug` 时进 stderr。
- `--format json` 时，连用法错误也是一个合法 JSON 信封。
- 数值约定：布尔是 `true/false`；超出 JS 安全范围的 64 位整数输出为字符串；`NaN/Inf` 不会出现在 JSON 里（值置 `null`、`quality: "bad"`、`error.code: "PROTOCOL_ERROR"`）。
- 时间一律 UTC ISO 8601 带毫秒，以 `Z` 结尾。

---

## 11. Tab 补全

```bash
# 当前会话试用
eval "$(otagent completion bash)"
source <(otagent completion zsh)
otagent completion fish | source

# 持久安装（写入该 shell 的标准补全目录，幂等）
otagent completion install --shell auto
```

补全内容：协议、动词、当前命令的合法选项与枚举值、profile 名、各协议选择器前缀（`hr:`、`coil:`、`analog-input:`、`DB`、`M`…），以及你用过的点位的**历史缓存**（按 target 隔离，存于 `~/.cache/otagent/complete/`）。

说明：当前参考实现提供静态层 + 历史层补全；规范里规划的“设备实时补全”（开启后按 Tab 去浏览设备节点）尚未实现，默认也永远不会联网。

---

## 12. 常见坑（真实踩过的）

1. **Modbus 地址基准**
   - otagent 的 `hr:0` 是 **PDU 0-based 地址**，不做 40001/4x 自动换算。
   - 数据手册写 `40001` → 用 `hr:0`；写 `40010` → 用 `hr:9`。
   - 有些模拟器（例如 NexIoT-Simulator）线侧地址从 1 开始：它的第一个保持寄存器用 `hr:1` 读，读 `hr:0` 会得到 Modbus 异常 2（`ILLEGAL_DATA_ADDRESS`）。

2. **OPC UA 连接用 `-u/--endpoint`，不是 `-H`**
   - 地址是完整 URL，如 `opc.tcp://127.0.0.1:53530` 或 `opc.tcp://host:4840/OPCUA/SimulationServer`。
   - 具体路径取决于服务端；先用 `probe` 或 `discover` 确认。

3. **BACnet 忘记 `--device`**
   - 读写/浏览/探活都需要 `--device <instance>`；不写会报 `INVALID_ARGUMENT`。
   - 对象类型和属性名是小写连字符：`analog-input:0/present-value`，不是 `AnalogInput:0/PresentValue`。

4. **S7 类型宽度不匹配**
   - `DB1.DBD0` 是 4 字节：`-t i32` 或 `-t f32` 都行，`-t i16` 会报 `INVALID_ARGUMENT`。
   - `DB1.DBX0.0` 只能 `bool`；`M0.4` 是位；`M4` 不是合法记号（要写 `MD4` 才是 4 字节）。

5. **写多个点时 `--value` 按顺序配对**
   - 第 1 个 `--value` 配第 1 个 selector，第 2 个配第 2 个；数量不一致直接报 `INVALID_ARGUMENT`。
   - 值能按 JSON 解析就按 JSON 类型（数字、`true/false`、数组、带引号字符串），否则当字符串。

6. **OPC UA / BACnet 不要加 `--type` / `--count`**
   - 它们的类型由服务端/属性决定；加了会报 `UNSUPPORTED`。

7. **`--format auto` 因终端而异**
   - 在终端里看到的是文本表格，重定向到文件变 JSON。脚本、AI 一律显式 `--format json` / `--format ndjson`。

8. **写成功了但马上又变回去了？**
   - 先看是不是模拟器：NexIoT-Simulator 有 1s 同步循环，会把外部写入覆盖回 Registry 值；otagent 的 `--verify` 是写后立即回读，能证明“写进去了”，但之后被模拟器覆盖需查模拟器自身逻辑。真实 PLC 上请结合 `--verify` 与设备侧日志判断。

9. **`--timeout` 与 `watch`**
   - `--timeout` 默认 5s，是整条命令的总超时（连接 + 请求）；慢设备可调大，如 `--timeout 15s`。
   - `watch` 的总时长用 `--count` / `--duration` 控制，`--interval` 控制采样周期。

10. **安全选项故意没有短名**
    - `--allow-write`、`--dry-run`、`--verify`、`--target` 只能写全，避免误触。

---

## 13. 接下来看什么

- 完整规范（命令语法、输出契约、错误模型、安全模型、MCP、补全）：[cli-spec.md](cli-spec.md)
- 机器可读目录：`otagent schema`、`otagent schema <protocol>.<verb>`
- 演示：`docs/demo/otagent-demo.gif`（CLI 四协议读写）、`docs/demo/claude-code-mcp.gif`（Claude Code × MCP）
- 实测记录：`docs/demo/claude-code-mcp.md`
- 根据设备情况先跑 `otagent <protocol> probe`，再 `browse` 找点，最后才是 `read` / `write`。
