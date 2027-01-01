# otagent

**简体中文** | [English](README.en.md)

**面向 AI agent 的工业协议 CLI。** 用一套统一命令模型覆盖 Modbus、OPC UA、BACnet 与 S7：稳定 JSON 输出、默认只读、内置 MCP Server。

![protocols](https://img.shields.io/badge/protocols-Modbus%20%C2%B7%20OPC%20UA%20%C2%B7%20BACnet%20%C2%B7%20S7-blue)
![output](https://img.shields.io/badge/output-versioned%20JSON%20contract-informational)
![safety](https://img.shields.io/badge/safety-read--only%20by%20default-success)
![mcp](https://img.shields.io/badge/MCP-stdio-blueviolet)
![license](https://img.shields.io/badge/license-Apache--2.0-blue)

[使用指南](docs/guide.md) · [CLI 规范](docs/cli-spec.md)

```bash
otagent modbus -H 10.0.0.5 -U 1 hr:0 -n 2
otagent opcua   -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"
otagent bacnet  -H 10.0.0.20 -D 100 analog-input:1/present-value
otagent s7      -H 10.0.0.30 DB1.DBD0 -t f32
```

<p align="center">
  <img src="docs/demo/otagent-demo.gif" alt="CLI 四协议读写" width="48%">
  <img src="docs/demo/claude-code-mcp.gif" alt="Claude Code × otagent MCP" width="48%">
</p>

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

## 能力矩阵

| 动词 | Modbus | OPC UA | BACnet | S7 | 说明 |
|---|:---:|:---:|:---:|:---:|---|
| `read` | ✓ | ✓ | ✓ | ✓ | 读取点位 |
| `write` | ✓ | ✓ | ✓ | ✓ | 写入点位，需 `--allow-write` |
| `browse` | – | ✓ | ✓ | ✓ | 浏览节点 / 对象 / 块 |
| `probe` | ✓ | ✓ | ✓ | ✓ | 连通性探测 |
| `discover` | ✓ | ✓ | ✓ | – | 发现从站 / 端点 / 设备 |
| `watch` | ✓ | ✓ | ✓ | ✓ | 有界流式采样 |
| `call` | – | ✓ | – | – | 调用方法（OPC UA），需 `--allow-write` |

## 使用

```bash
# 读取（可省略 read；各协议短选项 -H/-u/-D/-t）
otagent modbus -H 10.0.0.5 -U 1 hr:0 -t f32 --layout cdab
otagent opcua -u opc.tcp://10.0.0.5:4840 "ns=2;s=Temp"
otagent bacnet -H 10.0.0.20 -D 100 analog-input:1/present-value
otagent s7 -H 10.0.0.30 --rack 0 --slot 1 DB1.DBD0 -t f32

# 写入默认拒绝，需显式授权
otagent modbus write -H 10.0.0.5 hr:10 --value 25.5 -t f32 --allow-write --verify

# 探测 / 浏览 / 监视
otagent modbus probe -H 10.0.0.5
otagent opcua browse -u opc.tcp://10.0.0.5:4840 --node "ns=2;s=Line1" --depth 1
otagent modbus watch -H 10.0.0.5 hr:0 --interval 1s --count 5 --format ndjson

# Agent 集成
otagent schema              # 命令自省，输出完整参数与响应契约
otagent mcp                 # MCP Server（stdio，默认仅只读工具）
otagent mcp --allow-write   # 注册写工具
```

## 输出契约

`--format json` 下 stdout 始终是固定四键的 JSON 文档：

```json
{"ok":true,"data":{},"error":null,"meta":{"schema_version":1,"command":"modbus.read","version":"0.1.0","duration_ms":12}}
```

退出码：`0` 成功 · `1` 运行期失败 · `2` 用法错误 · `3` 只读策略拒绝 · `4` 部分成功 · `130` SIGINT。

MCP 客户端配置：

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

## 更多

- [使用指南](docs/guide.md) — 四协议速查、常用任务、AI/MCP 接入
- [CLI 规范](docs/cli-spec.md) — 完整语法、输出契约、错误模型
- Profiles、Shell 补全、`otagent schema` 等详见文档

## 开发与许可

```bash
pip install -e ".[dev]"
pytest
```

[Apache License 2.0](LICENSE) © otagent contributors
