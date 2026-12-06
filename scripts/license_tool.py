#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Standalone offline Ed25519 license keygen, signing, and verification tool.

Requires only Python 3.11+ and the ``cryptography`` package (no Citadel DB or server needed).
Keys MUST be Ed25519 (PEM-encoded PKCS#8 private key / SubjectPublicKeyInfo public key).

Usage:
  python scripts/license_tool.py keygen --out-dir ./keys
  python scripts/license_tool.py sign --private-key ./keys/koslab-private.pem --request-file license-request.json --customer "Acme Corp" --out acme.lic
  cat license-request.json | python scripts/license_tool.py sign --private-key ./keys/koslab-private.pem --stdin --customer "Acme Corp" --out acme.lic
  python scripts/license_tool.py sign --private-key ./keys/koslab-private.pem --installation-id INST-... --cluster <uid>:production:128 --customer "Acme Corp" --out acme.lic
  python scripts/license_tool.py verify acme.lic --public-key ./keys/koslab-public.pem
"""

import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sys
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

FORMAT_V1 = "citadel-enterprise-license-v1"
ALG_ED25519 = "Ed25519"


def canonical_bytes(payload: dict) -> bytes:
    """Serialize payload deterministically for Ed25519 signing."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def b64url_encode(data: bytes) -> str:
    """Encode bytes as unpadded base64url ASCII string."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(data: str) -> bytes:
    """Decode unpadded or padded base64url ASCII string."""
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def cmd_keygen(args: argparse.Namespace) -> None:
    """Generate an Ed25519 keypair."""
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    private_key = Ed25519PrivateKey.generate()
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    priv_path = out_dir / "koslab-private.pem"
    pub_path = out_dir / "koslab-public.pem"
    priv_path.write_bytes(priv_pem)
    pub_path.write_bytes(pub_pem)
    print(f"Generated Ed25519 keypair:\n  Private (keep offline!): {priv_path}\n  Public: {pub_path}")


def _prompt_line(prompt_text: str, stdin_consumed: bool = False) -> str:
    """Prompt the user for input via stdin, or /dev/tty if stdin was already consumed."""
    if not stdin_consumed:
        return input(prompt_text)
    with open("/dev/tty", "r", encoding="utf-8") as tty_in:
        sys.stdout.write(prompt_text)
        sys.stdout.flush()
        return tty_in.readline().rstrip("\r\n")


def _prompt_cluster_vcpu(
    c_name: str,
    c_uid: str,
    c_env: str,
    suggested_vcpu: int,
    stdin_consumed: bool = False,
) -> int:
    """Ask the issuer how many vCPUs to allocate for a cluster."""
    default_hint = f" [{suggested_vcpu}]" if suggested_vcpu > 0 else ""
    while True:
        raw = _prompt_line(
            f"Licensed vCPU for cluster '{c_name}' ({c_env}, {c_uid}){default_hint}: ",
            stdin_consumed=stdin_consumed,
        ).strip()
        if not raw and suggested_vcpu > 0:
            return suggested_vcpu
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
        print("Please enter a positive integer for vCPU allocation.", file=sys.stderr)


def cmd_sign(args: argparse.Namespace) -> None:
    """Sign an enterprise license file with an Ed25519 private key."""
    key = serialization.load_pem_private_key(Path(args.private_key).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        print("Error: private key must be Ed25519.", file=sys.stderr)
        sys.exit(1)

    now = datetime.now(timezone.utc)
    installation_id = args.installation_id
    clusters = []

    if args.request_file or args.stdin:
        stdin_consumed = bool(args.stdin or args.request_file == "-")
        raw_req = (
            sys.stdin.read()
            if stdin_consumed
            else Path(args.request_file).read_text(encoding="utf-8")
        )
        req_data = json.loads(raw_req)
        if not installation_id:
            installation_id = req_data.get("installation_id")
        if not args.clusters:
            for item in req_data.get("clusters", []):
                c_uid = item.get("cluster_id")
                if not c_uid:
                    c_name = item.get("name") or "unknown"
                    print(
                        f"Error: cluster '{c_name}' in request JSON has no cluster_id (sync cluster in Citadel first).",
                        file=sys.stderr,
                    )
                    sys.exit(1)
                suggested = int(
                    item.get("licensed_vcpu")
                    or args.default_vcpu
                    or math.ceil(float(item.get("cpu_total") or 0))
                )
                if args.yes or item.get("licensed_vcpu"):
                    vcpu = suggested
                else:
                    c_name = item.get("name") or str(c_uid)
                    c_env = str(item.get("environment", "production")).lower()
                    vcpu = _prompt_cluster_vcpu(
                        c_name, str(c_uid), c_env, suggested, stdin_consumed=stdin_consumed
                    )
                if vcpu <= 0:
                    print(
                        f"Error: cluster '{c_uid}' has no valid cpu_total/licensed_vcpu. Pass --default-vcpu.",
                        file=sys.stderr,
                    )
                    sys.exit(1)
                clusters.append(
                    {
                        "cluster_id": str(c_uid),
                        "environment": str(item.get("environment", "production")).lower(),
                        "licensed_vcpu": vcpu,
                    }
                )

    for spec in args.clusters or []:
        parts = spec.split(":")
        if len(parts) != 3:
            print(f"Error: invalid --cluster '{spec}'. Expected '<cluster_uid>:<environment>:<vcpu>'.", file=sys.stderr)
            sys.exit(1)
        c_uid, c_env, c_vcpu_str = parts[0].strip(), parts[1].strip().lower(), parts[2].strip()
        clusters.append(
            {
                "cluster_id": c_uid,
                "environment": c_env,
                "licensed_vcpu": int(c_vcpu_str),
            }
        )

    if not installation_id or not clusters:
        print("Error: --installation-id and at least one --cluster (or --request-file) are required.", file=sys.stderr)
        sys.exit(1)

    payload = {
        "license_id": args.license_id or f"LIC-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}",
        "installation_id": installation_id,
        "customer_name": args.customer,
        "customer_email": args.email,
        "order_ref": args.order_ref,
        "edition": "enterprise",
        "clusters": clusters,
        "issued_at": now.isoformat(),
        "not_before": now.isoformat(),
        "expires_at": (now + timedelta(days=args.days)).isoformat(),
    }
    signature = key.sign(canonical_bytes(payload))
    doc = {
        "format": FORMAT_V1,
        "alg": ALG_ED25519,
        "payload": payload,
        "signature": b64url_encode(signature),
    }
    Path(args.out).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(f"Signed enterprise license written to {args.out} (ID: {payload['license_id']})")


def cmd_verify(args: argparse.Namespace) -> None:
    """Verify an enterprise license file against an Ed25519 public key."""
    pub = serialization.load_pem_public_key(Path(args.public_key).read_bytes())
    if not isinstance(pub, Ed25519PublicKey):
        print("Error: public key must be Ed25519.", file=sys.stderr)
        sys.exit(1)

    doc = json.loads(Path(args.license_file).read_text(encoding="utf-8"))
    if doc.get("format") != FORMAT_V1 or doc.get("alg") != ALG_ED25519:
        print("INVALID: unsupported format or algorithm.", file=sys.stderr)
        sys.exit(1)

    try:
        pub.verify(b64url_decode(doc["signature"]), canonical_bytes(doc["payload"]))
    except InvalidSignature:
        print("INVALID: signature verification failed.", file=sys.stderr)
        sys.exit(1)

    payload = doc["payload"]
    if args.installation_id and payload.get("installation_id") != args.installation_id:
        print("INVALID: installation_id mismatch.", file=sys.stderr)
        sys.exit(1)

    total_vcpu = sum(c["licensed_vcpu"] for c in payload.get("clusters", []))
    print(
        f"VALID: {payload['license_id']} | Installation: {payload.get('installation_id')} | "
        f"Customer: {payload['customer_name']} | Clusters: {len(payload.get('clusters', []))} | "
        f"Total vCPU: {total_vcpu} | Expires: {payload['expires_at']}"
    )


def main() -> None:
    """Entrypoint for offline license signing tool."""
    parser = argparse.ArgumentParser(description="Citadel Enterprise License Ed25519 Signing Tool")
    sub = parser.add_subparsers(dest="command", required=True)

    p_keygen = sub.add_parser("keygen", help="Generate Ed25519 keypair")
    p_keygen.add_argument("--out-dir", default=".", help="Output directory")
    p_keygen.set_defaults(func=cmd_keygen)

    p_sign = sub.add_parser("sign", help="Sign a .lic license file")
    p_sign.add_argument("--private-key", required=True, help="Ed25519 private key PEM path")
    p_sign.add_argument("--request-file", default=None, help="Path to license-request.json (or '-' for stdin)")
    p_sign.add_argument("--stdin", action="store_true", help="Read license-request JSON from stdin")
    p_sign.add_argument("--default-vcpu", type=int, default=None, help="Fallback vCPU per cluster if cpu_total is 0")
    p_sign.add_argument("-y", "--yes", action="store_true", help="Non-interactive mode (use suggested vCPU without prompting)")
    p_sign.add_argument("--installation-id", default=None, help="Target Citadel installation ID (INST-...)")
    p_sign.add_argument(
        "--cluster",
        action="append",
        default=None,
        dest="clusters",
        help="Cluster allocation as '<cluster_uid>:<environment>:<vcpu>' (repeatable)",
    )
    p_sign.add_argument("--customer", required=True, help="Customer legal name")
    p_sign.add_argument("--email", default=None, help="Customer email")
    p_sign.add_argument("--order-ref", default=None, help="Order reference")
    p_sign.add_argument("--license-id", default=None, help="License ID")
    p_sign.add_argument("--days", type=int, default=365, help="Validity in days")
    p_sign.add_argument("--out", default="citadel-enterprise.lic", help="Output file path")
    p_sign.set_defaults(func=cmd_sign)

    p_verify = sub.add_parser("verify", help="Verify a .lic license file")
    p_verify.add_argument("license_file", help="Path to .lic file")
    p_verify.add_argument("--public-key", required=True, help="Ed25519 public key PEM path")
    p_verify.add_argument("--installation-id", default=None, help="Optional expected installation ID")
    p_verify.set_defaults(func=cmd_verify)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
