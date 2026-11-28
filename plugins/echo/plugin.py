"""Registers the echo connector + checks (entry point: evalcore.plugins → echo)."""

from evalcore.plugin_api import Plugin
from plugins.echo.checks import body_contains, status_ok
from plugins.echo.connector import HttpGetConnector

plugin = Plugin(
    name="echo",
    version="0.1.0",
    connector=HttpGetConnector(),
    checks=(status_ok, body_contains),
)
