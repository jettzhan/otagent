"""Shared fixtures: in-process protocol simulators and CLI runner."""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_tcp(port: int, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"port {port} did not open")


def run_thread(coro_factory) -> None:
    """Run an asyncio server coroutine in a daemon thread and swallow teardown noise."""
    try:
        asyncio.run(coro_factory())
    except (RuntimeError, asyncio.CancelledError):
        pass


def run_cli(args: list[str], env: dict[str, str] | None = None, input_text: str | None = None, timeout: float = 30.0):
    full_env = os.environ.copy()
    full_env.pop("OTAGENT_CONFIG", None)
    full_env.pop("OTAGENT_PASSWORD", None)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "otagent", *args],
        capture_output=True,
        text=True,
        env=full_env,
        input=input_text,
        timeout=timeout,
    )


def parse_json(proc) -> dict:
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - debugging aid
        raise AssertionError(f"stdout is not JSON: {proc.stdout!r}\nstderr: {proc.stderr!r}") from exc


# ---------------------------------------------------------------- Modbus

def _modbus_registers(unit_offset: int) -> list[int]:
    hr = [0] * 500
    # f32 25.5 at 0..1 (big endian ABCD)
    hr[0], hr[1] = struct.unpack(">HH", struct.pack(">f", 25.5))
    hr[2] = 230 + unit_offset
    hr[3] = 5
    # f32 25.5 stored as CDAB wire order at 50..51: 00 00 41 cc
    hr[50], hr[51] = 0x0000, 0x41CC
    # f32 25.5 stored as DCBA wire order at 52..53: 00 00 cc 41
    hr[52], hr[53] = 0x0000, 0xCC41
    for i in range(130):
        hr[200 + i] = i
    return hr


@pytest.fixture(scope="session")
def modbus_server():
    from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext
    from pymodbus.server import StartTcpServer

    port = free_port()
    coils = [1, 0, 1, 1] + [0] * 196
    di = [0, 1, 1, 0] + [0] * 196
    ir = [100 + i for i in range(100)]

    def slave(offset: int):
        return ModbusSlaveContext(
            di=ModbusSequentialDataBlock(0, list(di)),
            co=ModbusSequentialDataBlock(0, list(coils)),
            hr=ModbusSequentialDataBlock(0, _modbus_registers(offset)),
            ir=ModbusSequentialDataBlock(0, list(ir)),
            zero_mode=True,
        )

    context = ModbusServerContext(slaves={1: slave(0), 2: slave(700)}, single=False)
    thread = threading.Thread(
        target=StartTcpServer,
        kwargs={"context": context, "address": ("127.0.0.1", port)},
        daemon=True,
    )
    thread.start()
    wait_tcp(port)
    yield {"host": "127.0.0.1", "port": port}
    # daemon thread exits with the process


# ---------------------------------------------------------------- OPC UA

@pytest.fixture(scope="session")
def opcua_server():
    from asyncua import Server, ua
    from asyncua.common.manage_nodes import create_method_with_id, create_object_with_id, create_variable_with_id

    port = free_port()
    info: dict = {}
    ready = threading.Event()

    async def run():
        loop = asyncio.get_running_loop()
        server = Server()
        await server.init()
        server.set_endpoint(f"opc.tcp://127.0.0.1:{port}/otagent/")
        idx = await server.register_namespace("http://otagent.test/ua")
        objs = server.nodes.objects

        dev = await create_object_with_id(objs, ua.NodeId("Line1", idx), ua.QualifiedName("Line1", idx))
        temp = await create_variable_with_id(dev, ua.NodeId("Temp", idx), ua.QualifiedName("Temp", idx), ua.Variant(21.5, ua.VariantType.Float))
        await temp.set_writable(True)
        enabled = await create_variable_with_id(dev, ua.NodeId("Enabled", idx), ua.QualifiedName("Enabled", idx), ua.Variant(True, ua.VariantType.Boolean))
        await enabled.set_writable(True)
        label = await create_variable_with_id(dev, ua.NodeId("Label", idx), ua.QualifiedName("Label", idx), ua.Variant("abc", ua.VariantType.String))
        await label.set_writable(True)
        count = await create_variable_with_id(dev, ua.NodeId("Count", idx), ua.QualifiedName("Count", idx), ua.Variant(5, ua.VariantType.Int32))
        await count.set_writable(True)
        sub = await create_object_with_id(dev, ua.NodeId("Sub", idx), ua.QualifiedName("Sub", idx))
        nested = await create_variable_with_id(sub, ua.NodeId("Nested", idx), ua.QualifiedName("Nested", idx), ua.Variant(7.5, ua.VariantType.Double))
        await nested.set_writable(True)

        async def add(parent, a, b):
            return [ua.Variant(a.Value + b.Value, ua.VariantType.Int32)]

        addn = await create_method_with_id(
            dev, ua.NodeId("Add", idx), ua.QualifiedName("Add", idx), add,
            [ua.Argument(Name="a", DataType=ua.NodeId(ua.ObjectIds.Int32), ValueRank=-1),
             ua.Argument(Name="b", DataType=ua.NodeId(ua.ObjectIds.Int32), ValueRank=-1)],
            [ua.Argument(Name="result", DataType=ua.NodeId(ua.ObjectIds.Int32), ValueRank=-1)],
        )
        info.update(
            loop=loop, server=server, endpoint=f"opc.tcp://127.0.0.1:{port}/otagent/",
            dev=dev.nodeid.to_string(), temp=temp.nodeid.to_string(), enabled=enabled.nodeid.to_string(),
            label=label.nodeid.to_string(), count=count.nodeid.to_string(), sub=sub.nodeid.to_string(),
            nested=nested.nodeid.to_string(), add=addn.nodeid.to_string(), ns=idx,
        )
        await server.start()
        ready.set()
        await asyncio.Future()

    thread = threading.Thread(target=run_thread, args=(run,), daemon=True)
    thread.start()
    assert ready.wait(10), "OPC UA server failed to start"
    yield info
    fut = asyncio.run_coroutine_threadsafe(info["server"].stop(), info["loop"])
    try:
        fut.result(timeout=5)
    except Exception:
        pass
    info["loop"].call_soon_threadsafe(info["loop"].stop)


# ---------------------------------------------------------------- S7

@pytest.fixture(scope="session")
def s7_server():
    import snap7
    from snap7.server import Server

    port = free_port()
    stop = threading.Event()
    srv = Server(log=False)
    srv.create()

    pe = bytearray(32)
    pe[0] = 0x05  # I0.0=1, I0.2=1
    pa = bytearray([100 + i for i in range(32)])
    mk = bytearray(100)
    mk[0:4] = struct.pack(">i", 12345)
    mk[4:8] = struct.pack(">f", 25.5)
    mk[8:10] = struct.pack(">h", -1234)
    mk[10:12] = struct.pack(">H", 60000)
    db = bytearray(64)
    db[0:4] = struct.pack(">i", 12345)
    db[4:8] = struct.pack(">f", 25.5)
    db[8:10] = struct.pack(">h", -1234)
    db[10:12] = struct.pack(">H", 60000)
    db[12:16] = struct.pack(">I", 1000000)
    db[16:20] = struct.pack(">f", 25.5)
    db[20] = 0x41
    db[21] = 0x42
    db[22] = 0x43
    db[23] = 0x44
    db[24] = 0x01
    db[27:30] = b"S7!"
    def _c(buf):
        return (ctypes.c_uint8 * len(buf))(*buf)

    ctypes_bufs = [_c(pe), _c(pa), _c(mk), _c(db)]
    srv.register_area(snap7.SrvArea.PE, 0, ctypes_bufs[0])
    srv.register_area(snap7.SrvArea.PA, 0, ctypes_bufs[1])
    srv.register_area(snap7.SrvArea.MK, 0, ctypes_bufs[2])
    srv.register_area(snap7.SrvArea.DB, 1, ctypes_bufs[3])

    def serve():
        srv.start(port)
        while not stop.is_set():
            time.sleep(0.1)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    wait_tcp(port)
    yield {"host": "127.0.0.1", "port": port}
    stop.set()
    try:
        srv.stop()
        srv.destroy()
    except Exception:
        pass


# ---------------------------------------------------------------- BACnet

@pytest.fixture(scope="session")
def bacnet_server():
    from bacpypes3.app import Application
    from bacpypes3.argparse import SimpleArgumentParser
    from bacpypes3.object import AnalogInputObject, AnalogOutputObject

    port = free_port()
    info: dict = {}
    ready = threading.Event()

    async def run():
        loop = asyncio.get_running_loop()
        args = SimpleArgumentParser().parse_args([
            "--name", "srv", "--instance", "1234", "--address", f"127.0.0.1:{port}", "--vendoridentifier", "999",
        ])
        app = Application.from_args(args)
        app.add_object(AnalogInputObject(objectIdentifier=("analogInput", 1), objectName="AI-1", presentValue=21.5, units="degreesCelsius"))
        app.add_object(AnalogInputObject(objectIdentifier=("analogInput", 2), objectName="AI-2", presentValue=7.25))
        app.add_object(AnalogOutputObject(objectIdentifier=("analogOutput", 1), objectName="AO-1", presentValue=0.0))
        info.update(loop=loop, app=app)
        ready.set()
        await asyncio.Future()

    thread = threading.Thread(target=run_thread, args=(run,), daemon=True)
    thread.start()
    assert ready.wait(10), "BACnet server failed to start"
    time.sleep(0.2)
    yield {"host": "127.0.0.1", "port": port, "device": 1234}
    try:
        info["app"].close()
    except Exception:
        pass
    info["loop"].call_soon_threadsafe(info["loop"].stop)
