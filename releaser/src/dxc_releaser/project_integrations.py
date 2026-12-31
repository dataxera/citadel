# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Project Integrations releaser module (citadel-probe, citadel-wireguard, and citadel-project-integrations chart)."""

import os
import re
from .base import BaseReleaser

VERSION_FILE = "images/citadel-probe/VERSION.txt"
RELEASED_VERSION_FILE = "images/citadel-probe/RELEASED_VERSION.txt"
WIREGUARD_VERSION_FILE = "images/citadel-wireguard/VERSION.txt"
WIREGUARD_RELEASED_VERSION_FILE = "images/citadel-wireguard/RELEASED_VERSION.txt"
CHART_DIR = "charts/citadel-project-integrations"
CHART_FILE = "charts/citadel-project-integrations/Chart.yaml"
VALUES_FILE = "charts/citadel-project-integrations/values.yaml"
IMAGE_NAME = "citadel-probe"
WIREGUARD_IMAGE_NAME = "citadel-wireguard"
CHART_NAME = "citadel-project-integrations"


def _update_probe_tag(values_file: str, tag: str) -> None:
    """Update probeAgent.image.tag in values.yaml without modifying other image tags."""
    with open(values_file, "r", encoding="utf-8") as f:
        content = f.read()
    pattern = re.compile(
        r"(^probeAgent:\n(?:[ \t]+.*\n)*?[ \t]+image:\n(?:[ \t]+.*\n)*?[ \t]+tag:\s*)([\"']?)[^\"'\n]+([\"']?)",
        re.MULTILINE,
    )
    updated, count = pattern.subn(rf'\g<1>"{tag}"', content, count=1)
    if count == 1:
        with open(values_file, "w", encoding="utf-8") as f:
            f.write(updated)


def _update_wireguard_tag(values_file: str, tag: str) -> None:
    """Update wireguard.image.tag in values.yaml without modifying other image tags."""
    with open(values_file, "r", encoding="utf-8") as f:
        content = f.read()
    pattern = re.compile(
        r"(^wireguard:\n(?:[ \t]+.*\n)*?[ \t]+image:\n(?:[ \t]+.*\n)*?[ \t]+tag:\s*)([\"']?)[^\"'\n]+([\"']?)",
        re.MULTILINE,
    )
    updated, count = pattern.subn(rf'\g<1>"{tag}"', content, count=1)
    if count == 1:
        with open(values_file, "w", encoding="utf-8") as f:
            f.write(updated)


class ProjectIntegrationsReleaser(BaseReleaser):
    """Releaser class for citadel-probe container image and citadel-project-integrations Helm chart."""

    def __init__(
        self,
        *args,
        probe_image_version=None,
        next_probe_image_version=None,
        release_probe_image=None,
        wireguard_image_version=None,
        next_wireguard_image_version=None,
        release_wireguard_image=None,
        **kwargs,
    ):
        """Initialize ProjectIntegrationsReleaser with independent probe and wireguard options."""
        super().__init__(*args, **kwargs)
        self.probe_image_version = (
            probe_image_version if probe_image_version is not None else self.image_version
        )
        self.next_probe_image_version = (
            next_probe_image_version
            if next_probe_image_version is not None
            else self.next_image_version
        )
        self.release_probe_image = (
            release_probe_image if release_probe_image is not None else self.release_image
        )
        self.wireguard_image_version = (
            wireguard_image_version
            if wireguard_image_version is not None
            else self.image_version
        )
        self.next_wireguard_image_version = (
            next_wireguard_image_version
            if next_wireguard_image_version is not None
            else self.next_image_version
        )
        self.release_wireguard_image = (
            release_wireguard_image
            if release_wireguard_image is not None
            else self.release_image
        )
        self.new_image_released = self.release_probe_image
        self.new_wireguard_image_released = self.release_wireguard_image
        self.release_probe_version = None
        self.release_wireguard_version = None
        self.release_chart_version = self.chart_version

    def _should_release_flag(self, flag_value, prompt_text):
        """Determine whether to release a specific image from its flag or interactive prompt."""
        if flag_value is not None:
            ans = "y" if flag_value else "n"
            print(f"{prompt_text} (from flag: {ans})")
            return flag_value
        return self.confirm(prompt_text, default=False)

    def prep(self, version=None):
        """Prepare release: update versions, build images, package helm chart."""
        self.ensure_clean_working_tree()
        release_new_image = self._should_release_flag(
            self.release_probe_image,
            "Release new citadel-probe image version? [y/N]: ",
        )
        self.new_image_released = release_new_image

        current_app_version = self.get_version(VERSION_FILE)
        recommended_app_version = current_app_version.replace("-alpha", "")
        if release_new_image:
            if not version:
                version = self.prompt(
                    f"Enter citadel-probe version to release [{recommended_app_version}]: ",
                    default=recommended_app_version,
                    override=self.probe_image_version,
                )
            self.set_version(VERSION_FILE, version)
        else:
            version = self.get_version(RELEASED_VERSION_FILE)
            print(f"Using current citadel-probe version {version} (no new image release).")
        self.release_probe_version = version

        release_new_wg = self._should_release_flag(
            self.release_wireguard_image,
            "Release new citadel-wireguard image version? [y/N]: ",
        )
        self.new_wireguard_image_released = release_new_wg

        current_wg_version = self.get_version(WIREGUARD_VERSION_FILE)
        recommended_wg_version = current_wg_version.replace("-alpha", "")
        if release_new_wg:
            wg_version = self.prompt(
                f"Enter citadel-wireguard version to release [{recommended_wg_version}]: ",
                default=recommended_wg_version,
                override=self.wireguard_image_version,
            )
            self.set_version(WIREGUARD_VERSION_FILE, wg_version)
        else:
            wg_version = self.get_version(WIREGUARD_RELEASED_VERSION_FILE)
            print(f"Using current citadel-wireguard version {wg_version} (no new image release).")
        self.release_wireguard_version = wg_version

        current_chart_version = self.get_chart_version(CHART_FILE)
        recommended_chart_version = current_chart_version.replace("-alpha", "")
        new_chart_version = self.prompt(
            f"Enter chart version to release [{recommended_chart_version}]: ",
            default=recommended_chart_version,
            override=self.chart_version,
        )

        self.release_chart_version = new_chart_version
        print(
            f"Preparing {CHART_NAME} release {new_chart_version} (probe image: {version}, wireguard image: {wg_version}) ..."
        )
        self.update_chart(CHART_FILE, version=new_chart_version, app_version=version)
        if not self.dry_run and os.path.exists(VALUES_FILE):
            print(f"Updating probeAgent.image.tag in {VALUES_FILE} to {version} ...")
            _update_probe_tag(VALUES_FILE, version)
        else:
            print(f"[DRY RUN] Would update probeAgent.image.tag in {VALUES_FILE} to {version}")

        if not self.dry_run and os.path.exists(VALUES_FILE):
            print(f"Updating wireguard.image.tag in {VALUES_FILE} to {wg_version} ...")
            _update_wireguard_tag(VALUES_FILE, wg_version)
        else:
            print(f"[DRY RUN] Would update wireguard.image.tag in {VALUES_FILE} to {wg_version}")

        if release_new_image:
            image_tag = f"{self.registry}/{IMAGE_NAME}:{version}"
            latest_tag = f"{self.registry}/{IMAGE_NAME}:latest"
            print(f"Building container image {image_tag} ...")
            self.run_command(
                [
                    "docker",
                    "build",
                    "-t",
                    image_tag,
                    "-t",
                    latest_tag,
                    "-f",
                    "images/citadel-probe/Dockerfile",
                    "images/citadel-probe",
                ]
            )
        else:
            print("Skipping citadel-probe image build as requested.")

        if release_new_wg:
            wg_image_tag = f"{self.registry}/{WIREGUARD_IMAGE_NAME}:{wg_version}"
            wg_latest_tag = f"{self.registry}/{WIREGUARD_IMAGE_NAME}:latest"
            print(f"Building container image {wg_image_tag} ...")
            self.run_command(
                [
                    "docker",
                    "build",
                    "-t",
                    wg_image_tag,
                    "-t",
                    wg_latest_tag,
                    "-f",
                    "images/citadel-wireguard/Dockerfile",
                    ".",
                ]
            )
        else:
            print("Skipping citadel-wireguard image build as requested.")

        if os.path.isdir(CHART_DIR):
            print("Linting Helm chart ...")
            self.run_command(["helm", "lint", CHART_DIR])

            print("Packaging Helm chart ...")
            self.run_command(["helm", "package", CHART_DIR])
        else:
            print(f"Warning: {CHART_DIR} directory not found, skipping helm packaging.")

        print(f"Successfully prepared release {new_chart_version}")
        return version

    def push(self, version=None):
        """Push release: push citadel-probe/citadel-wireguard images and helm package."""
        if not version:
            version = self.release_probe_version or self.probe_image_version or self.get_version(VERSION_FILE)

        if self.skip_next_dev:
            print("Skipping next development cycle bump (--skip-next-dev).")
            return

        new_image_released = self.new_image_released
        if new_image_released is None:
            new_image_released = self.confirm("Was a new citadel-probe image version released? [y/N]: ", default=False)

        if new_image_released:
            print(f"Pushing {IMAGE_NAME} container images for version {version} ...")
            self.run_command(
                ["docker", "push", f"{self.registry}/{IMAGE_NAME}:{version}"]
            )
            self.run_command(["docker", "push", f"{self.registry}/{IMAGE_NAME}:latest"])
        else:
            print("Skipping citadel-probe image push as no new image was released.")

        new_wg_released = self.new_wireguard_image_released
        if new_wg_released is None:
            new_wg_released = self.confirm("Was a new citadel-wireguard image version released? [y/N]: ", default=False)
        wg_version = self.release_wireguard_version or self.get_version(WIREGUARD_VERSION_FILE)
        if new_wg_released:
            print(f"Pushing {WIREGUARD_IMAGE_NAME} container images for version {wg_version} ...")
            self.run_command(
                ["docker", "push", f"{self.registry}/{WIREGUARD_IMAGE_NAME}:{wg_version}"]
            )
            self.run_command(["docker", "push", f"{self.registry}/{WIREGUARD_IMAGE_NAME}:latest"])
        else:
            print("Skipping citadel-wireguard image push as no new image was released.")

        chart_version = self.release_chart_version or self.get_chart_version(CHART_FILE)
        chart_package = f"{CHART_NAME}-{chart_version}.tgz"
        if os.path.exists(chart_package) or self.dry_run:
            print(f"Pushing Helm package {chart_package} to {self.chart_registry} ...")
            self.run_command(["helm", "push", chart_package, self.chart_registry])
        else:
            print(f"Warning: Helm package {chart_package} not found, skipping push.")

        print(f"Release {chart_version} pushed successfully!")

    def post(self, version=None):
        """Post-release: git commit/tag/push current state, then bump version for next cycle."""
        version_files = [
            VERSION_FILE,
            WIREGUARD_VERSION_FILE,
            CHART_FILE,
            RELEASED_VERSION_FILE,
            WIREGUARD_RELEASED_VERSION_FILE,
            VALUES_FILE,
        ]
        self.ensure_clean_working_tree(allowed_files=version_files)
        if not version:
            version = self.release_probe_version or self.probe_image_version or self.get_version(VERSION_FILE)

        current_chart_version = self.release_chart_version or self.get_chart_version(
            CHART_FILE
        )
        wg_version = self.release_wireguard_version or self.get_version(WIREGUARD_VERSION_FILE)
        if self.new_image_released:
            self.set_version(RELEASED_VERSION_FILE, version)
        if self.new_wireguard_image_released:
            self.set_version(WIREGUARD_RELEASED_VERSION_FILE, wg_version)

        self.git_ops(
            version_files=version_files,
            tag=f"{CHART_NAME}-v{current_chart_version}",
            message=f"release {CHART_NAME} {current_chart_version} (probe: {version}, wireguard: {wg_version})",
        )

        if self.skip_next_dev:
            print("Skipping next development cycle bump (--skip-next-dev).")
            return

        new_image_released = self.new_image_released
        if new_image_released is None:
            new_image_released = self.confirm("Was a new citadel-probe image version released? [y/N]: ", default=False)

        updated_files = [CHART_FILE]

        if new_image_released:
            recommended_next_image = self.bump_version_patch(version)
            if "-alpha" not in recommended_next_image:
                recommended_next_image = f"{recommended_next_image}-alpha"

            print(f"Current citadel-probe version released: {version}")
            next_app_version = self.prompt(
                f"Enter next citadel-probe development version [{recommended_next_image}]: ",
                default=recommended_next_image,
                override=self.next_probe_image_version,
            )

            print(f"Starting next citadel-probe development cycle {next_app_version} ...")
            self.set_version(VERSION_FILE, next_app_version)
            self.update_chart(CHART_FILE, app_version=next_app_version)
            updated_files.append(VERSION_FILE)
        else:
            print("Skipping citadel-probe image version bump as no new image was released.")

        new_wg_released = self.new_wireguard_image_released
        if new_wg_released is None:
            new_wg_released = self.confirm("Was a new citadel-wireguard image version released? [y/N]: ", default=False)
        if new_wg_released:
            recommended_next_wg = self.bump_version_patch(wg_version)
            if "-alpha" not in recommended_next_wg:
                recommended_next_wg = f"{recommended_next_wg}-alpha"
            print(f"Current citadel-wireguard version released: {wg_version}")
            next_wg_version = self.prompt(
                f"Enter next citadel-wireguard development version [{recommended_next_wg}]: ",
                default=recommended_next_wg,
                override=self.next_wireguard_image_version,
            )
            print(f"Starting next citadel-wireguard development cycle {next_wg_version} ...")
            self.set_version(WIREGUARD_VERSION_FILE, next_wg_version)
            updated_files.append(WIREGUARD_VERSION_FILE)
        else:
            print("Skipping citadel-wireguard image version bump as no new image was released.")

        current_chart_version = self.get_chart_version(CHART_FILE)
        recommended_next_chart = self.bump_version_patch(current_chart_version)
        if "-alpha" not in recommended_next_chart:
            recommended_next_chart = f"{recommended_next_chart}-alpha"

        print(f"Current chart version released: {current_chart_version}")
        next_chart_version = self.prompt(
            f"Enter next chart development version [{recommended_next_chart}]: ",
            default=recommended_next_chart,
            override=self.next_chart_version,
        )
        print(f"Starting next chart development cycle {next_chart_version} ...")
        self.update_chart(CHART_FILE, version=next_chart_version)

        confirm = self.confirm("Commit start of next development cycle? [y/N]: ", default=False, is_git=True)
        if confirm:
            self.git_commit(
                files=updated_files,
                message=f"bump {CHART_NAME} version to chart={next_chart_version}"
                + (f", probe={next_app_version}" if new_image_released else ""),
            )

    def full(self, version=None):
        """Run full release cycle (prep -> push -> post)."""
        version = self.prep(version)
        self.push(version)
        self.post(version)
