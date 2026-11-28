from typer.testing import CliRunner

from evalcore import testsets
from evalcore.cli import app
from evalcore.models import Case, TestSet

cli = CliRunner()


def _draft(ts_root):
    cases = [Case(id="a", source="llm"), Case(id="b", source="llm")]
    testsets.save_draft(TestSet(name="d", plugin="echo", cases=cases), ts_root)


def test_publish_refuses_unreviewed_with_exit_2(ts_root):
    _draft(ts_root)
    res = cli.invoke(app, ["testset", "publish", "d"])
    assert res.exit_code == 2 and "unreviewed" in res.output


def test_review_publish_show_fork_list(ts_root):
    _draft(ts_root)
    assert cli.invoke(app, ["testset", "review", "d"]).exit_code == 2  # needs --case/--all
    res = cli.invoke(app, ["testset", "review", "d", "--case", "a", "--by", "alice"])
    assert res.exit_code == 0 and "1/2 reviewed" in res.output
    cli.invoke(app, ["testset", "review", "d", "--all-after-reading", "--by", "alice"])
    res = cli.invoke(app, ["testset", "publish", "d"])
    assert res.exit_code == 0 and "published d@v1" in res.output
    res = cli.invoke(app, ["testset", "show", "d@1"])
    assert res.exit_code == 0 and "(verified)" in res.output and "reviewed by alice" in res.output
    assert cli.invoke(app, ["testset", "fork", "d"]).exit_code == 0
    res = cli.invoke(app, ["testset", "list"])
    assert "['v1']" in res.output and "draft: 2 cases" in res.output


def test_show_unknown_set_exit_2(ts_root):
    assert cli.invoke(app, ["testset", "show", "nope@1"]).exit_code == 2
