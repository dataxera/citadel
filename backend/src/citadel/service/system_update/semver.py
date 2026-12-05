# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
from dataclasses import dataclass
from functools import total_ordering
from typing import Optional

VALID_CHANNELS = ("stable", "rc", "beta", "alpha")
CHANNEL_RANK = {"stable": 0, "rc": 1, "beta": 2, "alpha": 3}

_SEMVER_RE = re.compile(
    r"^v?"
    r"(?P<major>0|[1-9]\d*)\."
    r"(?P<minor>0|[1-9]\d*)\."
    r"(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def _parse_prerelease_ident(ident: str) -> tuple[int, int | str]:
    """Return a SemVer 2.0.0 sort key for a single pre-release identifier."""
    if ident.isdigit():
        return (0, int(ident))
    return (1, ident)


@total_ordering
@dataclass(frozen=True)
class SemVer:
    """Strict SemVer 2.0.0 representation supporting arbitrary pre-release tags."""

    major: int
    minor: int
    patch: int
    prerelease: Optional[str] = None
    build: Optional[str] = None

    @property
    def raw(self) -> str:
        """Return canonical string without leading 'v' or build metadata."""
        base = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            return f"{base}-{self.prerelease}"
        return base

    def _compare_key(self) -> tuple:
        core = (self.major, self.minor, self.patch)
        if self.prerelease is None:
            # Stable release has higher precedence than any pre-release
            return (core, 1, ())
        idents = tuple(_parse_prerelease_ident(p) for p in self.prerelease.split("."))
        return (core, 0, idents)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._compare_key() == other._compare_key()

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._compare_key() < other._compare_key()


def parse_semver(version_str: str) -> SemVer:
    """Parse a SemVer 2.0.0 string (with optional leading 'v') into a SemVer object."""
    cleaned = version_str.strip()
    match = _SEMVER_RE.match(cleaned)
    if not match:
        raise ValueError(f"Invalid SemVer 2.0.0 version: {version_str!r}")
    return SemVer(
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=match.group("prerelease"),
        build=match.group("build"),
    )


def classify_release_channel(version_str: str) -> str:
    """Classify a SemVer 2.0.0 tag into one of: 'stable', 'rc', 'beta', or 'alpha'."""
    sv = parse_semver(version_str)
    if sv.prerelease is None:
        return "stable"

    first_ident = sv.prerelease.split(".")[0].lower()
    if first_ident.startswith("rc"):
        return "rc"
    if first_ident.startswith("beta"):
        return "beta"
    # Includes alpha, patch, hotfix, dev, internal, etc.
    return "alpha"


def is_version_eligible_for_channel(version_str: str, channel: str) -> bool:
    """Return True if version_str is eligible under the configured release channel."""
    if channel not in CHANNEL_RANK:
        raise ValueError(f"Unsupported release channel: {channel!r}")
    release_tier = classify_release_channel(version_str)
    return CHANNEL_RANK[release_tier] <= CHANNEL_RANK[channel]
