# otagent

**简体中文** | [English](README.en.md)

**面向 AI agent 的工业协议 CLI。** 一套统一命令模型覆盖 Modbus、OPC UA、BACnet 与 S7：稳定 JSON 输出、默认只读、内置 MCP Server —— 为 AI agent 设计，工程师也能直接在终端使用。

> **名称**：`otagent` = **OT**（Operational Technology，运营技术）+ **agent**：工业现场协议与 AI agent 之间的那一层代理。

![protocols](https://img.shields.io/badge/protocols-Modbus%20%C2%B7%20OPC%20UA%20%C2%B7%20BACnet%20%C2%B7%20S7-blue)
![output](https://img.shields.io/badge/output-versioned%20JSON%20contract-informational)
![safety](https://img.shields.io/badge/safety-read--only%20by%20default-success)
![mcp](https://img.shields.io/badge/MCP-stdio-blueviolet)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![license](https://img.shields.io/badge/license-Apache--2.0-blue)

[使用指南](docs/guide.md) · [CLI 规范](docs/cli-spec.md) · [演示](docs/demo/)

```bash
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2
otagent opcua   -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"
otagent bacnet  -H 10.0.0.20 -D 100 analog-input:1/present-value
otagent s7      -H 10.0.0.30 DB1.DBD0 -t f32
```

### 演示

**CLI：四协议读写（短命令直连本地模拟设备）**

![otagent demo](docs/demo/otagent-demo.gif)

Modbus、OPC UA、S7、BACnet 统一使用 `-H` / `-u` / `-D` / `-t` 短选项；写入默认被拒绝，需 `--allow-write`，并支持 `--dry-run` 与 `--verify`。

**Claude Code × otagent MCP：自然语言 → 工具选择 → 跨协议读写 → 独立核验**

![Claude Code MCP demo](docs/demo/claude-code-mcp.gif)

---

## 目录

- [设计动机与原则](#设计动机与原则)
- [安装](#安装)
- [快速开始](#快速开始)
- [能力矩阵](#能力矩阵)
- [读取（read）](#读取read)
- [写入（write）：显式授权](#写入write显式授权)
- [probe / browse / discover / watch](#probe--browse--discover--watch)
- [Agent 集成](#agent-集成)
- [Profiles：命名目标](#profiles命名目标)
- [Shell 补全（Tab completion）](#shell-补全tab-completion)
- [快捷写法（Shorthand syntax）](#快捷写法shorthand-syntax)
- [连接参数与默认值](#连接参数与默认值)
- [文档](#文档)
- [开发](#开发)
- [贡献](#贡献)
- [安全与免责声明](#安全与免责声明)
- [许可证](#许可证)

---

## 设计动机与原则

工业协议工具碎片化、调试繁琐、不利于自动化。otagent 围绕以下原则设计：

| 目标 | 做法 |
|---|---|
| **统一各协议**<br>Unified protocol model | Modbus、OPC UA、BACnet、S7 共用一套动词、选择器与输出契约 |
| **快速调试**<br>Fast debugging | 合理默认值、显式寻址、可读文本输出、短选项与 Tab 补全 |
| **Agent 集成**<br>Agent integration | 版本化 JSON 输出契约（`schema_version`）、`otagent schema` 命令自省、内置 MCP Server（stdio）、稳定错误码与退出码 |
| **默认只读**<br>Read-only by default | 写操作需 `--allow-write`，未授权在联网前拒绝；支持 `--dry-run`、`--verify` |
| **跨平台**<br>Cross-platform | 纯 Python 实现，无图形依赖，适用于服务器、容器与 CI |

---

## 安装

### 方式一：系统安装包（推荐，无需 Python 环境）

从 [GitHub Releases](https://github.com/jettzhan/otagent/releases) 页面下载对应平台的最新安装包。安装包内置 Python 运行时与全部依赖，安装后直接获得 `otagent` 命令。

**Debian / Ubuntu（`.deb`）**

```bash
# 按版本替换 VERSION，架构可选 amd64 / arm64
VERSION=0.1.0
wget "https://github.com/jettzhan/otagent/releases/download/v${VERSION}/otagent_${VERSION}_amd64.deb"
sudo apt install "./otagent_${VERSION}_amd64.deb"
```

**RHEL / Fedora / openSUSE（`.rpm`）**

```bash
# 架构可选 x86_64 / aarch64
VERSION=0.1.0
wget "https://github.com/jettzhan/otagent/releases/download/v${VERSION}/otagent-${VERSION}-1.x86_64.rpm"
sudo dnf install "./otagent-${VERSION}-1.x86_64.rpm"
# 使用 yum 的系统：sudo yum install ./otagent-${VERSION}-1.x86_64.rpm
```

**Windows（`.exe` 安装器 / `.zip` 便携版）**

从 [Releases](https://github.com/jettzhan/otagent/releases) 下载 `otagent-<version>-setup-x64.exe` 运行安装，或下载 `otagent-<version>-windows-x64.zip` 解压后直接使用。

安装布局与卸载：

- Linux 包安装到 `/opt/otagent/`，`/usr/bin/otagent` 为符号链接，文档位于 `/usr/share/doc/otagent/`
- 卸载：`sudo apt remove otagent`（Debian/Ubuntu）或 `sudo dnf remove otagent`（RHEL/Fedora）
- glibc 要求：amd64 需 glibc ≥ 2.35（Ubuntu 22.04+ / Debian 12+ / RHEL 9+）；arm64 需 glibc ≥ 2.39（Ubuntu 24.04+）

### 方式二：pip 安装

环境要求：Python 3.11+。

```bash
pip install otagent
```

从源码安装（开发用，在仓库根目录执行）：

```bash
pip install -e ".[dev]"
```

### 验证安装

```bash
otagent version
```

---

## 快速开始

```bash
# 规范形式（脚本 / agent）
otagent modbus read --host 10.0.0.5 --unit 1 hr:0 --count 2 --type u16

# 快捷形式（省略 read，面向工程师）
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2 -t u16
```

TTY 环境下的文本输出：

```text
target   modbus://10.0.0.5:502?unit=1
hr:0     u16  [230, 5]
```

管道或显式 `--format json` 时的输出：

```json
{"ok":true,"data":{"target":"modbus://10.0.0.5:502?unit=1","points":[{"selector":"hr:0","type":"u16","value":[230,5],"quality":"good","timestamp":"2026-12-31T11:27:00.123Z","source_timestamp":null}]},"error":null,"meta":{"schema_version":1,"command":"modbus.read","version":"0.1.0","duration_ms":12}}
```

---

## 能力矩阵

| 动词 | Modbus | OPC UA | BACnet | S7 | 说明 |
|---|:---:|:---:|:---:|:---:|---|
| `read` | ✓ | ✓ | ✓ | ✓ | 读取点位 |
| `write` | ✓ | ✓ | ✓ | ✓ | 写入点位，需 `--allow-write` |
| `browse` | – | ✓ | ✓ | ✓ | 浏览节点 / 对象 / 块 |
| `probe` | ✓ | ✓ | ✓ | ✓ | 连通性探测与设备识别 |
| `discover` | ✓ | ✓ | ✓ | – | 发现从站 / 端点 / 设备 |
| `watch` | ✓ | ✓ | ✓ | ✓ | 有界流式采样 |
| `call` | – | ✓ | – | – | 调用方法（OPC UA），需 `--allow-write` |

---

## 读取（read）

选择器（selector）为位置参数，按输入顺序返回。各协议选择器语法：

| 协议 | 选择器语法 | 示例 |
|---|---|---|
| Modbus | `(coil\|di\|hr\|ir):<地址>`，**0-based PDU 地址** | `hr:0`、`coil:3` |
| OPC UA | NodeId | `"ns=2;s=Temp"`、`i=2258` |
| BACnet | `<object-type>:<instance>/<property>` | `analog-input:1/present-value` |
| S7 | S7 绝对地址 | `DB1.DBD0`、`DB1.DBW4`、`DB1.DBX0.0`、`M0.0` |

```bash
# Modbus：读取一个 f32（2 个寄存器），CDAB 字序
otagent modbus -H 10.0.0.5 hr:0 -t f32 --layout cdab

# 多个点位
otagent modbus -H 10.0.0.5 hr:0 ir:2 coil:0

# OPC UA 多节点
otagent opcua -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp" "ns=2;s=Humidity"

# BACnet 同对象多属性
otagent bacnet -H 10.0.0.20 -D 100 analog-input:1/present-value analog-input:1/units

# S7
otagent s7 -H 10.0.0.30 --rack 0 --slot 1 DB1.DBD0 -t f32
```

- **类型**（`-t`）：`bool u8 i8 u16 i16 u32 i32 u64 i64 f32 f64 string raw`
- **数量**（`-n`）：每个选择器读取 N 个元素
- **字节序**：`--word-order`、`--byte-order` 或 `--layout abcd|cdab|badc|dcba`（仅 Modbus / S7）

逐点参数不同时使用 `--input points.json`：

```json
[
  {"selector": "hr:0", "type": "f32"},
  {"selector": "hr:2", "type": "u16", "count": 3}
]
```

```bash
otagent modbus -H 10.0.0.5 --input points.json
```

---

## 写入（write）：显式授权

写操作默认处于禁用状态（deny by default）：必须显式提供 `--allow-write`，否则在建立连接之前即返回错误。

```bash
$ otagent modbus write -H 10.0.0.5 hr:10 --value 25.5 -t f32
error: WRITE_NOT_ALLOWED — write requires --allow-write
hint: re-run with --allow-write: otagent modbus write --host 10.0.0.5 hr:10 --value 25.5 --type f32 --allow-write
# exit code 3
```

先执行 dry run（`--dry-run`）：仅校验参数并编码，不建立连接，无需 `--allow-write`：

```bash
$ otagent modbus write -H 10.0.0.5 --dry-run hr:10 --value 25.5 -t f32
dry-run  modbus://10.0.0.5:502?unit=1
hr:10    f32  25.5  (encoded 41cc0000)
```

正式写入（可用 `--verify` 回读校验）：

```bash
# Modbus
otagent modbus write -H 10.0.0.5 hr:10 --value 25.5 -t f32 --allow-write --verify

# OPC UA：selector 与 --value 按顺序一一配对
otagent opcua write -u opc.tcp://10.0.0.5:4840 --allow-write \
  "ns=2;s=Setpoint" "ns=2;s=Enabled" --value 42.5 --value true

# BACnet，指定优先级
otagent bacnet write -H 10.0.0.20 -D 100 --allow-write \
  analog-output:1/present-value --value 42.5 --priority 8

# S7
otagent s7 write -H 10.0.0.30 --allow-write DB1.DBD4 --value 42 -t i32
```

写入语义与安全保证：

- `--allow-write` 不提供短选项，也不允许被自动推断
- 写命令不自动重试；超过单次协议请求上限的写入不隐式拆分
- 批量写部分失败时逐项标记 `accepted: true/false/null`，整体返回 `PARTIAL_FAILURE`（退出码 4）
- `accepted: null` 表示连接中断导致结果未知，区别于成功（`true`）与失败（`false`）

---

## probe / browse / discover / watch

```bash
# 连通性探测与设备识别
otagent modbus probe -H 10.0.0.5
otagent s7 probe -H 10.0.0.30

# 浏览地址空间
otagent opcua browse -u opc.tcp://10.0.0.5:4840 --node "ns=2;s=Line1" --depth 1 --limit 50
otagent bacnet browse -H 10.0.0.20 -D 100 --filter temp
otagent s7 browse -H 10.0.0.30 --kind db

# 发现（探测范围必须显式指定）
otagent bacnet discover --broadcast 10.0.0.255 --timeout 3s
otagent modbus discover -H 10.0.0.5 --units 1-16
otagent opcua discover -u opc.tcp://10.0.0.5:4840

# 有界监视：--count 与 --duration 至少提供一个
otagent modbus watch -H 10.0.0.5 hr:0 -n 1 --interval 1s --count 5 --format ndjson
otagent opcua watch -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp" --duration 10s --format ndjson

# 调用方法（OPC UA）：--arg 为 {"type":"<类型名>","value":<值>}
otagent opcua call -u opc.tcp://10.0.0.5:4840 --allow-write \
  --object "ns=2;i=1001" --method "ns=2;i=1002" \
  --arg '{"type":"Int32","value":2}' --arg '{"type":"Int32","value":3}'
```

---

## Agent 集成

### 1. 命令自省：`otagent schema`

```bash
otagent schema              # 全部命令
otagent schema modbus.read  # 单个命令
```

每个命令条目包含：参数、默认值、选择器正则、响应结构、错误码、示例，以及是否修改设备、是否需要写许可。agent 仅凭该输出即可构造全部合法调用。

### 2. 输出契约

一次性命令配合 `--format json` 时，stdout 始终是一个 JSON 文档，四个顶层键固定：

```json
{
  "ok": true,
  "data": {},
  "error": null,
  "meta": {"schema_version": 1, "command": "modbus.read", "version": "0.1.0", "duration_ms": 12}
}
```

部分失败沿用同一信封：`ok: false`，已成功的数据保留在 `data` 中，失败点在各自条目中携带 `error`：

```json
{
  "ok": false,
  "data": {
    "target": "opc.tcp://10.0.0.5:4840",
    "points": [
      {"selector": "ns=2;s=Temp", "type": "Float", "value": 23.4, "quality": "good", "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": null},
      {"selector": "ns=2;s=Missing", "type": null, "value": null, "quality": "bad", "timestamp": "2026-12-31T11:27:00.123Z", "source_timestamp": null,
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

### 3. 退出码与错误码

| 退出码 | 含义 |
|---|---|
| 0 | 全部成功 |
| 1 | 运行期失败（见 `error.code`） |
| 2 | 用法 / 输入错误（含 `UNSUPPORTED`） |
| 3 | 被只读策略拒绝（`WRITE_NOT_ALLOWED`） |
| 4 | 部分成功（`PARTIAL_FAILURE`） |
| 130 | 被 SIGINT 中断 |

`error.code` 常用值：`INVALID_ARGUMENT`、`UNSUPPORTED`、`WRITE_NOT_ALLOWED`、`PARTIAL_FAILURE`、`CONNECTION_FAILED`、`AUTH_FAILED`、`TIMEOUT`、`PROTOCOL_ERROR`、`DEVICE_ERROR`、`NOT_FOUND`。协议原生错误码保留在 `error.details`。完整定义见 [规范第 9 节](docs/cli-spec.md#9-错误模型与退出码)。

### 4. MCP Server

```bash
# 默认仅注册只读工具：modbus_read、opcua_browse、s7_probe ...
otagent mcp

# 注册写工具：modbus_write、opcua_write、opcua_call ...
otagent mcp --allow-write

# 仅暴露指定协议
otagent mcp --protocols modbus,opcua
```

- 传输方式：stdio（stdout 仅用于 MCP 协议消息）
- 工具名：`<protocol>_<verb>`
- 入参：结构化 JSON；返回：与 CLI 相同的 JSON 信封
- 写工具仅在 `--allow-write` 或 `OTAGENT_MCP_ALLOW_WRITE=1` 时注册

MCP 客户端配置示例：

```json
{
  "mcpServers": {
    "otagent": {
      "command": "otagent",
      "args": ["mcp", "--protocols", "modbus,opcua"]
    }
  }
}
```

---

## Profiles：命名目标

将连接参数保存到 `~/.config/otagent/config.toml`：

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

通过 `--target` 引用，或以 `@<name>` 作为位置简写：

```bash
otagent modbus read --target plc1 hr:0 --count 2 --type u16
otagent @plc1 hr:0 -n 2 -t u16
otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write
otagent @plc1 probe

# 临时覆盖单个连接参数
otagent @plc1 --host 10.0.0.6 hr:0
```

- 优先级：命令行显式选项 > `--target`（名称或 URI）> 协议默认值
- 配置文件不接受明文密码；使用 `password_file`、`--password-stdin` 或环境变量 `OTAGENT_PASSWORD`
- 自定义配置路径：`OTAGENT_CONFIG=/path/to/my.toml`

---

## Shell 补全（Tab completion）

```bash
# 当前会话启用
eval "$(otagent completion bash)"
source <(otagent completion zsh)
otagent completion fish | source

# 持久安装
otagent completion install --shell auto
```

补全范围：协议、动词、当前命令的合法选项与枚举值、profile 名称、各协议选择器前缀与内置字典（BACnet 对象/属性、S7 区域记号），以及历史使用过的地址缓存。

设备级实时补全（live completion，如浏览 OPC UA 节点、BACnet 对象、S7 块）默认关闭：

```bash
OTAGENT_COMPLETE_LIVE=1 otagent ...
```

```toml
[completion]
live = true
```

实时补全的约束：只读、不扫描、不广播；单次硬超时 500ms；结果缓存 5 分钟；失败时静默回退到静态候选，不阻塞终端输入。

---

## 快捷写法（Shorthand syntax）

规范长命令是唯一的完整语法；快捷写法在解析阶段归一化为等价的规范调用，输出、错误与退出码完全一致。

| 快捷写法 | 等价的规范写法 |
|---|---|
| `otagent modbus -H 10.0.0.5 hr:0` | `otagent modbus read --host 10.0.0.5 hr:0` |
| `otagent @plc1 hr:0` | `otagent modbus read --target plc1 hr:0` |
| `otagent @plc1 write hr:10 --value 25.5 -t f32 --allow-write` | `otagent modbus write --target plc1 hr:10 --value 25.5 --type f32 --allow-write` |

- 仅 `read` 可省略动词；不会从参数推断写操作
- 短选项：`-H` host、`-p` port、`-U` unit、`-u` endpoint、`-D` device、`-r`/`-s` rack/slot、`-t` type、`-n` count、`-T` timeout、`-o` format、`-i` input、`-a` attribute、`-d` debug
- `--allow-write`、`--dry-run`、`--verify` 不提供短形式

---

## 连接参数与默认值

| 协议 | 必填参数 | 默认值 | 规范 URI |
|---|---|---|---|
| modbus | `--host` | port `502`，unit `1` | `modbus://host:502?unit=1` |
| opcua | `--endpoint` | security `none` | `opc.tcp://host:4840` |
| bacnet | `--host`、`--device` | port `47808` | `bacnet://host:47808?device=100` |
| s7 | `--host` | port `102`，rack `0`，slot `1` | `s7://host:102?rack=0&slot=1` |

全局选项：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `--format auto\|json\|ndjson\|text` | `auto` | TTY 输出 `text`，非 TTY 输出 `json`（`watch` 为 `ndjson`） |
| `--timeout <duration>` | `5s` | 整条命令总超时 |
| `--retries <n>` | `0` | 仅只读动词接受 |
| `--debug` | 关 | 诊断信息输出到 stderr |
| `--pretty` | 关 | 仅 `json` / `ndjson`：缩进美化，默认紧凑 |
| `--help` / `--version` | – | 面向人类；机器可读定义请使用 `otagent schema` |

> 当前 OPC UA 实现仅支持 `--security none`（含匿名与用户名密码认证）；需要证书的安全策略会返回 `UNSUPPORTED`。

---

## 文档

- [使用指南（通俗版）](docs/guide.md) — 5 分钟上手、四协议速查、常用任务、常见坑、AI/MCP 接入
- [CLI 规范 v1](docs/cli-spec.md) — 命令语法、输出契约、错误模型、安全模型、MCP、补全
- `otagent --help`、`otagent schema`
- 演示：[CLI 四协议读写](docs/demo/otagent-demo.gif) · [Claude Code × MCP](docs/demo/claude-code-mcp.gif) · [实测记录](docs/demo/claude-code-mcp.md)

## 开发

```bash
pip install -e ".[dev]"
pytest
```

## 贡献

欢迎提交 Issue 与 Pull Request。

- 提交 Issue 前请先查阅规范与 `otagent schema` 输出
- 新增协议或动词不得改变现有动词、输出信封与错误码，仅允许兼容性增量
- 破坏性变更必须提升 `schema_version`
- 提交前请确保测试通过，并为新增行为补充测试

## 安全与免责声明

otagent 面向工业现场设备，写操作可能直接影响物理设备与生产过程。请始终先在测试环境或 `--dry-run` 下验证命令，并确保已获得相应操作授权；作者与贡献者不对因使用本工具造成的任何损失承担责任。

如发现安全问题，请不要公开提交 Issue，请通过仓库的私密渠道联系维护者。

## 许可证

[Apache License 2.0](LICENSE) © otagent contributors
