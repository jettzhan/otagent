import textwrap
from pathlib import Path

from tests.conftest import run_cli


def _complete(*words):
    proc = run_cli(["__complete", *words])
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert lines and lines[-1].startswith(":")
    directive = int(lines[-1][1:])
    cands = [l.split("\t", 1)[0] for l in lines[:-1]]
    descs = {l.split("\t", 1)[0]: l.split("\t", 1)[1] for l in lines[:-1] if "\t" in l}
    return cands, descs, directive


def _config(tmp_path: Path) -> str:
    cfg = tmp_path / "config.toml"
    cfg.write_text(textwrap.dedent("""
        [targets.plc1]
        protocol = "modbus"
        host = "10.0.0.5"
        unit = 1

        [targets.ua1]
        protocol = "opcua"
        endpoint = "opc.tcp://10.0.0.5:4840"
    """), encoding="utf-8")
    return str(cfg)


def test_root_completion(tmp_path):
    env = {"OTAGENT_CONFIG": _config(tmp_path)}
    cands, descs, directive = _complete("", env=env) if False else _complete("")
    # root without config still lists protocols and commands
    for c in ("modbus", "opcua", "bacnet", "s7", "schema", "mcp", "completion", "version"):
        assert c in cands
    assert directive == 4
    proc = run_cli(["__complete", ""], env=env)
    root = [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]]
    assert "@plc1" in root and "@ua1" in root
    # prefix filtering
    cands, _, _ = _complete("mo")
    assert cands == ["modbus"]
    # profile completion
    proc = run_cli(["__complete", "@"], env=env)
    assert any(l.startswith("@plc1\t") and "modbus" in l for l in proc.stdout.splitlines())


def test_protocol_and_verb_completion(tmp_path):
    env = {"OTAGENT_CONFIG": _config(tmp_path)}
    cands, _, _ = _complete("modbus", "")
    assert {"read", "write", "probe", "discover", "watch"} <= set(cands)
    assert "browse" not in cands and "coil:" in cands and "hr:" in cands
    proc = run_cli(["__complete", "modbus", ""], env=env)
    lines = [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]]
    assert "@plc1" in lines and "@ua1" not in lines
    cands, _, _ = _complete("opcua", "")
    assert "call" in cands and "browse" in cands and "coil:" not in cands
    cands, _, _ = _complete("s7", "")
    assert "browse" in cands and "discover" not in cands and "DB" in cands


def test_flag_and_value_completion():
    cands, descs, directive = _complete("modbus", "read", "--")
    assert "--type" in cands and "--count" in cands and "--include-raw" in cands
    assert "--verify" not in cands and "--allow-write" not in cands
    assert descs["--type"] == "Data type"
    cands, _, _ = _complete("modbus", "read", "--type", "")
    assert "f32" in cands and "raw" in cands
    cands, _, _ = _complete("modbus", "read", "--format", "")
    assert cands == ["auto", "json", "ndjson", "text"]
    cands, _, _ = _complete("modbus", "watch", "--format", "")
    assert cands == ["auto", "ndjson", "text"]
    cands, _, _ = _complete("modbus", "read", "--layout", "")
    assert cands == ["abcd", "cdab", "badc", "dcba"]
    cands, _, _ = _complete("modbus", "read", "--type", "f")
    assert cands == ["f32", "f64"]
    # = forms
    cands, _, _ = _complete("modbus", "read", "--format=j")
    assert cands == ["json"]
    # input enables file completion
    cands, _, directive = _complete("modbus", "read", "--input", "")
    assert cands == [] and directive == 0
    # already-used non-repeatable flag is not suggested again
    cands, _, _ = _complete("modbus", "read", "--type", "f32", "--")
    assert "--type" not in cands
    cands, _, _ = _complete("modbus", "write", "--")
    assert "--value" in cands and "--allow-write" in cands and "--dry-run" in cands
    cands, _, _ = _complete("bacnet", "write", "--priority", "")
    assert "8" in cands and "16" in cands
    cands, _, _ = _complete("s7", "browse", "--kind", "")
    assert cands == ["db", "fb", "fc", "all"]


def test_selector_and_meta_completion(tmp_path):
    env = {"OTAGENT_CONFIG": _config(tmp_path)}
    cands, _, _ = _complete("bacnet", "")
    assert "analog-input:" in cands and "device:" in cands
    proc = run_cli(["__complete", "schema", ""])
    lines = [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]]
    assert "modbus.read" in lines and "opcua.call" in lines
    proc = run_cli(["__complete", "completion", ""])
    assert [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]] == ["bash", "zsh", "fish", "install"]
    proc = run_cli(["__complete", "completion", "install", "--shell", ""])
    assert [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]] == ["auto", "bash", "zsh", "fish"]
    proc = run_cli(["__complete", "@plc1", ""], env=env)
    lines = [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]]
    assert "write" in lines and "hr:" in lines


def test_history_cache_and_no_live_network(tmp_path, modbus_server):
    cfg = tmp_path / "config.toml"
    cfg.write_text(textwrap.dedent(f"""
        [targets.plc1]
        protocol = "modbus"
        host = "{modbus_server['host']}"
        port = {modbus_server['port']}
        unit = 1
    """), encoding="utf-8")
    cache_home = tmp_path / "cache"
    env = {"OTAGENT_CONFIG": str(cfg), "XDG_CACHE_HOME": str(cache_home)}
    # successful read populates history for the profile target
    proc = run_cli(["@plc1", "hr:2", "--format", "json"], env=env)
    assert proc.returncode == 0
    cached = list((cache_home / "otagent" / "complete").glob("modbus-*.json"))
    assert cached and "hr:2" in cached[0].read_text(encoding="utf-8")
    proc = run_cli(["__complete", "@plc1", "hr:"], env=env)
    lines = [l.split("\t", 1)[0] for l in proc.stdout.strip().splitlines()[:-1]]
    assert "hr:2" in lines
    # default completion has zero network side effects: run against an unreachable target
    cfg2 = tmp_path / "config2.toml"
    cfg2.write_text(textwrap.dedent("""
        [targets.dead]
        protocol = "modbus"
        host = "192.0.2.1"
        port = 1
    """), encoding="utf-8")
    proc = run_cli(["__complete", "@dead", "hr:"], env={"OTAGENT_CONFIG": str(cfg2), "XDG_CACHE_HOME": str(cache_home)}, timeout=10)
    assert proc.returncode == 0


def test_completion_scripts_and_install(tmp_path):
    for shell, marker in (("bash", "complete -o default -F _otagent_complete otagent"), ("zsh", "#compdef otagent"), ("fish", "complete -c otagent")):
        proc = run_cli(["completion", shell])
        assert proc.returncode == 0 and marker in proc.stdout
    env = {"HOME": str(tmp_path / "home"), "XDG_DATA_HOME": str(tmp_path / "data"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    proc = run_cli(["completion", "install", "--shell", "bash"], env=env)
    assert proc.returncode == 0
    dest = tmp_path / "data" / "bash-completion" / "completions" / "otagent"
    assert dest.exists() and "_otagent_complete" in dest.read_text(encoding="utf-8")
    # idempotent
    proc = run_cli(["completion", "install", "--shell", "bash"], env=env)
    assert proc.returncode == 0
    proc = run_cli(["completion", "install", "--shell", "zsh"], env=env)
    assert (tmp_path / "data" / "zsh" / "site-functions" / "_otagent").exists()
    proc = run_cli(["completion", "install", "--shell", "fish"], env=env)
    assert (tmp_path / "config" / "fish" / "completions" / "otagent.fish").exists()
