# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit tests for configurable Celery worker pool and concurrency CLI helpers."""

import argparse
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from citadel.cli import (
    build_worker_command,
    default_worker_concurrency,
    get_parser,
    handle_scheduler,
    handle_worker,
)
from citadel.config import Settings, settings


def test_default_worker_concurrency_uses_cpu_count_with_minimum_of_four():
    """Default concurrency matches CPU count with a minimum floor of 4."""
    with patch("citadel.cli.os.cpu_count", return_value=2):
        assert default_worker_concurrency() == 4
    with patch("citadel.cli.os.cpu_count", return_value=16):
        assert default_worker_concurrency() == 16
    with patch("citadel.cli.os.cpu_count", return_value=None):
        assert default_worker_concurrency() == 4


def test_build_worker_command_pool_and_concurrency_variants():
    """build_worker_command resolves pool/concurrency from args, settings, and cpu_count."""
    with (
        patch("citadel.cli.os.cpu_count", return_value=2),
        patch.object(settings, "celery_worker_pool", "prefork"),
        patch.object(settings, "celery_worker_concurrency", None),
    ):
        cmd_low_cpu = build_worker_command()
    assert "--pool=prefork" in cmd_low_cpu
    assert "--concurrency=4" in cmd_low_cpu

    with (
        patch("citadel.cli.os.cpu_count", return_value=16),
        patch.object(settings, "celery_worker_pool", "prefork"),
        patch.object(settings, "celery_worker_concurrency", None),
    ):
        cmd_high_cpu = build_worker_command()
        cmd_cli_override = build_worker_command(concurrency=6)
    assert "--pool=prefork" in cmd_high_cpu
    assert "--concurrency=16" in cmd_high_cpu
    assert "--concurrency=6" in cmd_cli_override

    with (
        patch("citadel.cli.os.cpu_count", return_value=16),
        patch.object(settings, "celery_worker_pool", "prefork"),
        patch.object(settings, "celery_worker_concurrency", 8),
    ):
        cmd_settings_override = build_worker_command()
    assert "--concurrency=8" in cmd_settings_override

    with patch.object(settings, "celery_worker_pool", "prefork"):
        cmd_solo = build_worker_command(pool="solo")
    assert "--pool=solo" in cmd_solo
    assert not any(arg.startswith("--concurrency=") for arg in cmd_solo)


def test_build_worker_command_rejects_invalid_concurrency():
    """build_worker_command rejects concurrency < 1 when pool is not solo."""
    with pytest.raises(ValueError, match="concurrency"):
        build_worker_command(pool="prefork", concurrency=0)


def test_worker_settings_validation():
    """Settings validates celery_worker_pool and celery_worker_concurrency."""
    valid = Settings(
        fernet_key="EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU=",
        celery_worker_pool="PREFORK",
        celery_worker_concurrency=8,
    )
    assert valid.celery_worker_pool == "prefork"
    assert valid.celery_worker_concurrency == 8

    with pytest.raises(ValidationError, match="threads"):
        Settings(
            fernet_key="EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU=",
            celery_worker_pool="threads",
        )

    with pytest.raises(ValidationError):
        Settings(
            fernet_key="EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU=",
            celery_worker_concurrency=0,
        )


def test_handle_worker_and_scheduler_use_build_worker_command():
    """handle_worker and embedded handle_scheduler delegate command creation to build_worker_command."""
    expected_cmd = ["python", "-m", "celery", "-A", "citadel.celery_app", "worker", "--loglevel=info", "--pool=prefork", "--concurrency=6"]

    args_no_reload = argparse.Namespace(reload=False, pool="prefork", concurrency=6)
    with (
        patch("citadel.cli.build_worker_command", return_value=expected_cmd) as mock_build,
        patch("citadel.cli.subprocess.run") as mock_run,
    ):
        handle_worker(args_no_reload)
    mock_build.assert_called_once_with(pool="prefork", concurrency=6)
    mock_run.assert_called_once_with(expected_cmd)

    args_reload = argparse.Namespace(reload=True, pool="prefork", concurrency=6)
    with (
        patch("citadel.cli.build_worker_command", return_value=expected_cmd) as mock_build,
        patch("citadel.cli.run_with_reloader") as mock_reloader,
    ):
        handle_worker(args_reload)
    mock_build.assert_called_once_with(pool="prefork", concurrency=6)
    mock_reloader.assert_called_once_with(expected_cmd)

    sched_args = argparse.Namespace(reload=False)
    with (
        patch.object(settings, "embedded_worker", True),
        patch("citadel.cli.build_worker_command", return_value=expected_cmd) as mock_build,
        patch("citadel.cli.subprocess.Popen") as mock_popen,
        patch("citadel.cli.subprocess.run") as mock_run,
    ):
        handle_scheduler(sched_args)
    mock_build.assert_called_once_with()
    mock_popen.assert_called_once_with(expected_cmd)
    mock_run.assert_called_once()


def test_cli_worker_parser_accepts_pool_and_concurrency():
    """CLI parser accepts --pool and --concurrency flags for dxc worker."""
    parser = get_parser()
    parsed = parser.parse_args(["worker", "--pool", "prefork", "--concurrency", "8"])
    assert parsed.pool == "prefork"
    assert parsed.concurrency == 8
