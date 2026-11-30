"""Plugin discovery via the "evalcore.plugins" entry-point group.

The core never imports a plugin by name: it only ever sees what the entry points expose."""

import logging
from importlib.metadata import entry_points

from evalcore.plugin_api import Plugin

ENTRY_POINT_GROUP = "evalcore.plugins"


class PluginNotFound(LookupError):
    pass


def discover() -> dict[str, Plugin]:
    """Load every registered plugin. An entry point may expose a Plugin or a factory for one."""
    found: dict[str, Plugin] = {}
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        obj = ep.load()
        plugin = obj() if callable(obj) and not isinstance(obj, Plugin) else obj
        if not isinstance(plugin, Plugin):
            raise TypeError(f"entry point {ep.name!r} did not provide a Plugin (got {type(obj)})")
        if plugin.name != ep.name:
            raise TypeError(f"entry point {ep.name!r} provides plugin named {plugin.name!r}")
        found[ep.name] = plugin
    return found


EXTENSION_GROUP = "evalcore.extensions"


def extensions() -> list:
    """Read-only API extensions ("evalcore.extensions"): each entry point is a factory
    `(engine) -> APIRouter`. Like plugins, the core never imports one by name.

    An extension is optional: one that fails to load is logged and skipped, so it can never
    stop the core from starting (plugins, by contrast, fail loudly)."""
    found = []
    for ep in entry_points(group=EXTENSION_GROUP):
        try:
            found.append((ep.name, ep.load()))
        except Exception:  # noqa: BLE001 - optional component; the error is logged in full
            logging.getLogger("evalcore").exception("extension %r not loaded", ep.name)
    return found


READ_ONLY_METHODS = frozenset({"GET", "HEAD"})


def check_read_only(name: str, router) -> None:
    """Refuse an extension that registers anything but GET/HEAD: extensions are mounted
    behind the read permission only, so a write route would bypass the write roles."""
    for route in router.routes:
        extra = set(getattr(route, "methods", None) or {"?"}) - READ_ONLY_METHODS
        if extra:
            raise RuntimeError(
                f"extension {name!r} route {getattr(route, 'path', route)} uses {sorted(extra)}: "
                "extensions are read-only"
            )


def get_plugin(name: str) -> Plugin:
    plugins = discover()
    if name not in plugins:
        raise PluginNotFound(f"plugin {name!r} not registered; available: {sorted(plugins)}")
    return plugins[name]
