#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

set -euo pipefail

echo "Sweeping orphaned citadel-e2e-* namespaces and ArgoCD Applications..."

if kubectl get crd applications.argoproj.io >/dev/null 2>&1; then
  apps=$(kubectl get applications.argoproj.io -A -o jsonpath='{range .items[*]}{.metadata.namespace}{" "}{.metadata.name}{" "}{.spec.destination.namespace}{"\n"}{end}' | awk '$3 ~ /^citadel-e2e-/ {print $1, $2}' || true)
  if [ -n "$apps" ]; then
    while IFS=' ' read -r ns name; do
      echo "Deleting ArgoCD Application: $ns/$name"
      kubectl patch application.argoproj.io -n "$ns" "$name" --type=merge -p '{"metadata":{"finalizers":null}}' >/dev/null 2>&1 || true
      kubectl delete application.argoproj.io -n "$ns" "$name" --ignore-not-found=true --wait=false
    done <<< "$apps"
  else
    echo "No citadel-e2e-* ArgoCD Applications found."
  fi
fi

if kubectl get crd appprojects.argoproj.io >/dev/null 2>&1; then
  appprojects=$(kubectl get appprojects.argoproj.io -n argocd -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | grep '^citadel-e2e-' || true)
  if [ -n "$appprojects" ]; then
    while IFS= read -r proj; do
      echo "Deleting ArgoCD AppProject: argocd/$proj"
      kubectl delete appproject.argoproj.io -n argocd "$proj" --ignore-not-found=true --wait=false
    done <<< "$appprojects"
  fi
fi

namespaces=$(kubectl get ns -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | grep '^citadel-e2e-' || true)
if [ -n "$namespaces" ]; then
  while IFS= read -r ns; do
    echo "Deleting namespace: $ns"
    kubectl delete ns "$ns" --ignore-not-found=true --wait=false
  done <<< "$namespaces"
else
  echo "No citadel-e2e-* namespaces found."
fi

echo "Cleanup complete."
