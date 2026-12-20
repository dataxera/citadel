---
name: Citadel Stack Release
description: Procedure for creating a new Citadel stack YAML (e.g., citadel-0.1.1.yml) and upgrading component chart and image versions safely across multiple stacks.
---
# Citadel Stack Release

Use this skill whenever creating a new Citadel stack version (e.g., `citadel-0.1.1`) or upgrading a platform service or core Kubernetes integration in a stack.

---

## 1. Create the New Stack YAML

1. Keep existing stack files in `backend/src/citadel/resources/stacks/` intact so clusters pinned to earlier stacks (e.g. `citadel-0.1.0`) continue to work.
2. Copy the previous stack file to `backend/src/citadel/resources/stacks/citadel-<new_version>.yml`.
3. Update the top-level metadata:
   ```yaml
   name: citadel-<new_version>
   title: Citadel <new_version>
   version: <new_version>
   ```
4. Ensure `configuration.cluster_integrations` and `configuration.project_integrations` explicitly list every cluster integration and project integration supported by this stack version (e.g., adding `fdb_operator` only to stacks that define `components.fdb-operator`).

---

## 2. Resolve Compatible Chart & Helper Image Versions

When upgrading a component (e.g. `argocd` to `v3.3.19`):

1. **Check the Helm chart index** (`index.yaml` from the chart's `repo` URL) to find the chart `version` whose `appVersion` matches (or is the latest in the target minor series, e.g. `argo/argo-cd` `9.5.11` for `v3.3.x`).
2. **Inspect the chart's `values.yaml`** (and upstream release manifests if overriding `main` to a newer patch like `v3.3.19`) to verify:
   - Exact Helm value key paths (e.g. `global.image.repository/tag`, `dex.image.repository/tag`, `redis.image.repository/tag`).
   - Compatible helper/sidecar image tags (`dex`, `redis`, etc.) shipped with that chart/release.
3. **Pin every chart version and image tag** in `citadel-<new_version>.yml` (never `latest`).

---

## 3. Keep `actions.py` Free of Hardcoded Version/Image Fallbacks

Because users can select any stack (`0.1.0`, `0.1.1`, or a custom stack) or omit overrides:

- **Do NOT** hardcode a specific stack's chart `version` or image `repository`/`tag` as fallback defaults in `backend/src/citadel/service/k8s_cluster/actions.py`.
- Pass `""` for `default_version`, `default_image`, and `default_tag` in `resolve_integration_chart` / `resolve_integration_image`.
- Only include `--version` and `--set` image keys when non-empty values are returned by the stack, so Helm follows the chart's own `values.yaml` defaults when unset:
  ```python
  repo_url, chart_name, version = await self.resolve_integration_chart(
      "argocd", "main", "https://argoproj.github.io/argo-helm", "argo/argo-cd", ""
  )
  main_img, main_tag = await self.resolve_integration_image("argocd", "main")
  # Only populate set_vals entries when img / tag are non-empty,
  # and pass set_vals=set_vals or None, version=version or None.
  ```

---

## 4. Verification

1. Validate the new stack YAML parses cleanly:
   ```bash
   uv run --package citadel python -c "import yaml; yaml.safe_load(open('backend/src/citadel/resources/stacks/citadel-<new_version>.yml'))"
   ```
2. Run the stack, platform service, and k8s cluster unit tests:
   ```bash
   uv run --package citadel pytest backend/tests/platform_service/ backend/tests/service/test_stack.py backend/tests/service/k8s_cluster/test_k8s_cluster.py
   ```
   (Unit tests use `backend/tests/resources/test-stack.yml`, so adding a new production stack must not break them.)
