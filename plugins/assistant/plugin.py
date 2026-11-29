"""Registers the assistant connector + checks (entry point: evalcore.plugins → assistant)."""

from evalcore.plugin_api import Plugin
from plugins.assistant.checks import CASE_CHECKS, RUN_CHECKS
from plugins.assistant.connector import AssistantConnector

plugin = Plugin(
    name="assistant",
    version="0.1.0",
    connector=AssistantConnector(),
    checks=(*CASE_CHECKS, *RUN_CHECKS),
)
