"""`evalcore run` exit codes with a stub plugin: 0 certified, 1 not, 2 config error."""

import json

from typer.testing import CliRunner

from evalcore.cli import app
from evalcore.models import Case

cli = CliRunner()


def _run(*extra):
    return cli.invoke(
        app, ["run", "--plugin", "fake", "--set", "s", "--target", "http://stub", *extra]
    )


def test_exit_0_when_certified(stub_plugin_env, publish_set, tmp_path):
    publish_set("s", "fake", [Case(id="a", input={"x": 1}), Case(id="b", input={})])
    out = tmp_path / "rep.json"
    res = _run("--out", str(out))
    assert res.exit_code == 0, res.output
    assert "CERTIFIED" in res.output and "x_positive" in res.output
    assert "latency_ms: p50=" in res.output
    rep = json.loads(out.read_text())
    assert rep["certified"] is True and rep["run"]["testset_checksum"]


def test_exit_1_when_not_certified(stub_plugin_env, publish_set):
    publish_set("s", "fake", [Case(id="a", input={"x": 1}), Case(id="b", input={"x": -1})])
    res = _run()
    assert res.exit_code == 1, res.output
    assert "NOT CERTIFIED" in res.output and "blocked by: x_positive" in res.output


def test_exit_2_on_config_errors(stub_plugin_env, publish_set, tmp_path):
    res = _run()  # no published set
    assert res.exit_code == 2 and "no published versions" in res.output
    publish_set("s", "fake", [Case(id="a", input={"x": 1})])
    bad = cli.invoke(app, ["run", "--plugin", "nope", "--set", "s", "--target", "http://x"])
    assert bad.exit_code == 2 and "not registered" in bad.output
    res = _run("--thresholds", str(tmp_path / "missing.yaml"))
    assert res.exit_code == 2 and "not found" in res.output
    res = cli.invoke(app, ["run", "--plugin", "fake", "--set", "s@9", "--target", "http://x"])
    assert res.exit_code == 2


def test_plugins_command(stub_plugin_env):
    res = cli.invoke(app, ["plugins"])
    assert res.exit_code == 0 and "fake v0.0.1" in res.output
