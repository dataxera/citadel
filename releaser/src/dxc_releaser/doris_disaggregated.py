# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Doris Disaggregated Helm chart releaser module."""

import os
from .base import BaseReleaser

CHART_DIR = "charts/doris-disaggregated"
CHART_FILE = "charts/doris-disaggregated/Chart.yaml"
CHART_NAME = "doris-disaggregated"


class DorisDisaggregatedReleaser(BaseReleaser):
    """Releaser class for the Citadel-maintained doris-disaggregated Helm chart."""

    def __init__(self, *args, **kwargs):
        """Initialize DorisDisaggregatedReleaser."""
        super().__init__(*args, **kwargs)
        self.release_chart_version = self.chart_version

    def prep(self, version=None):
        """Prepare release: update Chart.yaml version, lint, and package Helm chart."""
        self.ensure_clean_working_tree()
        current_chart_version = self.get_chart_version(CHART_FILE)
        recommended_chart_version = current_chart_version.replace("-alpha", "")

        if not version:
            new_chart_version = self.prompt(
                f"Enter chart version to release [{recommended_chart_version}]: ",
                default=recommended_chart_version,
                override=self.chart_version,
            )
        else:
            new_chart_version = version

        self.release_chart_version = new_chart_version
        print(f"Preparing {CHART_NAME} Helm chart release {new_chart_version} ...")
        self.update_chart(CHART_FILE, version=new_chart_version)

        if os.path.isdir(CHART_DIR):
            print("Linting Helm chart ...")
            self.run_command(["helm", "lint", CHART_DIR])

            print("Packaging Helm chart ...")
            self.run_command(["helm", "package", CHART_DIR])
        else:
            print(f"Warning: {CHART_DIR} directory not found, skipping helm packaging.")

        print(f"Successfully prepared {CHART_NAME} chart release {new_chart_version}")
        return new_chart_version

    def push(self, version=None):
        """Push packaged Helm chart to the OCI chart registry."""
        chart_version = version or self.release_chart_version or self.get_chart_version(CHART_FILE)
        chart_package = f"{CHART_NAME}-{chart_version}.tgz"

        if os.path.exists(chart_package) or self.dry_run:
            print(f"Pushing Helm package {chart_package} to {self.chart_registry} ...")
            self.run_command(["helm", "push", chart_package, self.chart_registry])
        else:
            print(f"Warning: Helm package {chart_package} not found, skipping push.")

        print(f"Release {chart_version} pushed successfully!")

    def post(self, version=None):
        """Post-release: git commit/tag/push current state, then bump chart version."""
        self.ensure_clean_working_tree(allowed_files=[CHART_FILE])
        chart_version = version or self.release_chart_version or self.get_chart_version(CHART_FILE)

        self.git_ops(
            version_files=[CHART_FILE],
            tag=f"{CHART_NAME}-v{chart_version}",
            message=f"release {CHART_NAME} {chart_version}",
        )

        if self.skip_next_dev:
            print("Skipping next development cycle bump (--skip-next-dev).")
            return

        current_chart_version = self.get_chart_version(CHART_FILE)
        recommended_next_chart = self.bump_version_patch(current_chart_version)
        if "-alpha" not in recommended_next_chart:
            recommended_next_chart = f"{recommended_next_chart}-alpha"

        print(f"Current chart version released: {current_chart_version}")
        next_chart_version = self.prompt(
            f"Enter next chart development version [{recommended_next_chart}]: ",
            default=recommended_next_chart,
            override=self.next_chart_version or self.next_image_version,
        )
        print(f"Starting next chart development cycle {next_chart_version} ...")
        self.update_chart(CHART_FILE, version=next_chart_version)

        confirm = self.confirm(
            "Commit start of next development cycle? [y/N]: ",
            default=False,
            is_git=True,
        )
        if confirm:
            self.git_commit(
                files=[CHART_FILE],
                message=f"bump {CHART_NAME} chart version to {next_chart_version}",
            )

    def full(self, version=None):
        """Run full release cycle (prep -> push -> post)."""
        version = self.prep(version)
        self.push(version)
        self.post(version)
