"""Root Click group. Command modules attach their subcommands onto `cli`."""
from __future__ import annotations

import click

from server.sync_client import ProtocolMismatch


class _Cli(click.Group):
    def invoke(self, ctx: click.Context):
        try:
            return super().invoke(ctx)
        except ProtocolMismatch as exc:  # any command: say which side to update (#770)
            raise click.ClickException(str(exc))


@click.group(cls=_Cli)
def cli() -> None:
    """EmuSync — keep game saves in sync across your devices."""
