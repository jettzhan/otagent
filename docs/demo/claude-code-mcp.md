# Claude Code × otagent MCP 实测记录

用 Claude Code 通过 MCP 直接调用 otagent，验证“自然语言 → 工具选择 → 协议读写 → 结果核验”的完整链路。设备为本地运行的 NexIoT-Simulator。

## 接入配置

```json
{
  "mcpServers": {
    "otagent": {
      "command": "/path/to/otagent",
      "args": ["mcp", "--allow-write"]
    }
  }
}
```

启动后 Claude Code 显示 `otagent` MCP 为 `connected`，按 `tools/list` 加载 18 个工具（`modbus_*`、`opcua_*`、`bacnet_*`、`s7_*`）。去掉 `--allow-write` 时只有 14 个只读工具，写工具不会出现在工具列表中。

复现命令：

```bash
claude -p "<自然语言问题>" \
  --mcp-config /tmp/otagent-mcp.json --strict-mcp-config \
  --allowedTools "mcp__otagent__modbus_read,mcp__otagent__s7_read,mcp__otagent__opcua_read,mcp__otagent__opcua_write,mcp__otagent__bacnet_read" \
  --output-format stream-json --verbose
```

## 场景 1：单点读取（Modbus float32）

**用户**

> 帮我查一下 127.0.0.1 的 Modbus 保持寄存器 1 的值，用 float32 解析。

**Claude Code 发起的 MCP 调用**

```json
{
  "name": "mcp__otagent__modbus_read",
  "arguments": {
    "host": "127.0.0.1",
    "selectors": ["hr:1"],
    "type": "f32",
    "include_raw": true
  }
}
```

**otagent 返回（截取关键字段）**

```json
{
  "ok": true,
  "data": {
    "target": "modbus://127.0.0.1:502?unit=1",
    "points": [
      {"selector": "hr:1", "type": "f32", "value": 10, "quality": "good", "raw": "41200000"}
    ]
  },
  "meta": {"schema_version": 1, "command": "modbus.read"}
}
```

**Claude 回答（原文摘录）**

> 已从 `127.0.0.1:502`（unit 1）读取保持寄存器 `hr:1`，并按 `f32` 解析：
> - **值：`10.0`**（float32）
> - 原始字节：`41 20 00 00`（大端序 ABCD）
> - 质量：good

模型自行决定了 `selectors=["hr:1"]`、`type="f32"`、`include_raw=true`，并主动提示了 0-based/1-based 寻址可能存在的歧义。

## 场景 2：多协议读取 + OPC UA 写入与二次核验

**用户**

> 请通过 otagent 的 MCP 工具完成以下操作，不要自己手算协议值：
> 1. 读取 127.0.0.1 的 S7 PLC 中 DB1.DBD4 的 float32 值；
> 2. 读取 OPC UA 模拟器 opc.tcp://127.0.0.1:53530 中节点 ns=3;i=1005 的当前值；
> 3. 把该节点写成 12 并回读确认；
> 4. 读取 BACnet 设备 1234 上 analog-input:0 的 present-value；
> 5. 最后用 Markdown 表格汇总：协议、点位、结果。

**Claude Code 实际的 MCP 调用序列**

| 步骤 | 工具 | 参数（关键部分） | 结果 |
|---|---|---|---|
| 1 | `s7_read` | `host=127.0.0.1`, `selectors=["DB1.DBD4"]`, `type=f32` | `25.5` |
| 2 | `opcua_read` | `endpoint=opc.tcp://127.0.0.1:53530`, `selectors=["ns=3;i=1005"]` | `19`（Int32） |
| 3 | `bacnet_read` | `host=127.0.0.1`, `device=1234`, `selectors=["analog-input:0/present-value"]` | `22.5` |
| 4 | `opcua_write` | `selectors=["ns=3;i=1005"]`, `value=[12]`, `verify=true` | `accepted=true, verified=true, readback=12` |
| 5 | `opcua_read` | 同上 | `19`（Int32） |
| 6 | `opcua_write`（再次尝试） | 同上 | `accepted=true, verified=true, readback=12` |
| 7 | `opcua_read` | 同上 | 仍为 `19`（Int32） |

写入时 otagent 已在工具内部完成回读校验（`verified=true`），但 Claude 没有就此下结论，而是继续独立回读两次，发现值回到 19。

**Claude 最终回答（原文摘录）**

> | 协议 | 点位 | 结果 |
> |---|---|---|
> | S7 | `127.0.0.1` / `DB1.DBD4`（f32） | **25.5**（quality: good） |
> | OPC UA | `opc.tcp://127.0.0.1:53530` / `ns=3;i=1005`（Int32） | 初读值 **19**（quality: good） |
> | OPC UA 写入 | `ns=3;i=1005` → `12` | 写入被接受；工具内 `verify` 回读为 **12**，但随后两次独立 `opcua_read` 均返回 **19**，写入值未在服务端保持 |
> | BACnet | `127.0.0.1` / device `1234` / `analog-input:0/present-value`（real） | **22.5**（quality: good） |
>
> 说明：OPC UA 节点的写入调用返回 `accepted=true, verified=true, readback=12`，但紧接着的独立回读以及再次写入后的回读都显示值为 19（source_timestamp 持续更新），因此**无法确认 12 已持久生效**——可能是模拟器周期性刷新/覆盖该节点，或写入仅作用于缓存。

## 这条链路体现了什么

- **自然语言 → 结构化工具参数**：Claude 自己完成协议选择、NodeId/点位映射、`type=f32`、`verify=true` 等参数组装，无需用户写命令。
- **多协议连续编排**：在同一个会话里顺序调用 S7、OPC UA、BACnet 工具并汇总结果。
- **结果二次核验与异常发现**：不盲信 `verified=true`，通过独立回读发现模拟器 1s 同步循环把值从 12 覆盖回 19，并明确标注“无法确认持久生效”。对应 NexIoT-Simulator 文档中“外部写入会被 1s 同步循环覆盖”的行为。
- **契约稳定**：所有工具返回统一的 `ok/data/error/meta` JSON 信封，模型可据此确定性判断成功、部分失败与原始值。
