import pytest

from rig import __version__
from rig.__main__ import main


def test_main_without_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "hover failover kit" in capsys.readouterr().out


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_limit_overrides_are_checked(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "gauntlet", "--limit", "bogus=1"]) == 2
    assert "expected NAME=VALUE" in capsys.readouterr().err
    assert main(["run", "gauntlet", "--limit", "takeover_ms=fast"]) == 2
    assert "not a number" in capsys.readouterr().err


def test_serve_options_parse() -> None:
    from rig.__main__ import build_parser

    args = build_parser().parse_args(
        ["local", "--serve", "--port", "8099", "--bind", "0.0.0.0", "--limit", "takeover_ms=10"]
    )
    assert args.serve and args.port == 8099 and args.bind == "0.0.0.0"
    assert args.limit == ["takeover_ms=10"]
