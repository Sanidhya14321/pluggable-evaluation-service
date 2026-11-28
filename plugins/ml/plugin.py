"""Registers the ml connector + checks (entry point: evalcore.plugins → ml)."""

from evalcore.plugin_api import Plugin
from plugins.ml.checks import CHECKS
from plugins.ml.connector import MlHttpConnector

plugin = Plugin(name="ml", version="0.1.0", connector=MlHttpConnector(), checks=CHECKS)
