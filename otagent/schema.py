"""`otagent schema` builder."""

from __future__ import annotations

from typing import Any

from otagent import SCHEMA_VERSION, __version__
from otagent.core.errors import OtagError
from otagent.core.spec import all_commands, command_ids, get_command


def build_schema(ids: list[str] | None = None) -> dict[str, Any]:
    if ids:
        commands = []
        for cid in ids:
            try:
                commands.append(get_command(cid))
            except KeyError:
                raise OtagError(
                    "INVALID_ARGUMENT",
                    f"unknown command id: {cid!r}",
                    hint="Available commands: " + ", ".join(command_ids()) + ". Run `otagent schema` for all commands.",
                ) from None
    else:
        commands = all_commands()
    return {
        "schema_version": SCHEMA_VERSION,
        "otagent_version": __version__,
        "commands": commands,
    }
