"""Registers the chat connector + checks (entry point: evalcore.plugins → chat)."""

from evalcore.plugin_api import Plugin
from plugins.chat.checks import CASE_CHECKS, RUN_CHECKS
from plugins.chat.connector import ChatConnector

plugin = Plugin(
    name="chat", version="0.1.0", connector=ChatConnector(), checks=(*CASE_CHECKS, *RUN_CHECKS)
)
