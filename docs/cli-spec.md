# otagent CLI 规范 — v1

- 版本：v1（`schema_version: 1`）；状态：定稿草案
- 范围：CLI 交互、命令语法、输出契约、错误模型、安全模型、自描述与 MCP、补全
- 不在本规范内：协议栈实现、库选型、代码结构

术语：**必须**（must）为硬性要求；**应当**（should）为默认要求，偏离需说明；**可以**（may）为可选。

---

## 1. 目标与使用者

一个内核，两层呈现：

| 使用者 | 目标 | 主要接口 |
|---|---|---|
| 工程师（第一目标） | 终端直用：短、顺手、出错会提示 | 快捷写法、默认值、文本输出、Tab 补全、`--help` |
| AI agent / 自动化（第二目标） | 可预测、可解析、可自描述、安全 | 规范长命令、`--format json`、`schema`、`mcp`、退出码 |

约定：

1. 规范长命令是唯一完整语言，任何能力都必须能用它表达。
2. 快捷写法是纯语法糖，解析前归一化为规范调用，不改变输出、错误、退出码。
3. 安全规则对两类使用者相同。
4. 输出契约以 JSON 为准；文本输出是呈现层，不做逐字符兼容承诺。

---

## 2. 命令骨架

### 2.1 规范形式

```
otagent [全局选项] <protocol> <verb> [连接参数] <selector>... [动词选项]
```

- `<protocol>`：`modbus` | `opcua` | `bacnet` | `s7`，必须显式给出（或由 `@profile` 蕴含，见 8.2）。
- 选项可出现在子命令之后任意位置；`--` 之后一律视为 selector。

### 2.2 协议与动词

| 动词 | modbus | opcua | bacnet | s7 | 说明 |
|---|---|---|---|---|---|
| `read` | ✓ | ✓ | ✓ | ✓ | 读点位 |
| `write` | ✓ | ✓ | ✓ | ✓ | 写点位（受限，见第 7 节） |
| `browse` | – | ✓ | ✓ | ✓ | 列地址空间/对象/块 |
| `probe` | ✓ | ✓ | ✓ | ✓ | 连通性 + 身份 |
| `discover` | ✓ | ✓ | ✓ | – | 发现设备/端点 |
| `watch` | ✓ | ✓ | ✓ | ✓ | 有界流式采样 |
| `call` | – | ✓ | – | – | 调方法（受限） |

- 不支持的能力返回 `UNSUPPORTED`（退出码 2），不得出现在 `schema` 中。
- 命令 id：`<protocol>.<verb>`（`modbus.read`），用于 `meta.command` 与 `schema`；MCP 工具名：`<protocol>_<verb>`。

### 2.3 全局选项

| 长选项 | 短选项 | 默认 | 说明 |
|---|---|---|---|
| `--format auto\|json\|ndjson\|text` | `-o` | `auto` | `auto`：TTY 用 `text`，否则 `json`；`watch` 的 `auto`：TTY 用 `text`，否则 `ndjson`。非 `watch` 传 `ndjson` 报 `INVALID_ARGUMENT` |
| `--pretty` | 无 | 关 | 仅 `json`/`ndjson`：缩进美化，默认紧凑 |
| `--timeout <duration>` | `-T` | `5s` | 整条命令的总超时（含连接） |
| `--retries <n>` | 无 | `0` | 仅只读动词（`read`/`browse`/`probe`/`discover`）接受；其他动词报 `INVALID_ARGUMENT` |
| `--input <file\|->` | `-i` | – | 批量点列表 JSON（4.4）；`-` 为 stdin |
| `--target <name\|uri>` | 无 | – | 命名目标或规范 URI（第 3 节） |
| `--debug` | `-d` | 关 | 仅向 stderr 输出诊断，不改变 stdout |
| `--help` | `-h` | – | 人类帮助，退出码 0（非 JSON） |
| `--version` | 无 | – | 单行版本，退出码 0（非 JSON） |

规则：

- `--flag value` 与 `--flag=value` 都必须接受；未知选项、未知取值、缺失取值一律 `INVALID_ARGUMENT`，不得静默忽略。
- `--format json` 时，用法错误也必须在 stdout 输出合法 JSON 信封。

Duration：`<整数><单位>`，单位 `ms`/`s`/`m`，无单位为秒。例：`500ms`、`5s`、`2m`。

---

## 3. 连接与目标

### 3.1 连接参数

| 协议 | 选项 | 默认 | 说明 |
|---|---|---|---|
| modbus | `--host` / `-H` | 必填 | IPv4/IPv6/主机名 |
| | `--port` / `-p` | `502` | |
| | `--unit` / `-U` | `1` | 0–247 |
| opcua | `--endpoint` / `-u` | 必填 | `opc.tcp://host:port` |
| | `--security` | `none` | 安全策略名，如 `none`、`basic256sha256` |
| | `--username` | – | 用户名 |
| | `--password-file` / `--password-stdin` | – | 凭据来源，见 3.4 |
| bacnet | `--host` / `-H` | `read`/`write`/`browse`/`probe` 必填 | 目标设备或 BBMD 地址 |
| | `--port` / `-p` | `47808` | |
| | `--device` / `-D` | `read`/`write`/`browse`/`probe` 必填 | 远端设备 instance |
| s7 | `--host` / `-H` | 必填 | |
| | `--port` / `-p` | `102` | |
| | `--rack` / `-r` | `0` | |
| | `--slot` / `-s` | `1` | |

`discover` 的参数见 5.5。v1 不支持 Modbus RTU（串口）。

### 3.2 规范目标 URI

响应/结果中的 `target` 使用规范 URI（不含凭据），`--target` 接受 URI 或目标名：

| 协议 | URI |
|---|---|
| modbus | `modbus://<host>:<port>?unit=<unit>` |
| opcua | `opc.tcp://<host>:<port>` |
| bacnet | `bacnet://<host>:<port>?device=<instance>` |
| s7 | `s7://<host>:<port>?rack=<rack>&slot=<slot>` |

### 3.3 命名目标（配置文件）

把连接参数存成命名目标，命令用 `--target <名字>` 引用。配置文件为 TOML：`$OTAGENT_CONFIG`，默认 `~/.config/otagent/config.toml`。目标名匹配 `[a-zA-Z0-9][a-zA-Z0-9_-]*`；`[targets.<名字>]` 必须写 `protocol`，其余字段为协议连接选项（长选项去 `--`、下划线写法），`port`/`timeout`/`retries` 可选，缺省用协议默认值。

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

[completion]
live = false
```

用法：

```bash
# 读
otagent modbus read --target plc1 hr:0 --count 2 --type u16
otagent opcua read --target line1-ua "ns=2;s=Temp"
otagent bacnet read --target ahu-1 analog-input:1/present-value
otagent s7 read --target s7-line1 DB1.DBD0 --type f32

# 写（写许可仍必须显式给出）
otagent opcua write --target line1-ua --allow-write "ns=2;s=Setpoint" --value 42.5

# 其它动词
otagent modbus probe --target plc1
otagent s7 browse --target s7-line1 --kind db

# 临时覆盖单个连接参数
otagent modbus read --target plc1 --host 10.0.0.6 hr:0

# 直接用规范 URI 代替目标名
otagent modbus read --target "modbus://10.0.0.5:502?unit=1" hr:0

# 换一份配置文件
OTAGENT_CONFIG=/path/to/my.toml otagent modbus read --target plc1 hr:0
```

规则：

- 优先级：命令行显式选项 > `--target`（名字或 URI）> 协议默认值。
- 协议不匹配（如 `modbus` 命令配 `protocol = "opcua"` 的目标）报 `INVALID_ARGUMENT`。
- 目标名不存在报 `INPUT_ERROR`，`hint` 列出可用目标名；重复 `--target` 报 `INVALID_ARGUMENT`。
- 不得接受明文 `password` 字段，只能用 `password_file`（或环境变量 / `--password-stdin`，见 3.4）。
- 配置损坏时，仅当命令确实需要读取目标才报 `INPUT_ERROR`（附文件与解析问题），不得静默使用部分配置；目标内容（含凭据）不得出现在 `target` URI、`data`、`meta`、`--debug` 输出中。
- 配置文件同时被 `--target`、`mcp` 与补全（`@` / `--target` 候选）共用。

### 3.4 凭据

- 优先级：`--password-stdin` > `--password-file` > 环境变量 `OTAGENT_PASSWORD`。
- 凭据不得出现在 argv、`data`、`meta`、`--debug`、错误 `details`、补全候选中；`--debug` 输出中以 `***` 代替。
- `--password-stdin` 读 stdin 第一行（去行尾换行），其余忽略；与 `--input -` 互斥，同时使用报 `INVALID_ARGUMENT`。

### 3.5 超时与重试

- `--timeout` 覆盖整条命令的全部网络活动，`discover` 每轮等待窗口同样受限。
- `--retries` 仅对只读动词生效，且只重试 `retryable` 错误（9.2）；重试前无交互，总耗时仍受 `--timeout` 约束。
- 写类动词（`write`/`call`）不得自动重试，传 `--retries` 即 `INVALID_ARGUMENT`。

---

## 4. 选择器、类型与批量输入

### 4.1 选择器语法

| 协议 | 语法 | 示例 |
|---|---|---|
| modbus | `(coil\|di\|hr\|ir):<十进制地址>`，0-based PDU 地址 | `hr:0`、`coil:3`、`di:5`、`ir:2` |
| opcua | NodeId 字符串（位置参数，shell 中按需引号） | `"ns=2;s=Temp"`、`i=2258` |
| bacnet | `<object-type>:<instance>/<property>`（小写 kebab-case） | `analog-input:1/present-value`、`device:100/object-name` |
| s7 | S7 绝对地址：`DB<n>.DBX<b>.<bit>`、`DB<n>.DBB<b>`、`DB<n>.DBW<b>`、`DB<n>.DBD<b>`、`M<b>.<bit>`、`MB<b>`、`MW<b>`、`MD<b>`、`I<b>.<bit>`、`Q<b>.<bit>` | `DB1.DBD0`、`DB1.DBW4`、`DB1.DBX0.0`、`M0.0`、`MW10` |

规则：

- selector 是位置参数，按输入顺序处理并返回。
- 同命令内 selector 共享 `--type`/`--count`/字节序；逐点不同参数用 `--input`（4.4）。
- Modbus 区域隐含功能码：`coil`→FC01、`di`→FC02、`hr`→FC03、`ir`→FC04；没有单独的功能码选项。
- Modbus 一律 0-based PDU 地址，不做 40001 风格隐式换算。
- 非法 selector 报 `INVALID_ARGUMENT`，`hint` 给出该协议语法与示例。

### 4.2 类型

`--type` / `-t`：

```
bool | u8 | i8 | u16 | i16 | u32 | i32 | u64 | i64 | f32 | f64 | string | raw
```

- modbus/s7：类型决定宽度与解码。

| 类型 | 宽度 | 说明 |
|---|---|---|
| `bool` | 1 位 | 仅线圈/位地址 |
| `u8` / `i8` | 1 字节 | |
| `u16` / `i16` | 2 字节（1 寄存器） | |
| `u32` / `i32` / `f32` | 4 字节（2 寄存器） | |
| `u64` / `i64` / `f64` | 8 字节（4 寄存器） | |
| `string` | N 字节 | UTF-8 |
| `raw` | N 字节 | 原始十六进制 |

- 缺省：Modbus `coil`/`di`→`bool`，`hr`/`ir`→`u16`；S7 由地址记号决定：`DBX`/`M·I·Q x.y`→`bool`，`DBB`/`MB`→`u8`，`DBW`/`MW`→`u16`，`DBD`/`MD`→`u32`。`--type` 可覆盖为同宽度类型（`DBD`→`i32`/`f32`，`DBW`→`i16`，`DBB`→`i8`）；宽度不一致报 `INVALID_ARGUMENT`。
- opcua/bacnet：类型由服务端/属性决定，`--type` 出现即 `UNSUPPORTED`。
- 字节序：默认大端（ABCD）。modbus/s7 另支持：
  - `--word-order big|little`、`--byte-order big|little`（默认均 `big`）
  - `--layout abcd|cdab|badc|dcba`：常见组合简写，与上两项互斥；同时出现报 `INVALID_ARGUMENT`。

### 4.3 `--count`

- `--count N` / `-n N`：每个 selector 读/写 N 个类型元素，默认 1。
- `N=1` 时 `value` 为标量；`N>1` 时为按地址递增的 JSON 数组。
- `string`/`raw` 时 N 为字节数，`value` 仍为标量（字符串/十六进制串）。
- `bool` 时 N 为连续位数，`value` 为布尔数组。
- opcua/bacnet 出现 `--count` 即 `UNSUPPORTED`。

### 4.4 `--input` 批量点列表

读取（`--input file.json` 或 `--input -`）：

```json
[
  {"selector": "hr:0", "type": "f32"},
  {"selector": "hr:2", "type": "u16", "count": 3},
  {"selector": "coil:0", "count": 4}
]
```

写入：

```json
[
  {"selector": "hr:0", "type": "f32", "value": 25.5},
  {"selector": "coil:0", "value": true}
]
```

规则：

- `--input` 与位置 selector、`--value`、`--type`、`--count`、`--word-order`、`--byte-order`、`--layout` 互斥；同时出现报 `INVALID_ARGUMENT`。
- 元素只允许：读 `selector`,`type`,`count`；写 `selector`,`type`,`value`；未知字段报 `INPUT_ERROR`。
- `--input -` 读取整个 stdin；读取失败或 JSON 非法报 `INPUT_ERROR`。
- 读取按输入顺序返回；写入每项的 `value` 与该 selector 配对。

---

## 5. 各动词规范

### 5.1 `read`

```
otagent <protocol> read [连接参数] <selector>... [--type T] [--count N] [--include-raw] [字节序选项] [opcua: --attribute]
```

- `--include-raw`：点对象附加 `raw`（小写十六进制，无 `0x`）。Modbus/S7 为线序字节；OPC UA/BACnet 能提供原始编码则提供，否则省略。
- `--attribute <name>`（仅 opcua）：默认 `Value`；至少支持 `Value`、`DisplayName`、`Description`、`DataType`、`NodeClass`、`BrowseName`、`AccessLevel`、`StatusCode`。非 Value 属性按 6.3 映射。
- Modbus 读上限：FC01/02 ≤2000 位、FC03/04 ≤125 寄存器。超限必须透明拆成多个合法请求，按输入顺序拼接，作为一次逻辑读取返回；任一分片失败按部分失败报告。
- 其余协议走原生批量读取；不得隐式地址合并/填充（Modbus 只做显式分片，不跨地址空洞合并）。
- OPC UA 多节点在一次 Read 中完成；个别节点失败则该点 `quality: "bad"` 带 `error`，整体部分失败。
- BACnet 同对象多属性可用 ReadPropertyMultiple；个别属性失败同上。

### 5.2 `write`

```
otagent <protocol> write [连接参数] --allow-write <selector>... --value <v>... [--type T] [--verify] [--dry-run] [bacnet: --priority 1-16]
```

1. **许可**：必须带 `--allow-write`，除非 `--dry-run`。缺失时在建立连接、发送报文之前返回 `WRITE_NOT_ALLOWED`（退出码 3），`hint` 给出补上开关后的完整命令。`--allow-write` 用于只读动词报 `INVALID_ARGUMENT`。
2. **配对**：第 i 个位置 selector 配第 i 个 `--value`（与选项位置无关）；无位置 selector 时必须用 `--input`；数量不等报 `INVALID_ARGUMENT`。不用 `selector=value` 内联写法（OPC UA NodeId 含 `=`，无法无歧义切分）。
3. **`--value` 解析**：可解析为 JSON 字面量（数字、`true`/`false`、数组、带引号字符串）则按 JSON 类型，否则按字符串；最终编码由 `--type` 或服务端既有类型决定。数组值表示多元素写入，长度与元素类型须与 selector 容量一致。
4. **类型明确**：寄存器类协议无法推断类型时（Modbus `hr:N` 未给 `--type`、S7 `DBD` 未选 `i32`/`f32`）报 `INVALID_ARGUMENT` 并提示 `--type`，不得猜测。
5. **`--dry-run`**：只校验参数并编码，**不得联网、不得发包**；输出 `data.dry_run = true` 及每项 `encoded`（按实际字节序的十六进制）。不需要 `--allow-write`；可与 `--verify` 同用但后者不生效（`verified: null`）。
6. **`--verify`**：写后回读同 selector，按类型解码后比较，写入 `verified` 与 `readback`；`NaN` 永不 verified。回读失败不改写 `accepted`，`verified: null`，在条目 `error` 或顶层错误体现。
7. **不重试、不拆分**：写命令不得自动重试；超单次协议上限不得隐式拆分，报 `INVALID_ARGUMENT`（`details.limit`、`hint` 提示拆成多条命令）。功能码由区域/选项决定，无需用户指定。
8. **部分失败**：部分条目被拒时，成功项 `accepted: true`，失败项 `accepted: false` 带 `error`；整体 `ok: false`、`error.code: "PARTIAL_FAILURE"`、退出码 4。连接中断致结果未知时 `accepted: null`（不得写 `false`），`error.details` 说明不确定。
9. BACnet `--priority`：整数 1–16，可选；非法值报 `INVALID_ARGUMENT`。
10. OPC UA：按节点既有类型转换，失败报 `INVALID_ARGUMENT`（`details` 给出目标类型）；服务端 Bad 报 `DEVICE_ERROR` 或按部分失败。

结果 `data`：

```json
{
  "target": "opc.tcp://10.0.0.5:4840",
  "dry_run": false,
  "writes": [
    {
      "selector": "ns=2;s=Setpoint",
      "type": "Float",
      "value": 42.5,
      "accepted": true,
      "verified": true,
      "readback": 42.5
    }
  ]
}
```

无 `--verify` 时 `verified`/`readback` 为 `null`；`--dry-run` 时 `accepted` 为 `null` 并附加 `encoded`（如 `"41cc0000"`）。

示例：

```bash
otagent modbus write --host 10.0.0.5 --unit 1 --allow-write hr:10 --value 25.5 --type f32
otagent opcua write --endpoint opc.tcp://10.0.0.5:4840 --allow-write "ns=2;s=Setpoint" "ns=2;s=Enabled" --value 42.5 --value true
otagent bacnet write --host 10.0.0.5 --device 100 --allow-write analog-output:1/present-value --value 42.5 --priority 8
otagent s7 write --host 10.0.0.5 --rack 0 --slot 1 --allow-write DB1.DBD4 --value 42 --type i32
otagent modbus write --host 10.0.0.5 --unit 1 --dry-run hr:10 --value 25.5 --type f32
```

### 5.3 `browse`

```
otagent <protocol> browse [连接参数] [--depth N] [--limit N] [--offset N] [--filter TEXT] [opcua: --node] [s7: --kind]
```

| 协议 | 起始 | 选项 |
|---|---|---|
| opcua | `--node <NodeId>`，默认 `i=85`（Objects 文件夹） | `--depth` 默认 1（1=直接子节点）；`--limit` 默认 100；`--offset` 默认 0；`--filter` 对 `name`/`id` 大小写不敏感子串匹配 |
| bacnet | `--device` 指定设备 | 读 `object-list`；支持 `--filter`/`--limit`/`--offset`；`--depth` 出现即 `UNSUPPORTED` |
| s7 | CPU 块列表 | `--kind db\|fb\|fc\|all`，默认 `db`；支持 `--filter`/`--limit`/`--offset`；`--depth`/`--node` 出现即 `UNSUPPORTED` |

- 深度 >1 为广度优先遍历，按 NodeId 去重，子项带 `depth`（1 起）。
- 分页不依赖跨进程会话状态：`--offset` 跳过过滤后的前 N 项。超过 `--limit` 时 `truncated: true`、`next_offset: N`，否则 `truncated: false`、`next_offset: null`。分页一致性依赖服务端浏览顺序稳定。
- 列表项统一结构 `{id, name, kind, depth, details}`：

| 协议 | `id` | `name` | `kind` | `details` |
|---|---|---|---|---|
| opcua | NodeId 字符串 | DisplayName | NodeClass | `{browse_name, data_type?, is_forward}` |
| bacnet | `<object-type>:<instance>` | object-name（无则 `null`） | `<object-type>` | `{instance, description?}` |
| s7 | `DB1` | 块名（无则 `null`） | `db`/`fb`/`fc` | `{number}` |

- `data`：`{target, node?（仅 opcua，实际起始节点）, items: [...], truncated, next_offset, limit, offset}`。
- 设备不支持枚举时返回 `UNSUPPORTED`，`details` 说明原因。

### 5.4 `probe`

```
otagent <protocol> probe [连接参数]
```

只读、不修改设备。`data` 示例：

```json
{
  "target": "s7://10.0.0.5:102?rack=0&slot=1",
  "reachable": true,
  "latency_ms": 8,
  "identity": {
    "vendor": "Siemens",
    "model": "CPU 1512C-1 PN",
    "firmware": "V2.9",
    "serial": null,
    "native": {"order_number": "6ES7 ..."}
  }
}
```

- `identity` 各字段取不到为 `null`；`native` 为协议原生识别信息（可为空对象）。
- 连接/超时失败：`ok: false`、`error.code` 为 `CONNECTION_FAILED` 或 `TIMEOUT`、`data` 可带 `{target, reachable: false}`，退出码 1。
- 身份来源：OPC UA 读 ServerStatus/Server 节点（productName、manufacturerName、buildInfo 等）；S7 读 CPU 标识；BACnet 读 Device 对象 `vendor-name`/`vendor-identifier`/`model-name`/`firmware-revision`/`object-name`；Modbus 尝试 FC43，不支持或失败时降级为一次最小读请求判定可达（设备返回 Modbus 异常同样视为可达）。

### 5.5 `discover`

| 协议 | 必需参数 | 语义 |
|---|---|---|
| bacnet | `--broadcast <addr>` 或 `--local <addr>`（至少一个） | 发 Who-Is，在 `--timeout` 窗口收集 I-Am；可加 `--device-range a-b` |
| opcua | `--endpoint <url>` | GetEndpoints，列端点/安全策略/令牌类型 |
| modbus | `--host`/`-H`、`--units <范围>`（`1-16` 或 `1,2,5`） | 对各 unit 只读探测；范围必填，不得默认全扫 |

- 结果 `data`：
  - BACnet：`{scope: {broadcast, local?}, results: [{target, reachable: true, latency_ms, device_instance, identity?}]}`
  - Modbus：`{scope: {host, units}, results: [{target, reachable: true|false, latency_ms, unit, identity?}]}`；无响应 unit 为 `reachable: false`（`latency_ms` 为超时或 `null`）
  - OPC UA：`{target, endpoints: [{endpoint_url, security_mode, security_policy_uri, user_token_types: [...], transport_profile?}]}`
- 范围必须显式给出，无默认全网扫描；除 `--retries` 外无隐藏重试，窗口内每个探测最多一次。

### 5.6 `watch`

```
otagent <protocol> watch [连接参数] <selector>... [--count N] [--duration D] [--interval D] [读取选项]
```

- `--count` 与 `--duration` 至少一个，否则 `INVALID_ARGUMENT`；同时给出取先到者。
- `--interval` 默认 `1s`：轮询协议为采样周期，OPC UA 为请求采样间隔。
- 轮询协议（modbus、bacnet、s7）：每周期采样全部 selector 并输出一行（无论是否变化）；`--count` 为最大采样数。
- OPC UA：用订阅，数据/状态变化时输出一行；`--count` 为最大通知数；`--duration` 到期无变化也输出结束行（`summary.samples = 0`）。
- 格式：`--format ndjson`（非 TTY 的 `auto`）或 `--format text`（TTY 的 `auto`）；`--format json` 报 `INVALID_ARGUMENT`（`hint` 建议 `ndjson`）。
- NDJSON 行：
  - 采样行：`{"ok":true,"data":{"seq":1,"elapsed_ms":0,"points":[...]},"error":null,"meta":{...}}`，`seq` 从 1 递增，点对象同 6.2。某次采样有失败点则按部分失败：`ok:false`、`error.code: "PARTIAL_FAILURE"`，保留 `points`，流继续（致命错误除外）。
  - 致命错误行：`ok:false`、`data:null`，随后结束，退出码 1。
  - 结束行：`{"ok":true,"data":{"final":true,"summary":{"samples":5,"changes":2,"duration_ms":5000}},"error":null,"meta":{"final":true,...}}`；`changes` 对轮询协议可为 `null`。
- 每行写完必须 flush。`watch` 不接受 `--verify`/`--dry-run` 等其它动词选项。

### 5.7 `call`（仅 opcua）

```
otagent opcua call --endpoint <url> --allow-write --object <NodeId> --method <NodeId> \
  [--arg '<JSON>']... [--dry-run]
```

- `--arg` 可重复，按顺序为方法输入；每项为 `{"type": "<OPC UA 内置类型名>", "value": <JSON 值>}`，类型必须显式。
- 许可、`--dry-run`、不自动重试规则同 `write`；`--dry-run` 不联网。
- `data`：`{target, outputs: [{type, value}]}`；`--verify` 不适用（出现即 `INVALID_ARGUMENT`）。
- 方法失败（Bad 状态/异常）报 `DEVICE_ERROR`，`details` 保留原生状态码。

---

## 6. 输出契约

### 6.1 JSON 信封

`--format json` 时 stdout 必须恰好是一个 JSON 文档，四键始终存在：

```json
{
  "ok": true,
  "data": { "...": "命令相关，见各动词" },
  "error": null,
  "meta": {
    "schema_version": 1,
    "command": "modbus.read",
    "version": "0.1.0",
    "duration_ms": 12
  }
}
```

- `ok`：全部点/操作成功才为 `true`；部分失败必须 `false`。
- `error`：成功为 `null`；失败为 9.1 对象。
- `data`：失败且无可用数据时为 `null`；部分失败保留已完成部分（如 `points`）。
- `meta` 必有 `schema_version`/`command`/`version`/`duration_ms`，可附加其他字段（如 `final`）。

部分失败示例：

```json
{
  "ok": false,
  "data": {
    "target": "opc.tcp://10.0.0.5:4840",
    "points": [
      {"selector": "ns=2;s=Temp", "type": "Float", "value": 23.4, "quality": "good",
       "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": "2026-12-31T11:27:00.100Z"},
      {"selector": "ns=2;s=Missing", "type": null, "value": null, "quality": "bad",
       "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": null,
       "error": {"code": "NOT_FOUND", "message": "BadNodeIdUnknown", "details": {"status": "BadNodeIdUnknown"}}}
    ]
  },
  "error": {
    "code": "PARTIAL_FAILURE",
    "message": "1 of 2 points failed",
    "hint": "Inspect data.points[].quality and data.points[].error for per-point details.",
    "retryable": false,
    "details": {"succeeded": 1, "failed": 1}
  },
  "meta": {"schema_version": 1, "command": "opcua.read", "version": "0.1.0", "duration_ms": 15}
}
```

### 6.2 点对象

| 字段 | 类型 | 说明 |
|---|---|---|
| `selector` | string | 原样回显 |
| `type` | string \| null | 解码类型：寄存器类用 4.2 名；OPC UA 用内置类型名（`Float`…）；BACnet 用属性类型名；失败为 `null` |
| `value` | any | 标量或数组（`count>1`）；失败为 `null` |
| `quality` | `good` \| `uncertain` \| `bad` | 失败点必须 `bad` |
| `timestamp` | string | 网关取得时间，UTC ISO 8601 含毫秒，如 `2026-12-31T11:27:00.123Z`，必有 |
| `source_timestamp` | string \| null | 设备/服务端时间，无则 `null` |
| `raw` | string | 仅 `--include-raw`，小写十六进制，无 `0x` |
| `error` | object | 仅 `quality == "bad"`：`{code, message, details?}` |

### 6.3 值映射

- 布尔：JSON `true`/`false`。
- 整数：JSON 数字；超出 ±(2^53−1) 的 64 位整数输出为十进制字符串，`type` 仍为 `u64`/`i64`。
- 浮点：JSON 数字；`NaN`/`±Inf` 不得写入 JSON：`value: null`、`quality: "bad"`、`error.code: "PROTOCOL_ERROR"`（`details` 说明），启用 `raw` 时保留。
- 字节：
  - `--type raw` → 小写十六进制串；`--type string` → UTF-8，无法解码按替换字符处理并置 `quality: "uncertain"`。
  - OPC UA `ByteString` / BACnet 八位串 → 小写十六进制串。
  - OPC UA `DateTime` → UTC ISO 8601 含毫秒字符串。
  - OPC UA `LocalizedText` → `{"locale": "...", "text": "..."}`。
  - OPC UA `NodeId`/`QualifiedName`/`StatusCode` → 字符串或对象，原生值保留在 `details`。
  - OPC UA 数组 → JSON 数组，元素按上述规则映射。
- BACnet 枚举/非标准值：尽量映射为数字或字符串；无法映射时保留原始整数并置 `quality: "uncertain"`。
- 质量：Good → `good`；Uncertain → `uncertain`；Bad/设备拒绝 → `bad`（带每点 `error`）。

### 6.4 各动词 `data`

| 动词 | `data` |
|---|---|
| `read` | `{target, points: [点对象...]}` |
| `write` | `{target, dry_run, writes: [{selector, type, value, accepted, verified, readback, encoded?}]}` |
| `browse` | `{target, node?, items: [{id, name, kind, depth, details}], truncated, next_offset, limit, offset}` |
| `probe` | `{target, reachable, latency_ms, identity: {vendor, model, firmware, serial, native}}` |
| `discover` | 见 5.5 |
| `call` | `{target, outputs: [{type, value}]}` |
| `watch` | NDJSON 行，见 5.6 |

- `target` 为 3.2 规范 URI，不含凭据。

### 6.5 文本格式（`--format text` / TTY auto）

呈现层，不承诺逐字符稳定：

- `read`：目标一行 + 点表（`SELECTOR`、`TYPE`、`VALUE`，坏点附质量/错误摘要）。
- `write`：目标一行 + 写入表（`SELECTOR`、`TYPE`、`VALUE`、`accepted`/`verified`/`dry-run encoded`）。
- `browse`：每项一行（`id`、`kind`、`name`），末尾提示截断与 `--offset`。
- `probe`：键值对列出 `target`、`reachable`、`latency_ms` 与身份字段。
- `discover`：每项一行 + 末尾计数。
- 错误：stderr 输出 `error: <CODE> — <message>` 与 `hint: <hint>`，退出码同 JSON；部分失败时数据表走 stdout、错误摘要走 stderr。
- `watch`：每行可读摘要，结束行显示样本/变化统计。
- 仅 TTY 且未设 `NO_COLOR` 时允许着色；`--pretty` 对文本无效；不输出 `meta`、`error: null` 等机器字段。

### 6.6 stdout / stderr 纪律

- `json`/`ndjson`：stdout 只放 JSON/NDJSON（含错误信封）；stderr 仅 `--debug` 时有诊断。
- `text`：正常数据到 stdout，错误摘要到 stderr。
- 正常执行不得输出进度条、动画、交互提示、分页；未传 `--input -` 时不得读 stdin。
- Agent 应当显式用 `--format json`（一次性）或 `--format ndjson`（`watch`），不依赖 TTY 探测。

---

## 7. 安全模型

1. **默认只读**：`read`/`probe`/`browse`/`discover`/`watch` 无修改能力。
2. **显式许可**：`write`/`call` 必须带 `--allow-write`，在任何网络 I/O 之前检查；缺失返回 `WRITE_NOT_ALLOWED`（退出码 3）。`--dry-run` 是唯一豁免，且不联网。
3. **无短选项**：`--allow-write`/`--dry-run`/`--verify` 无短别名；快捷写法不得推断写动词（如出现 `--value` 而无 `write`/`call` 报 `INVALID_ARGUMENT`）。
4. **不重试写**：写类动词拒绝 `--retries`。
5. **不隐式拆分写**：超单次请求上限直接拒绝。
6. **部分失败明确**：`accepted: true/false/null` 区分已生效、未生效、不确定。
7. **凭据不回显**：见 3.4。
8. **主动扫描受控**：`discover` 范围必填；补全实时访问必须显式开启且绝不广播/扫描。
9. **MCP 默认只读**：写工具需显式开启（第 11 节）。

---

## 8. 快捷写法（工程师层）

快捷写法只在解析层存在，解析后必须归一化为等价的规范调用；JSON 输出、错误、退出码、`meta.command` 与规范调用一致。

### 8.1 省略动词 = `read`

```
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2 -t u16
```

- 协议后第一个非选项 token 若为合法动词则用该动词，否则视为 selector，动词默认 `read`。
- 只有 `read` 可省略；不得由参数推断 `write`/`call`。
- 非法 selector 报 `INVALID_ARGUMENT`（`hint` 给出 selector 语法），不得报“未知命令”。

### 8.2 `@profile` 位置目标

```
otagent @plc1 hr:0 -n 2 -t u16
otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write
otagent @plc1 probe
otagent modbus @plc1 hr:0
```

- `@<name>` 是 `--target <name>` 的位置简写；`@` 为首个非选项 token 时协议由 profile 决定。
- 协议与 profile 不匹配报 `INVALID_ARGUMENT`。
- `--target` 保留；两者同时出现且不一致报 `INVALID_ARGUMENT`。
- `@` 不在任何协议的 selector 语法中，无歧义。

### 8.3 短选项

仅作为长选项别名，语义相同：

| 长选项 | 短选项 | 备注 |
|---|---|---|
| `--host` | `-H` | 避开 `-h`（help） |
| `--port` | `-p` | |
| `--unit` | `-U` | 避开 `-u`（endpoint） |
| `--endpoint` | `-u` | opcua |
| `--device` | `-D` | 避开 `-d`（debug） |
| `--rack` / `--slot` | `-r` / `-s` | s7 |
| `--type` | `-t` | 避开 `-T`（timeout） |
| `--count` | `-n` | read |
| `--attribute` | `-a` | opcua |
| `--timeout` | `-T` | 全局 |
| `--format` | `-o` | 全局 |
| `--input` | `-i` | 全局 |
| `--debug` | `-d` | 全局 |
| `--allow-write` / `--dry-run` / `--verify` / `--pretty` / `--retries` / `--target` | 无 | 安全或低频选项保持完整拼写 |

- 可合并书写（`-H10.0.0.5`、`-n2`）或分开（`-H 10.0.0.5`），取值规则同长选项。
- 不引入 selector 内联类型、紧凑计数等语法（后续版本可加，不影响现有规范）。

### 8.4 等价对照

| 快捷写法 | 规范写法 |
|---|---|
| `otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2` | `otagent modbus read --host 10.0.0.5 --unit 1 hr:0 --count 2` |
| `otagent @plc1 hr:0` | `otagent modbus read --target plc1 hr:0` |
| `otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write` | `otagent modbus write --target plc1 hr:10 --value 25.5 --type f32 --allow-write` |
| `otagent -u opc.tcp://h:4840 "ns=2;s=Temp"` | `INVALID_ARGUMENT`（无 `@profile` 时协议必须显式） |

- `schema` 每命令提供 `shorthands`；`--help` 先列规范用法，再列快捷写法。

---

## 9. 错误模型与退出码

### 9.1 错误对象

```json
{
  "code": "DEVICE_ERROR",
  "message": "Modbus exception 2: illegal data address",
  "hint": "Register 999 is outside the range supported by unit 1; try a smaller address.",
  "retryable": false,
  "details": {"protocol": "modbus", "exception_code": 2, "exception_name": "ILLEGAL_DATA_ADDRESS", "function": 3, "address": 999, "quantity": 1}
}
```

- `code`：稳定字符串（9.2）。
- `message`：英文单句。
- `hint`：失败时应提供，无有用提示为 `null`；可修正的用法/配置错误必须给出具体修复建议（缺哪个选项、selector 语法、拆分方式、可选的 browse/probe 命令）。
- `retryable`：只读操作是否值得重试；写类恒为 `false`。
- `details`：协议原生信息；无则 `{}`（不得省略）。

### 9.2 错误码

| `code` | 含义 | 退出码 | `retryable` |
|---|---|---|---|
| `INVALID_ARGUMENT` | 参数/选项/selector 错误、数量不匹配、互斥选项、写动词传 `--retries` | 2 | false |
| `INPUT_ERROR` | `--input` 或配置文件读取/解析失败 | 2 | false |
| `UNSUPPORTED` | 协议不支持该动词/选项/类型/能力 | 2 | false |
| `WRITE_NOT_ALLOWED` | 修改类动词缺 `--allow-write` 或被写策略拒绝 | 3 | false |
| `PARTIAL_FAILURE` | 部分点/条目成功、部分失败 | 4 | false |
| `CONNECTION_FAILED` | 拒连、DNS 失败、链路不可达 | 1 | true |
| `AUTH_FAILED` | 认证/证书/安全策略失败 | 1 | false |
| `TIMEOUT` | 连接或请求超时 | 1 | true |
| `PROTOCOL_ERROR` | 帧/编码/协商/通信层异常、非有限浮点 | 1 | 视情况 |
| `DEVICE_ERROR` | 设备拒绝（Modbus 异常、BACnet 错误、S7 返回码、OPC UA Bad） | 1 | false |
| `NOT_FOUND` | 节点/对象/属性/寄存器不存在 | 1 | false |
| `INTERNAL` | 程序缺陷 | 1 | false |

协议原生码保留在 `details`（Modbus `exception_code`/`exception_name`；OPC UA `status`；BACnet `error_class`/`error_code`；S7 `return_code`）。映射表随 `schema` 发布。

### 9.3 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 全部成功 |
| 1 | 运行期失败（看 `error.code`） |
| 2 | 用法/输入错误，含 `UNSUPPORTED` |
| 3 | 被只读策略拒绝（`WRITE_NOT_ALLOWED`） |
| 4 | 部分成功（`PARTIAL_FAILURE`） |
| 130 | 被 SIGINT 中断（`watch` 不保证输出结束行） |

- `--help`、`--version`、`completion` 成功退出 0。
- 程序判断只依赖退出码与 `error.code`；`message`/`hint` 供人类阅读。

---

## 10. 机器可读描述（`schema`）

```
otagent schema [<command-id>...]
```

- 输出 JSON 信封，`data` 为命令目录（`duration_ms: 0`）；顶层 `{schema_version: 1, otagent_version, commands: [...]}`。
- 命令条目示例：

```json
{
  "name": "modbus.read",
  "mcp_tool": "modbus_read",
  "protocol": "modbus",
  "verb": "read",
  "mutating": false,
  "requires_allow_write": false,
  "summary": "Read Modbus coils, discrete inputs, holding or input registers.",
  "parameters": { "...": "JSON Schema：连接参数、选项、默认值、枚举、互斥规则" },
  "selector": {
    "positional": true,
    "pattern": "^(coil|di|hr|ir):(0|[1-9][0-9]*)$",
    "address_base": 0,
    "examples": ["hr:0", "coil:3"],
    "accepted_types": ["bool", "u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64", "string", "raw"]
  },
  "result_schema": { "...": "data 部分的 JSON Schema" },
  "errors": ["INVALID_ARGUMENT", "UNSUPPORTED", "CONNECTION_FAILED", "TIMEOUT", "PROTOCOL_ERROR", "DEVICE_ERROR", "NOT_FOUND"],
  "shorthands": {"omit_verb_read": true, "short_flags": {"--host": "-H", "--unit": "-U"}},
  "examples": [
    {"argv": ["otagent", "modbus", "read", "--host", "10.0.0.5", "--unit", "1", "hr:0", "--count", "2", "--type", "u16"]}
  ]
}
```

规则：

- 只列真实可用的命令与选项；不支持的动词/选项不得出现。
- 过滤参数只返回匹配命令 id；不存在报 `INVALID_ARGUMENT`（`hint` 列可用 id 或建议不带过滤）。
- 必须足以让 agent 不读 README 构造全部 v1 合法命令：含默认值、必填项、selector 正则、结果结构、错误码。
- 稳定性：v1 内 `schema_version` 为 1，只做兼容增量（新命令/选项/字段/错误码/协议）；删除、改语义、改字段类型必须升版本。

`otagent version` 遵循信封（`command: "version"`，`data: {version, schema_version}`）；`--version` 输出单行文本；退出码均为 0。示例如下：

```bash
otagent schema
otagent schema modbus.read
otagent version
```

---

## 11. MCP

```
otagent mcp [--allow-write] [--protocols modbus,opcua]
```

- 传输 stdio；stdout 只用于 MCP 协议消息，日志走 stderr。
- 工具名 `<protocol>_<verb>`（`modbus_read`、`opcua_browse`、`s7_write`）；集合由 `schema` 同一份定义生成，行为、校验、错误映射与 CLI 一致。
- 入参为 JSON 对象（字段对应规范长选项与 selector 数组）；返回 CLI 完整 JSON 信封（文本内容为 JSON 字符串，支持时附等价 `structuredContent`）。
- 权限：
  - 默认只注册只读工具（`read`、`browse`、`probe`、`discover`；`watch` 流式不暴露为阻塞工具）。
  - 写工具（`*_write`、`opcua_call`）仅在 `--allow-write` 或 `OTAGENT_MCP_ALLOW_WRITE=1` 时注册；内核许可检查不得绕过。
  - 注解：只读工具 `readOnlyHint: true`；写工具 `destructiveHint: true`。
- `--protocols` 裁剪工具集合，减少 agent 上下文占用。
- 不暴露 `completion`、`mcp`、`schema`；不读 stdin 数据（stdin 属于协议通道）；`OTAGENT_CONFIG` 等环境变量与 CLI 共用。

---

## 12. Tab 补全

### 12.1 安装

```
otagent completion bash|zsh|fish          # 向 stdout 输出补全脚本
otagent completion install [--shell auto|bash|zsh|fish]
```

- v1 支持 bash、zsh、fish；PowerShell 延后。
- `completion`/`install` 输出脚本或纯文本，不使用 JSON 信封；不访问设备。
- `install` 幂等写入该 shell 的标准补全位置，打印写入路径与必要的 rc 加载提示；未经同意不得修改 shell 配置文件。

### 12.2 机制

- 补全脚本只把当前命令行转发给隐藏命令 `otagent __complete <args...>`；候选由命令定义生成，每行 `候选\t描述`，末行给出补全指令。
- `__complete` 为内部协议，不出现在 `--help`/`schema`/MCP 中；正常执行期间不得输出任何内容。

### 12.3 补全内容

| 上下文 | 候选 |
|---|---|
| 顶层 | 协议、`@<profile>`、`schema`、`mcp`、`completion`、`version`、全局选项 |
| 协议之后 | 该协议合法动词、`@<profile>`（按协议过滤）、全局选项 |
| 动词之后 | 该动词合法选项（`--flag\t描述`，已用过的非重复选项不再建议）、枚举值、`@<profile>`、selector 前缀 |
| 选项取值 | `--format`：`auto json ndjson text`（`watch` 为 `auto ndjson text`）；`--type`：4.2 全部（按协议过滤）；`--word-order`/`--byte-order`：`big little`；`--layout`：`abcd cdab badc dcba`；`--kind`：`db fb fc all`；`--attribute`：常用 OPC UA 属性名；`--priority`：`1`–`16`；布尔选项（`--pretty`/`--dry-run`/`--verify`/`--allow-write`/`--include-raw`/`--debug`）不取值 |
| selector 位置 | modbus：`coil:` `di:` `hr:` `ir:`，冒号后补该 target 的历史地址；s7：`DB`/`M`/`I`/`Q` 区域与 `DB<n>.DB{B,W,D,X}` 模板；bacnet：标准对象类型前缀，`/` 后补标准属性字典（`present-value`、`units`、`object-name`、`status-flags`、`description`、`reliability`…）；opcua：历史 NodeId，无则提示 NodeId 语法 |
| `--target` / `@` 之后 | profile 名称（带 `protocol · host` 描述）；`--target` 另补四协议 URI 前缀 |
| `--input` 之后 | 允许文件补全（仅此处与 shell 重定向场景）；其余位置禁止文件补全 |
| `schema` 之后 | 命令 id（`modbus.read`…） |
| `completion` 之后 | `bash zsh fish install`；`install` 之后 `auto bash zsh fish` |

### 12.4 补全层与限制

1. **静态层**（始终开启，离线，毫秒级）：12.3 全部内置内容；由命令/spec 自动生成，新增命令与选项无需手改。
2. **历史层**（始终开启，离线）：成功用过的 selector/NodeId/对象名，按 target 隔离缓存于 `$XDG_CACHE_HOME/otagent/complete/`；损坏或不可写时静默忽略。
3. **实时设备层**（默认关闭；`OTAGENT_COMPLETE_LIVE=1` 或配置 `[completion] live = true`，可按 target 覆盖）：
   - 仅目标已可解析（`@profile` 或连接参数已出现）时尝试；
   - 只读 browse/对象列表，**绝不扫描、广播、枚举 Modbus 地址**；
   - 硬超时 500ms（可配置，≤2s），超时/失败静默回退前两层；
   - 按 `target + 节点` 缓存，TTL 默认 5 分钟；单节点最多 50 个候选，本地排序；
   - s7 补块号、bacnet 补对象、opcua 补当前节点子节点；modbus 不提供实时补全。
4. OPC UA NodeId 含 `=`、`;` 等元字符：补全输出必须加引号/转义，确保可直接执行。
5. 不得补全密码、令牌、环境变量值；`--password-file` 只补路径，不读文件。
6. 候选顺序确定：子命令 → 选项 → 取值，组内字典序，实时结果本地排序。
7. 支持 `--flag=value` 与 `--flag value`；`--` 之后只补 selector。
8. 补全失败/配置读取失败必须静默，不输出诊断、不打断终端；正常命令执行期间不得运行补全逻辑。

---

## 13. 帮助（`--help`）

- 每个协议与动词的 `--help` 必须包含：规范用法、可复制示例、该协议 selector 语法与示例、选项与默认值、退出码摘要，以及 `otagent schema <command-id>` 提示。
- 用法错误提示必须指向具体修复（缺连接参数、`--type` 取值、超限拆分方式、可选 browse/probe 命令）。
- `--help` 始终输出人类文本（即使给了 `--format json`）；agent 的定义来源是 `schema`。

---

## 14. 协议特定说明（v1）

### Modbus

- 仅 TCP；区域→功能码见 4.1。
- 写上限：FC05/FC06 单点；FC15 ≤1968 线圈；FC16 ≤123 寄存器；超限 `INVALID_ARGUMENT`。
- `read` 超限透明拆分；Modbus 异常 → `DEVICE_ERROR`（保留异常码）；超时 → `TIMEOUT`。
- `probe` 见 5.4；`discover` 见 5.5（`--units` 必填）。

### OPC UA

- `--endpoint` 必填；`--security` 默认 `none`；v1 至少支持匿名与用户名密码；未支持的认证方式报 `UNSUPPORTED`。
- 读节点返回状态、时间戳、类型；多节点一次读取。
- Bad 状态映射为 `NOT_FOUND`/`DEVICE_ERROR` 并保留 `status`。
- `write` 按节点既有类型转换；`call` 参数类型必须显式。
- `browse` 不用会话 continuation point，以 `--offset` 分页。

### BACnet/IP

- 读写/浏览/探活需 `--device`；`discover` 不需要。
- 属性名为标准 kebab-case；`--priority` 仅用于写。
- 数组索引访问、COV 订阅不在 v1（相关语法报 `UNSUPPORTED`）。

### S7

- 地址语法见 4.1/4.2；未定义记号报 `INVALID_ARGUMENT`。
- `probe` 返回 CPU 标识；`browse` 依赖 CPU 块列表，不支持报 `UNSUPPORTED`。
- 写只读区域（如 `I` 区）由设备拒绝，映射 `DEVICE_ERROR`。

---

## 15. 非目标（v1）

- REPL、守护进程、定时任务。
- 自动猜协议或由端口推断设备。
- 设备组态、下载、固件升级、参数持久化。
- 交互确认提示（y/n）；写许可只靠显式开关。
- Modbus RTU/串口。
- 默认联网的设备枚举或补全扫描。
- OPC UA 历史访问、超出有界 `watch` 的订阅特性、BACnet COV。
- PowerShell 补全及其他 MCP 高级特性。

---

## 16. 验收标准

**工程师**

1. 未读文档者凭 `--help` 与 Tab 补全 1 分钟内完成一次 Modbus 读取。
2. 凭记忆敲 `otagent modbus -H 10.0.0.5 hr:0` 能得到文本结果。
3. 写操作漏 `--allow-write` 必在联网前失败，提示补开关后的完整命令。
4. `--dry-run` 输出目标与编码值且无网络流量。
5. 错误文本含 `code`、描述与可执行 `hint`。
6. 快捷写法与规范写法在 `--format json` 下输出逐字段一致。
7. 补全默认零网络流量；实时补全不卡终端、不扫网段。

**Agent**

1. 仅凭 `otagent schema` 能构造全部 v1 合法命令。
2. 显式 `--format json` 后输出不依赖 TTY/时区。
3. 失败可通过退出码与 `error.code` 分支处理，原生错误在 `details`。
4. 部分失败不丢已成功数据。
5. 未开写许可时 `write`/`call` 不可执行；MCP 默认无写工具。
6. JSON 结构、错误码、退出码稳定，v1 内只做兼容增量。

---

## 17. 待确认（实现前）

1. OPC UA 认证范围（匿名 + 用户名密码是否足够；证书/安全策略到哪一级）。
2. BACnet 是否需要 BBMD 注册与外发路由。
3. S7 机型覆盖（S7-300/400 与 S7-1200/1500 差异）。
4. `watch` 与 `opcua call` 是否随首版交付，或先交付 `read/write/probe/browse`。
5. 实现语言与协议库。
