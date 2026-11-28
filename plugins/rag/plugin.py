"""Registers the rag connector + checks (entry point: evalcore.plugins → rag)."""

from evalcore.plugin_api import Plugin
from plugins.rag.checks import CASE_CHECKS, RUN_CHECKS
from plugins.rag.connector import RagHttpConnector

plugin = Plugin(
    name="rag", version="0.1.0", connector=RagHttpConnector(), checks=(*CASE_CHECKS, *RUN_CHECKS)
)
