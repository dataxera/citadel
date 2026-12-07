# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import os
import subprocess
import sys
import re
from pathlib import Path


class BaseReleaser:
    """Base class for releasers with common functionality."""

    def __init__(
        self,
        dry_run=False,
        registry=None,
        chart_registry=None,
        yes=False,
        auto_tag_and_push=False,
        force=False,
        chart_version=None,
        image_version=None,
        next_image_version=None,
        next_chart_version=None,
        release_image=None,
        skip_next_dev=False,
    ):
        """Initialize BaseReleaser with CLI and automation options."""
        self.dry_run = dry_run
        self.registry = registry
        self.chart_registry = chart_registry
        self.yes = yes
        self.auto_tag_and_push = auto_tag_and_push
        self.force = force
        self.chart_version = chart_version
        self.image_version = image_version
        self.next_image_version = next_image_version
        self.next_chart_version = next_chart_version
        self.release_image = release_image
        self.skip_next_dev = skip_next_dev
        self.new_image_released = release_image
        # Root dir is parent of releaser directory
        self.root_dir = Path(__file__).parent.parent.parent.parent.absolute()
        os.chdir(self.root_dir)

    def get_dirty_files(self):
        """Return a list of modified or untracked file paths in the git working tree."""
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            print(f"Error checking git status: {result.stderr.strip()}")
            if self.force:
                return []
            sys.exit(1)

        dirty = []
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            path_part = line[3:].strip()
            if " -> " in path_part:
                orig, new = path_part.split(" -> ", 1)
                dirty.append(Path(orig.strip()).as_posix())
                dirty.append(Path(new.strip()).as_posix())
            else:
                dirty.append(Path(path_part).as_posix())
        return dirty

    def ensure_clean_working_tree(self, allowed_files=None):
        """Abort if there are unexpected uncommitted changes unless --force is set."""
        dirty_files = self.get_dirty_files()
        if not dirty_files:
            return

        allowed = {Path(f).as_posix() for f in (allowed_files or [])}
        unexpected = [f for f in dirty_files if f not in allowed]
        if not unexpected:
            return

        files_display = ", ".join(unexpected)
        if self.force:
            print(
                f"Warning: Working tree has uncommitted changes (proceeding due to --force): {files_display}"
            )
            return

        print(
            "Error: Working tree has uncommitted changes:\n"
            + "\n".join(f"  - {f}" for f in unexpected)
            + "\nCommit or stash your changes, or pass --force to proceed anyway."
        )
        sys.exit(1)

    def confirm(self, prompt_text, default=True, is_git=False):
        """Ask for confirmation or auto-confirm in unattended mode."""
        if is_git and (self.auto_tag_and_push or self.yes):
            print(f"{prompt_text} (auto-confirmed: y)")
            return True
        if self.yes:
            ans = "y" if default else "n"
            print(f"{prompt_text} (auto-selected: {ans})")
            return default
        choice = input(prompt_text).strip().lower()
        if not choice:
            return default
        return choice == "y"

    def should_release_image(self, prompt_text="Release new image version? [y/N]: "):
        """Determine whether to release a new container image from flag or prompt."""
        if self.release_image is not None:
            ans = "y" if self.release_image else "n"
            print(f"{prompt_text} (from flag: {ans})")
            return self.release_image
        return self.confirm(prompt_text, default=False)

    def prompt(self, prompt_text, default, override=None):
        """Prompt user for input, or return override/default in unattended mode."""
        if override is not None:
            print(f"{prompt_text} (from flag: {override})")
            return override
        if self.yes:
            print(f"{prompt_text} (auto-selected: {default})")
            return default
        choice = input(prompt_text).strip()
        return choice or default

    def run_command(self, cmd, check=True, cwd=None):
        """Run a shell command and print it."""
        display_cmd = " ".join(cmd)
        if cwd:
            print(f"Executing (in {cwd}): {display_cmd}")
        else:
            print(f"Executing: {display_cmd}")

        if self.dry_run:
            print(f"  [Dry Run] Skipping: {display_cmd}")
            return True
        try:
            subprocess.run(cmd, check=check, cwd=cwd)
            return True
        except subprocess.CalledProcessError as e:
            print(f"Error executing command: {e}")
            if check:
                sys.exit(1)
            return False

    def get_version(self, version_file):
        """Read current version from a version file."""
        if not os.path.exists(version_file):
            print(f"Error: {version_file} not found!")
            sys.exit(1)
        with open(version_file, "r") as f:
            return f.read().strip()

    def set_version(self, version_file, version):
        """Write version to a version file."""
        print(f"Updating {version_file} to {version} ...")
        if not self.dry_run:
            with open(version_file, "w") as f:
                # Add newline if it's a simple VERSION.txt
                f.write(version + ("\n" if version_file.endswith(".txt") else ""))

    def get_chart_version(self, chart_file):
        """Read current version from Chart.yaml."""
        if not os.path.exists(chart_file):
            print(f"Error: {chart_file} not found!")
            sys.exit(1)
        with open(chart_file, "r") as f:
            content = f.read()
            match = re.search(r"^version: (.*)", content, flags=re.MULTILINE)
            if match:
                return match.group(1).strip()
        print(f"Error: version not found in {chart_file}")
        sys.exit(1)

    def get_chart_app_version(self, chart_file):
        """Read current appVersion from Chart.yaml."""
        if not os.path.exists(chart_file):
            print(f"Error: {chart_file} not found!")
            sys.exit(1)
        with open(chart_file, "r") as f:
            content = f.read()
            match = re.search(r"^appVersion: (.*)", content, flags=re.MULTILINE)
            if match:
                # Remove quotes if present
                version = match.group(1).strip()
                if (version.startswith('"') and version.endswith('"')) or (
                    version.startswith("'") and version.endswith("'")
                ):
                    version = version[1:-1]
                return version
        print(f"Error: appVersion not found in {chart_file}")
        sys.exit(1)

    def bump_version_patch(self, version_str):
        """Increment the patch component or revision number of a version string."""
        # Handle x.x.x-rev.n pattern
        rev_match = re.search(r"^(.*)-rev\.(\d+)$", version_str)
        if rev_match:
            base = rev_match.group(1)
            rev = int(rev_match.group(2))
            return f"{base}-rev.{rev + 1}"

        try:
            # Handle versions with any other suffixes or standard semantic versions
            # We split by '-' to handle things like 4.2.0-beta.1 or purely 4.2.0
            semver_base = version_str.split("-")[0]
            parts = semver_base.split(".")
            if len(parts) >= 3:
                major, minor, patch = map(int, parts[:3])
                return f"{major}.{minor}.{patch + 1}"
            elif len(parts) == 2:
                major, minor = map(int, parts)
                return f"{major}.{minor + 1}.0"
            elif len(parts) == 1:
                major = int(parts[0])
                return f"{major + 1}.0.0"
            return version_str
        except (ValueError, IndexError):
            print(
                f"Warning: Could not automatically bump version {version_str}, returning as is."
            )
            return version_str

    def update_chart(self, chart_file, version=None, app_version=None):
        """Update Chart.yaml with new version and/or appVersion."""
        if not os.path.exists(chart_file):
            print(f"Warning: {chart_file} not found, skipping chart update.")
            return

        updates = []
        if version:
            updates.append(f"version to {version}")
        if app_version:
            updates.append(f"appVersion to {app_version}")

        print(f"Updating {chart_file}: {', '.join(updates)} ...")

        if not self.dry_run:
            with open(chart_file, "r") as f:
                content = f.read()

            if version:
                content = re.sub(
                    r"^version: .*", f"version: {version}", content, flags=re.MULTILINE
                )
            if app_version:
                content = re.sub(
                    r"^appVersion: .*",
                    f'appVersion: "{app_version}"',
                    content,
                    flags=re.MULTILINE,
                )

            with open(chart_file, "w") as f:
                f.write(content)

    def update_pyproject(self, pyproject_file, version):
        """Update pyproject.toml with new project version."""
        if not os.path.exists(pyproject_file):
            print(f"Warning: {pyproject_file} not found, skipping pyproject.toml update.")
            return

        print(f"Updating {pyproject_file} version to {version} ...")
        if not self.dry_run:
            with open(pyproject_file, "r") as f:
                content = f.read()

            content = re.sub(
                r'^version\s*=\s*["\'][^"\']*["\']',
                f'version = "{version}"',
                content,
                count=1,
                flags=re.MULTILINE,
            )

            with open(pyproject_file, "w") as f:
                f.write(content)

    def update_changelog(self, changelog_file, version):
        """Update CHANGELOG.md with new version section."""
        if not os.path.exists(changelog_file):
            print(f"Warning: {changelog_file} not found, skipping changelog update.")
            return

        print(f"Updating {changelog_file} to include {version} ...")
        if not self.dry_run:
            with open(changelog_file, "r") as f:
                lines = f.readlines()

            new_lines = []
            inserted = False
            for line in lines:
                if not inserted and line.startswith("## ["):
                    new_lines.append(f"## [{version}] - Unreleased\n\n")
                    inserted = True
                new_lines.append(line)

            if not inserted:
                new_lines.insert(0, f"## [{version}] - Unreleased\n\n")

            with open(changelog_file, "w") as f:
                f.writelines(new_lines)

    def git_ops(self, version_files, tag, message, commit=True):
        """Common git operations for release."""
        self.ensure_clean_working_tree(allowed_files=version_files)
        if self.confirm(f"Commit, tag and push release {tag}? [y/N]: ", default=False, is_git=True):
            print("Staging changes...")
            self.run_command(["git", "add"] + version_files)

            if commit:
                # Check if there are staged changes before committing
                has_staged = subprocess.run(
                    ["git", "diff", "--cached", "--quiet"],
                    check=False,
                ).returncode != 0
                if has_staged:
                    print(f"Committing {message} ...")
                    self.run_command(["git", "commit", "-m", message])
                else:
                    print("No staged changes to commit, skipping commit.")

            print(f"Tagging {tag} ...")
            self.run_command(["git", "tag", tag])

            print("Pushing to origin...")
            self.run_command(["git", "push"])
            self.run_command(["git", "push", "--tags"])

            print("Git operations completed successfully!")
        else:
            print("Skipping Git operations.")

    def update_values_yaml(self, values_file, tag):
        """Update values.yaml image.tag with the new tag."""
        if not os.path.exists(values_file):
            print(f"Warning: {values_file} not found, skipping values.yaml update.")
            return

        print(f"Updating {values_file} image.tag to {tag} ...")
        if not self.dry_run:
            with open(values_file, "r") as f:
                content = f.read()

            pattern = r"(image:\s*\n\s*repository:[^\n]*\n\s*pullPolicy:[^\n]*\n(?:\s*#[^\n]*\n)*\s*tag:\s*\")[^\"]*(\")"
            content = re.sub(pattern, rf"\g<1>{tag}\2", content)

            with open(values_file, "w") as f:
                f.write(content)

    def git_commit(self, files, message, push=True):
        """Commit files and optionally push."""
        print(f"Committing changes: {message} ...")
        self.run_command(["git", "add"] + files)
        self.run_command(["git", "commit", "-m", message])
        if push:
            print("Pushing to origin...")
            self.run_command(["git", "push"])
        print("Commit completed successfully!")
