# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit tests for dxc-releaser CLI and BaseReleaser automation."""

import subprocess
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from dxc_releaser.base import BaseReleaser
from dxc_releaser.cli import cli


def _completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args=["git"], returncode=returncode, stdout=stdout, stderr=stderr
    )


class TestConfirmAndPrompt:
    """Tests for BaseReleaser.confirm and BaseReleaser.prompt in unattended mode."""

    def test_yes_auto_confirms_git_ops(self):
        releaser = BaseReleaser(dry_run=True, yes=True)
        assert releaser.confirm("Commit, tag and push? [y/N]: ", default=False, is_git=True) is True

    def test_yes_respects_default_false_for_non_git_prompts(self):
        releaser = BaseReleaser(dry_run=True, yes=True)
        assert releaser.confirm("Release new image version? [y/N]: ", default=False, is_git=False) is False

    def test_yes_respects_default_true_for_non_git_prompts(self):
        releaser = BaseReleaser(dry_run=True, yes=True)
        assert releaser.confirm("Continue? [Y/n]: ", default=True, is_git=False) is True

    def test_auto_tag_and_push_only_confirms_git_prompts(self):
        releaser = BaseReleaser(dry_run=True, auto_tag_and_push=True)
        assert releaser.confirm("Commit? [y/N]: ", default=False, is_git=True) is True

    def test_prompt_uses_override_when_provided(self):
        releaser = BaseReleaser(dry_run=True, yes=False)
        assert releaser.prompt("Version: ", default="1.0.0", override="2.0.0") == "2.0.0"

    def test_prompt_uses_default_when_yes_and_no_override(self):
        releaser = BaseReleaser(dry_run=True, yes=True)
        assert releaser.prompt("Version: ", default="1.0.0") == "1.0.0"

    def test_should_release_image_respects_explicit_flags(self):
        r_true = BaseReleaser(dry_run=True, yes=True, release_image=True)
        r_false = BaseReleaser(dry_run=True, yes=True, release_image=False)
        assert r_true.should_release_image() is True
        assert r_false.should_release_image() is False


class TestCleanWorkingTree:
    """Tests for uncommitted changes check and --force override."""

    def test_clean_working_tree_passes(self):
        releaser = BaseReleaser(dry_run=True, yes=True)
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout="")):
            releaser.ensure_clean_working_tree()

    def test_dirty_working_tree_aborts_without_force(self):
        releaser = BaseReleaser(dry_run=True, yes=True, force=False)
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=" M backend/app.py\n"),
        ):
            with pytest.raises(SystemExit) as exc:
                releaser.ensure_clean_working_tree()
            assert exc.value.code == 1

    def test_dirty_working_tree_proceeds_with_force(self):
        releaser = BaseReleaser(dry_run=True, yes=True, force=True)
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=" M backend/app.py\n"),
        ):
            releaser.ensure_clean_working_tree()

    def test_allowed_release_files_pass_in_post(self):
        releaser = BaseReleaser(dry_run=True, yes=True, force=False)
        porcelain = " M VERSION.txt\n M charts/citadel/Chart.yaml\n"
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout=porcelain)):
            releaser.ensure_clean_working_tree(
                allowed_files=["VERSION.txt", "charts/citadel/Chart.yaml", "CHANGELOG.md"]
            )

    def test_unrelated_dirty_file_fails_even_with_allowed_files(self):
        releaser = BaseReleaser(dry_run=True, yes=True, force=False)
        porcelain = " M VERSION.txt\n?? stray_file.txt\n"
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout=porcelain)):
            with pytest.raises(SystemExit) as exc:
                releaser.ensure_clean_working_tree(
                    allowed_files=["VERSION.txt", "charts/citadel/Chart.yaml"]
                )
            assert exc.value.code == 1


class TestCLISeparateAndFullSteps:
    """Tests for CLI options across prep, push, post, and full."""

    def test_citadel_full_aborts_on_uncommitted_changes(self):
        runner = CliRunner()
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=" M README.md\n"),
        ):
            result = runner.invoke(cli, ["--dry-run", "-y", "citadel", "full", "1.2.3"])
            assert result.exit_code == 1
            assert "uncommitted changes" in result.output.lower()

    def test_citadel_full_with_force_and_explicit_versions(self):
        runner = CliRunner()
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=" M README.md\n"),
        ):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "--force",
                    "citadel",
                    "full",
                    "1.2.3",
                    "--chart-version",
                    "1.2.3",
                    "--next-image-version",
                    "1.2.4-alpha",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Preparing Citadel release 1.2.3 (Chart: 1.2.3)" in result.output
            assert "Starting next development cycle 1.2.4-alpha" in result.output

    def test_hms_separate_ci_steps_chart_only_and_with_image(self):
        runner = CliRunner()
        # Separate prep with --no-release-image
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout="")):
            res_prep = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "--non-interactive",
                    "hms",
                    "prep",
                    "--no-release-image",
                    "--chart-version",
                    "0.5.0",
                ],
            )
            assert res_prep.exit_code == 0, res_prep.output
            assert "Skipping image build as requested." in res_prep.output

        # Separate push with --release-image
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout="")):
            res_push = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "--non-interactive",
                    "hms",
                    "push",
                    "0.4.0",
                    "--release-image",
                ],
            )
            assert res_push.exit_code == 0, res_push.output
            assert "Pushing Hive Metastore container images for version 0.4.0" in res_push.output

        # Separate post with --skip-next-dev
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=" M charts/hive-metastore/Chart.yaml\n"),
        ):
            res_post = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "hms",
                    "post",
                    "--no-release-image",
                    "--chart-version",
                    "0.5.0",
                    "--skip-next-dev",
                ],
            )
            assert res_post.exit_code == 0, res_post.output
            assert "Skipping next development cycle bump" in res_post.output


class TestCitadelChartPackagingAndPush:
    """Tests that CitadelReleaser packages and pushes using chart_version, not app_version."""

    def test_citadel_push_uses_chart_version_for_tgz(self, tmp_path, monkeypatch):
        from dxc_releaser.citadel import CitadelReleaser

        releaser = CitadelReleaser(dry_run=True, yes=True, chart_version="0.2.0")
        monkeypatch.setattr("dxc_releaser.citadel.os.path.exists", lambda p: p == "citadel-0.2.0.tgz")
        commands = []
        monkeypatch.setattr(releaser, "run_command", lambda cmd, **kw: commands.append(cmd) or True)

        releaser.push(version="0.2.2")

        assert ["helm", "push", "citadel-0.2.0.tgz", releaser.chart_registry] in commands

    def test_citadel_post_bumps_chart_version_and_app_version(self, monkeypatch):
        from dxc_releaser.citadel import CitadelReleaser

        releaser = CitadelReleaser(
            dry_run=True,
            yes=True,
            force=True,
            chart_version="0.2.0",
            next_image_version="0.2.3-alpha",
            next_chart_version="0.2.1-alpha",
        )
        monkeypatch.setattr(releaser, "git_ops", lambda **kw: None)
        monkeypatch.setattr(releaser, "git_commit", lambda **kw: None)
        monkeypatch.setattr(releaser, "set_version", lambda *a, **kw: None)
        monkeypatch.setattr(releaser, "update_changelog", lambda *a, **kw: None)
        monkeypatch.setattr(releaser, "get_chart_version", lambda *a, **kw: "0.2.0")

        chart_updates = []
        monkeypatch.setattr(
            releaser,
            "update_chart",
            lambda path, version=None, app_version=None: chart_updates.append((version, app_version)),
        )

        releaser.post(version="0.2.2")

        assert ("0.2.1-alpha", "0.2.3-alpha") in chart_updates

    def test_citadel_prep_bumps_chart_version_when_not_alpha(self, monkeypatch):
        from dxc_releaser.citadel import CitadelReleaser

        releaser = CitadelReleaser(dry_run=True, yes=True, force=True)
        monkeypatch.setattr(releaser, "ensure_clean_working_tree", lambda **kw: None)
        monkeypatch.setattr(releaser, "get_version", lambda *a, **kw: "0.2.2-alpha")
        monkeypatch.setattr(releaser, "get_chart_version", lambda *a, **kw: "0.2.0")
        monkeypatch.setattr(releaser, "set_version", lambda *a, **kw: None)
        monkeypatch.setattr(releaser, "run_command", lambda *a, **kw: True)

        chart_updates = []
        monkeypatch.setattr(
            releaser,
            "update_chart",
            lambda path, version=None, app_version=None: chart_updates.append((version, app_version)),
        )

        releaser.prep()

        assert ("0.2.1", "0.2.2") in chart_updates

class TestCitadelPyprojectUpdate:
    """Tests for updating backend/pyproject.toml in CitadelReleaser."""

    def test_update_pyproject_updates_only_project_version(self, tmp_path):
        pyproject = tmp_path / "pyproject.toml"
        pyproject.write_text(
            '[project]\nname = "citadel"\nversion = "0.2.4"\n\n'
            '[tool.ruff]\ntarget-version = "py313"\n'
        )
        releaser = BaseReleaser(dry_run=False, yes=True)
        releaser.update_pyproject(str(pyproject), "0.2.5-alpha")

        content = pyproject.read_text()
        assert 'version = "0.2.5-alpha"' in content
        assert 'target-version = "py313"' in content

    def test_update_pyproject_dry_run_does_not_modify_file(self, tmp_path):
        pyproject = tmp_path / "pyproject.toml"
        original = '[project]\nname = "citadel"\nversion = "0.2.4"\n'
        pyproject.write_text(original)
        releaser = BaseReleaser(dry_run=True, yes=True)
        releaser.update_pyproject(str(pyproject), "0.2.5-alpha")

        assert pyproject.read_text() == original

    def test_citadel_full_updates_backend_pyproject_for_release_and_next_version(self):
        runner = CliRunner()
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=""),
        ):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "citadel",
                    "full",
                    "1.2.3",
                    "--chart-version",
                    "1.2.3",
                    "--next-image-version",
                    "1.2.4-alpha",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Updating backend/pyproject.toml version to 1.2.3 ..." in result.output
            assert "Updating backend/pyproject.toml version to 1.2.4-alpha ..." in result.output

    def test_citadel_post_commits_backend_pyproject_with_custom_next_version(self):
        runner = CliRunner()
        with (
            patch(
                "dxc_releaser.base.subprocess.run",
                return_value=_completed(0, stdout=" M backend/pyproject.toml\n"),
            ),
            patch("dxc_releaser.citadel.CitadelReleaser.git_commit") as mock_git_commit,
        ):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "citadel",
                    "post",
                    "1.2.3",
                    "--next-image-version",
                    "1.3.0-rc1",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Updating backend/pyproject.toml version to 1.3.0-rc1 ..." in result.output
            mock_git_commit.assert_called_once_with(
                files=[
                    "VERSION.txt",
                    "charts/citadel/Chart.yaml",
                    "CHANGELOG.md",
                    "backend/pyproject.toml",
                ],
                message="bump version to 1.3.0-rc1",
            )


class TestImageVersionAndNextImageVersion:
    """Tests for --image-version with --release-image and --next-image-version."""

    def test_project_integrations_release_image_with_image_version(self):
        runner = CliRunner()
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=""),
        ):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "project-integrations",
                    "full",
                    "--release-image",
                    "--image-version",
                    "0.1.9",
                    "--chart-version",
                    "0.1.10",
                    "--next-image-version",
                    "0.1.10-alpha",
                    "--next-chart-version",
                    "0.1.11-alpha",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Preparing citadel-project-integrations release 0.1.10 (probe image: 0.1.9, wireguard image: 0.1.9)" in result.output
            assert "Pushing citadel-probe container images for version 0.1.9" in result.output
            assert "Pushing citadel-wireguard container images for version 0.1.9" in result.output
            assert "Starting next citadel-probe development cycle 0.1.10-alpha" in result.output
            assert "Starting next citadel-wireguard development cycle 0.1.10-alpha" in result.output

    def test_project_integrations_wireguard_only_release(self):
        runner = CliRunner()
        with patch(
            "dxc_releaser.base.subprocess.run",
            return_value=_completed(0, stdout=""),
        ):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "project-integrations",
                    "full",
                    "--no-release-probe-image",
                    "--release-wireguard-image",
                    "--wireguard-image-version",
                    "0.2.0",
                    "--next-wireguard-image-version",
                    "0.2.1-alpha",
                    "--chart-version",
                    "0.1.7",
                    "--next-chart-version",
                    "0.1.8-alpha",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Skipping citadel-probe image build as requested." in result.output
            assert "Pushing citadel-wireguard container images for version 0.2.0" in result.output
            assert "Starting next citadel-wireguard development cycle 0.2.1-alpha" in result.output
            assert "Skipping citadel-probe image version bump" in result.output

    def test_image_version_without_release_image_errors(self):
        runner = CliRunner()
        res_unset = runner.invoke(
            cli,
            [
                "--dry-run",
                "-y",
                "project-integrations",
                "prep",
                "--image-version",
                "0.1.9",
            ],
        )
        assert res_unset.exit_code != 0
        assert "--image-version requires --release-image" in res_unset.output

        res_disabled = runner.invoke(
            cli,
            [
                "--dry-run",
                "-y",
                "project-integrations",
                "prep",
                "--no-release-image",
                "--image-version",
                "0.1.9",
            ],
        )
        assert res_disabled.exit_code != 0
        assert "--image-version requires --release-image" in res_disabled.output

    def test_pgsql_full_with_chart_and_image(self):
        runner = CliRunner()
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout="")):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "pgsql",
                    "full",
                    "--release-image",
                    "--image-version",
                    "18-rev.2",
                    "--chart-version",
                    "0.1.0",
                    "--next-image-version",
                    "18-rev.3-alpha",
                    "--next-chart-version",
                    "0.1.1-alpha",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Preparing PgSQL release 18-rev.2 (Chart: 0.1.0)" in result.output
            assert "Packaging Helm chart ..." in result.output
            assert "Pushing PgSQL container images for version 18-rev.2" in result.output
            assert "Starting next chart development cycle 0.1.1-alpha" in result.output

    def test_doris_full_chart_release(self):
        """Verify dry-run full release cycle for the Citadel doris Helm chart."""
        runner = CliRunner()
        with patch("dxc_releaser.base.subprocess.run", return_value=_completed(0, stdout="")):
            result = runner.invoke(
                cli,
                [
                    "--dry-run",
                    "-y",
                    "doris",
                    "full",
                    "--chart-version",
                    "0.1.0",
                    "--next-chart-version",
                    "0.1.1-alpha",
                ],
            )
            assert result.exit_code == 0, result.output
            assert "Preparing doris Helm chart release 0.1.0" in result.output
            assert "Packaging Helm chart ..." in result.output
            assert "Pushing Helm package doris-0.1.0.tgz" in result.output
            assert "Starting next chart development cycle 0.1.1-alpha" in result.output
