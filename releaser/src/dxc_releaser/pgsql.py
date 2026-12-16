# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .base import BaseReleaser

# Configuration
VERSION_FILE = "images/pgsql/VERSION.txt"
IMAGE_NAME = "pgsql"
RELEASED_VERSION_FILE = "images/pgsql/RELEASED_VERSION.txt"


class PgSqlReleaser(BaseReleaser):
    """Releaser for the custom PostgreSQL container image."""

    def __init__(self, *args, **kwargs):
        """Initialize the PostgreSQL releaser state."""
        super().__init__(*args, **kwargs)
        self.new_image_released = self.release_image

    def prep(self, version=None):
        """Prepare release: update versions and build the Docker image."""
        self.ensure_clean_working_tree()
        release_new_image = self.should_release_image(
            "Release new image version? [y/N]: "
        )
        self.new_image_released = release_new_image

        current_app_version = self.get_version(VERSION_FILE)
        recommended_app_version = current_app_version.replace("-alpha", "")
        if release_new_image:
            if not version:
                version = self.prompt(
                    f"Enter app version to release [{recommended_app_version}]: ",
                    default=recommended_app_version,
                    override=self.image_version,
                )
            self.set_version(VERSION_FILE, version)
        else:
            version = self.get_version(RELEASED_VERSION_FILE)
            print(f"Using current app version {version} (no new image release).")

        print(f"Preparing PgSQL release {version} ...")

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
                    "images/pgsql/Dockerfile",
                    "images/pgsql",
                ]
            )
        else:
            print("Skipping image build as requested.")

        print(f"Successfully prepared release {version}")
        return version

    def push(self, version=None):
        """Push release: push Docker images to the container registry."""
        if not version:
            version = self.image_version or self.get_version(VERSION_FILE)

        new_image_released = self.new_image_released
        if new_image_released is None:
            new_image_released = self.confirm(
                "Was a new image version released? [y/N]: ", default=False
            )

        if new_image_released:
            print(f"Pushing PgSQL container images for version {version} ...")
            self.run_command(
                ["docker", "push", f"{self.registry}/{IMAGE_NAME}:{version}"]
            )
            self.run_command(["docker", "push", f"{self.registry}/{IMAGE_NAME}:latest"])
        else:
            print("Skipping image push as no new image was released.")

        print(f"Release {version} pushed successfully!")

    def post(self, version=None):
        """Post-release: git commit/tag/push current state, then bump version for next cycle."""
        self.ensure_clean_working_tree(
            allowed_files=[VERSION_FILE, RELEASED_VERSION_FILE]
        )
        if not version:
            version = self.image_version or self.get_version(VERSION_FILE)

        if self.new_image_released:
            self.set_version(RELEASED_VERSION_FILE, version)

        self.git_ops(
            version_files=[VERSION_FILE, RELEASED_VERSION_FILE],
            tag=f"{IMAGE_NAME}-v{version}",
            message=f"release {IMAGE_NAME} {version}",
        )

        if self.skip_next_dev:
            print("Skipping next development cycle bump (--skip-next-dev).")
            return

        new_image_released = self.new_image_released
        if new_image_released is None:
            new_image_released = self.confirm(
                "Was a new image version released? [y/N]: ", default=False
            )

        updated_files = []
        if new_image_released:
            recommended_next_image = self.bump_version_patch(version)
            if "-alpha" not in recommended_next_image:
                recommended_next_image = f"{recommended_next_image}-alpha"

            print(f"Current app version released: {version}")
            next_app_version = self.prompt(
                f"Enter next app development version [{recommended_next_image}]: ",
                default=recommended_next_image,
                override=self.next_image_version,
            )

            print(f"Starting next app development cycle {next_app_version} ...")
            self.set_version(VERSION_FILE, next_app_version)
            updated_files.append(VERSION_FILE)
        else:
            print("Skipping image version bump as no new image was released.")

        if updated_files:
            confirm = self.confirm(
                "Commit start of next development cycle? [y/N]: ",
                default=False,
                is_git=True,
            )
            if confirm:
                self.git_commit(
                    files=updated_files,
                    message=f"bump version to app={next_app_version}",
                )

    def full(self, version=None):
        """Run full release cycle (prep, push, post)."""
        version = self.prep(version)
        self.push(version)
        self.post(version)
