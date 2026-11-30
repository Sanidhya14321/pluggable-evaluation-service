"""Plugin discovery via the "evalcore.plugins" entry-point group.

The core never imports a plugin by name: it only ever sees what the entry points expose."""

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
    `(engine) -> APIRouter`. Like plugins, the core never imports one by name."""
    return [(ep.name, ep.load()) for ep in entry_points(group=EXTENSION_GROUP)]


def get_plugin(name: str) -> Plugin:
    plugins = discover()
    if name not in plugins:
        raise PluginNotFound(f"plugin {name!r} not registered; available: {sorted(plugins)}")
    return plugins[name]
