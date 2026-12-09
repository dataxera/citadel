---
name: Citadel Release Changelog & Discord Announcement
description: Procedure for analyzing changes in the current Citadel release compared to the previous release, updating CHANGELOG.md, and drafting a Discord announcement.
---
# Citadel Release Changelog & Discord Announcement

Use this skill when the user asks to prepare the changelog for the current release, summarize changes since the previous release, or draft a Discord release announcement.

---

## 1. Identify Current & Previous Releases

1. Read `VERSION.txt` and the top of `CHANGELOG.md` to see the current version and what has already been documented.
2. List recent release tags with dates:
   ```bash
   git for-each-ref --sort=-creatordate --format '%(refname:short) %(creatordate:short)' refs/tags | head -n 15
   ```
3. Determine the target release range:
   - Typically the latest `v*` tag (e.g., `v0.3.7`) vs the immediately preceding `v*` tag (e.g., `v0.3.6`).
   - If `HEAD` is on a post-release `-alpha` bump commit (e.g., `0.3.8-alpha` right after `v0.3.7`), compare `v0.3.6..v0.3.7` unless there are unreleased feature commits on `HEAD` intended for a new release.
   - If intermediate patch releases have empty `Unreleased` sections in `CHANGELOG.md`, check whether the user wants notes for just the latest release or a rollup across multiple tags.

---

## 2. Analyze Changes

1. List commits in the release range:
   ```bash
   git log --oneline <prev_tag>..<curr_tag>
   ```
2. Inspect commit stats (and specific diffs if commit titles are ambiguous) to verify exact scope, component names, and behavior:
   ```bash
   git log <prev_tag>..<curr_tag> --stat --no-merges
   ```
3. Group meaningful user-facing changes into:
   - **Added**: New features, UI controls, endpoints, tunables, or integrations.
   - **Changed**: Behavioral changes, dependency removals/replacements, defaults.
   - **Fixed**: Bug fixes, UI/status corrections, reliability improvements.
   - Skip purely internal noise (version bump commits, `uv.lock` updates, squashed migration chores) unless they carry user-facing impact (e.g., breaking migration resets).

---

## 3. Update `CHANGELOG.md`

1. Follow the existing [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) format in `CHANGELOG.md`.
2. Replace `## [<version>-alpha] - Unreleased` (or insert above the previous release) with `## [<version>] - YYYY-MM-DD` using the tag/release date.
3. Add concise, accurate bullets under `### Added`, `### Changed`, and `### Fixed` (omit empty sections).

---

## 4. Draft the Discord Announcement

Present a ready-to-copy Discord message inside a `markdown` fenced code block:
- Start with a clear header (e.g., `🚀 **Citadel v<version> is out!**` and `Here's what's new since v<prev_version>:`).
- Group highlights into scannable emoji-prefixed sections (e.g., Resource Tuning, Sync & Cluster Safety, Visibility & Updates, Installation).
- Keep bullets concise, user-focused, and accurate to the verified commits—avoid internal file paths or migration IDs unless relevant to operators.
