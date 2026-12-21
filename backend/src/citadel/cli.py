# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import argparse
import copy
from dataclasses import dataclass
import json
import math
import os
from alembic.config import Config as AlembicConfig
from alembic.command import revision, upgrade, downgrade, history
from typing import Callable
from citadel.config import settings
from citadel.app import app
from sqlmodel import SQLModel, Session, select
import citadel.fw.model
from citadel.datasource_service import (
    DatabaseSource,
)
from citadel.crypto import generate_fernet_key, rotate_key, EncryptionError
from citadel.fw.auth.license_crypto import (
    LicenseValidationError,
    generate_keypair,
    sign_license_payload,
    verify_license_document,
)
from datetime import datetime, timedelta, timezone
import uuid
import asyncio
import time
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import sqlalchemy as sa
import uvicorn
import subprocess
import sys
from pathlib import Path
from .config import logger


def _get_default_config_path() -> str:
    """
    Locate the default alembic.ini file.
    """
    # 1. Check current directory
    local_path = Path("alembic.ini")
    if local_path.exists():
        return str(local_path)

    # 2. Check relative to project installation
    # backend/src/citadel/cli.py -> backend/alembic.ini
    project_path = Path(__file__).parent.parent.parent / "alembic.ini"
    if project_path.exists():
        return str(project_path.resolve())

    return "alembic.ini"


class RunArgs(argparse.Namespace):
    port: int
    host: str
    log_file: str


def handle_run(args: RunArgs):
    log_config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)

    if args.log_file:
        log_path = Path(args.log_file).resolve()
        log_path.parent.mkdir(parents=True, exist_ok=True)

        # Add file formatters
        log_config["formatters"]["file_default"] = {
            "()": "uvicorn.logging.DefaultFormatter",
            "fmt": "%(asctime)s [%(process)d] %(levelprefix)s %(name)s - %(message)s",
            "use_colors": False,
        }
        log_config["formatters"]["file_access"] = {
            "()": "uvicorn.logging.AccessFormatter",
            "fmt": '%(asctime)s [%(process)d] %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
            "use_colors": False,
        }

        # Add file handlers
        log_config["handlers"]["file_default"] = {
            "class": "logging.FileHandler",
            "formatter": "file_default",
            "filename": str(log_path),
            "encoding": "utf-8",
        }
        log_config["handlers"]["file_access"] = {
            "class": "logging.FileHandler",
            "formatter": "file_access",
            "filename": str(log_path),
            "encoding": "utf-8",
        }

        # Add handlers to loggers
        if "uvicorn" in log_config["loggers"]:
            log_config["loggers"]["uvicorn"]["handlers"].append("file_default")
        if "uvicorn.access" in log_config["loggers"]:
            log_config["loggers"]["uvicorn.access"]["handlers"].append("file_access")
        if "uvicorn.error" in log_config["loggers"]:
            log_config["loggers"]["uvicorn.error"]["handlers"] = ["default", "file_default"]
            log_config["loggers"]["uvicorn.error"]["propagate"] = False

        # Add citadel logger configuration
        log_config["loggers"]["citadel"] = {
            "handlers": ["default", "file_default"],
            "level": "INFO",
            "propagate": False,
        }

    uvicorn.run(
        "citadel.app:app",
        reload=True,
        reload_delay=5,
        host=args.host,
        port=args.port,
        log_config=log_config,
    )


class MigrateArgs(argparse.Namespace):
    config: str


def handle_migrate(args: MigrateArgs):
    config = AlembicConfig(args.config)
    config.set_main_option("sqlalchemy.url", settings.db_uri)
    upgrade(config, revision="heads")
    logger.info("Update completed successfully.")


class DowngradeArgs(argparse.Namespace):
    config: str
    revision: str


def handle_downgrade(args: DowngradeArgs):
    config = AlembicConfig(args.config)
    config.set_main_option("sqlalchemy.url", settings.db_uri)
    downgrade(config, revision=args.revision)
    logger.info(f"Downgrade to {args.revision} completed successfully.")


class HistoryArgs(argparse.Namespace):
    config: str
    verbose: bool
    indicate_current: bool


def handle_history(args: HistoryArgs):
    config = AlembicConfig(args.config)
    config.set_main_option("sqlalchemy.url", settings.db_uri)
    history(config, verbose=args.verbose, indicate_current=args.indicate_current)


def handle_reset(args: argparse.Namespace):
    confirm = input("This will drop all tables in the database. Are you sure? (N/y) > ")
    if confirm.lower().strip() != "y":
        logger.info("Aborted")
    engine = sa.create_engine(settings.db_uri)
    with engine.connect() as conn:
        conn.execute(sa.text("drop schema public cascade"))
        conn.execute(sa.text("create schema public"))
        conn.commit()
    logger.info("Database have been emptied")


class RevisionArgs(argparse.Namespace):
    autogenerate: bool
    message: str
    config: str


def handle_revision(args: RevisionArgs):
    """
    Trigger Alembic to generate a new migration.
    """
    # Call Alembic to create a new migration
    config = AlembicConfig(args.config)
    config.set_main_option("sqlalchemy.url", settings.db_uri)
    revision(config, autogenerate=args.autogenerate, message=args.message)
    logger.info("Migration generated successfully.")


class CryptoGenerateKeyArgs(argparse.Namespace):
    pass


def handle_crypto_generate_key(args: CryptoGenerateKeyArgs):
    """
    Generate a new Fernet encryption key.
    """
    key = generate_fernet_key()
    print(f"CITADEL_FERNET_KEY={key}")


class CryptoRotateKeyArgs(argparse.Namespace):
    old_key: str
    new_key: str


def handle_crypto_rotate_key(args: CryptoRotateKeyArgs):
    """
    Rotate encryption keys for all data sources.
    """
    if not args.old_key or not args.new_key:
        logger.error("Both --old-key and --new-key are required")
        return

    logger.info("Starting key rotation for all data sources...")

    # Create database engine and session
    engine = sa.create_engine(settings.db_uri)

    try:
        with Session(engine) as session:
            source_models = [DatabaseSource]
            rotated_count = 0
            total_count = 0

            for model_cls in source_models:
                statement = select(model_cls)
                sources = session.exec(statement).all()
                total_count += len(sources)

                for ds in sources:
                    try:
                        # 1. Rotate the main password field if it exists
                        if ds.password:
                            ds.password = rotate_key(
                                args.old_key, args.new_key, ds.password
                            )
                            session.add(ds)
                            rotated_count += 1
                            logger.info(
                                f"Rotated password for {model_cls.__name__}: {ds.name} (ID: {ds.id})"
                            )

                        # 2. Rotate passwords in parameters if they exist (legacy support)
                        if ds.parameters and "password" in ds.parameters:
                            encrypted_password = ds.parameters["password"]
                            if encrypted_password:
                                ds.parameters["password"] = rotate_key(
                                    args.old_key, args.new_key, encrypted_password
                                )
                                session.add(ds)
                                rotated_count += 1
                                logger.info(
                                    f"Rotated parameter password for {model_cls.__name__}: {ds.name} (ID: {ds.id})"
                                )
                    except EncryptionError as e:
                        logger.error(
                            f"Failed to rotate key for {model_cls.__name__} {ds.name} (ID: {ds.id}): {str(e)}"
                        )
                    except Exception as e:
                        logger.error(
                            f"Unexpected error rotating key for {model_cls.__name__} {ds.name} (ID: {ds.id}): {str(e)}"
                        )

            # Commit all changes
            session.commit()
            logger.info(f"\nKey rotation completed successfully!")
            logger.info(
                f"Rotated {rotated_count} operations out of {total_count} source(s)."
            )
            logger.info(f"\nIMPORTANT: Update CITADEL_FERNET_KEY to the new key.")

    except Exception as e:
        logger.error(f"Failed to rotate keys: {str(e)}")
    finally:
        engine.dispose()


def handle_stack_import(args):
    """Import stack configurations from YAML files."""
    import yaml
    from citadel.service.stack.model import Stack

    path_str = args.path
    if not path_str:
        path_str = str(Path(__file__).parent / "resources" / "stacks")

    import_path = Path(path_str)
    if not import_path.exists() or not import_path.is_dir():
        logger.error(f"Directory {path_str} does not exist")
        sys.exit(1)

    engine = sa.create_engine(settings.db_uri)
    try:
        with Session(engine) as session:
            files = list(import_path.glob("*.yaml")) + list(import_path.glob("*.yml"))
            for yaml_file in files:
                if not yaml_file.is_file():
                    continue
                try:
                    with open(yaml_file, "r") as f:
                        data = yaml.safe_load(f)
                    if not data or "name" not in data or "version" not in data:
                        logger.warning(f"Skipping invalid stack file: {yaml_file}")
                        continue

                    stmt = select(Stack).where(Stack.name == data["name"])
                    stack = session.exec(stmt).first()
                    supported_k8s = data.get("supported_k8s_versions", [])
                    if not isinstance(supported_k8s, list):
                        supported_k8s = []
                    if stack:
                        logger.info(f"Overriding existing stack: {data['name']}")
                        stack.title = data.get("title", stack.title)
                        stack.version = data["version"]
                        stack.supported_k8s_versions = supported_k8s
                        stack.configuration = data.get("configuration", {})
                        session.add(stack)
                    else:
                        logger.info(f"Importing new stack: {data['name']}")
                        stack = Stack(
                            name=data["name"],
                            title=data.get("title", data["name"]),
                            version=data["version"],
                            supported_k8s_versions=supported_k8s,
                            configuration=data.get("configuration", {}),
                        )
                        session.add(stack)
                except Exception as e:
                    logger.error(f"Failed to import {yaml_file}: {e}")
            session.commit()
    finally:
        engine.dispose()
    logger.info("Import completed.")


def run_with_reloader(cmd, watch_dir: str = None):

    """
    Run a command and restart it when files in watch_dir change.
    """
    if watch_dir is None:
        watch_dir = str(Path(__file__).parent)

    class RestartHandler(FileSystemEventHandler):
        def __init__(self, callback):
            self.callback = callback
            self.last_restart = 0

        def on_modified(self, event):
            self._handle_event(event)

        def on_created(self, event):
            self._handle_event(event)

        def on_deleted(self, event):
            self._handle_event(event)

        def on_moved(self, event):
            self._handle_event(event)

        def _handle_event(self, event):
            if event.is_directory or not event.src_path.endswith(".py"):
                return
            current_time = time.time()
            if current_time - self.last_restart > 5:
                logger.info(f"File changed: {event.src_path}. Restarting...")
                self.callback()
                self.last_restart = current_time

    process = None

    def start_process():
        nonlocal process
        if process:
            process.terminate()
            process.wait()
        process = subprocess.Popen(cmd)

    start_process()

    event_handler = RestartHandler(start_process)
    observer = Observer()
    observer.schedule(event_handler, watch_dir, recursive=True)
    observer.start()

    try:
        while True:
            time.sleep(1)
            if process.poll() is not None:
                # Process exited unexpectedly, restart it?
                # For now just wait
                pass
    except KeyboardInterrupt:
        observer.stop()
        if process:
            process.terminate()
    observer.join()


def default_worker_concurrency() -> int:
    """Return the default Celery worker concurrency (CPU count, minimum 4)."""
    return max(4, os.cpu_count() or 4)


def build_worker_command(
    *,
    pool: str | None = None,
    concurrency: int | None = None,
) -> list[str]:
    """Build the Celery worker command using CLI overrides, settings, and CPU defaults."""
    resolved_pool = (pool or settings.celery_worker_pool or "prefork").strip().lower()
    if resolved_pool == "threads":
        raise ValueError(
            "Celery worker pool 'threads' is not supported because the shared asyncpg engine requires separate processes or 'solo'."
        )
    if resolved_pool not in ("prefork", "solo", "gevent", "eventlet"):
        raise ValueError(
            "Celery worker pool must be one of: 'prefork', 'solo', 'gevent', 'eventlet'"
        )
    cmd = [
        sys.executable,
        "-m",
        "celery",
        "-A",
        "citadel.celery_app",
        "worker",
        "--loglevel=info",
        f"--pool={resolved_pool}",
    ]
    if resolved_pool != "solo":
        resolved_concurrency = (
            concurrency
            if concurrency is not None
            else (
                settings.celery_worker_concurrency
                if settings.celery_worker_concurrency is not None
                else default_worker_concurrency()
            )
        )
        if resolved_concurrency < 1:
            raise ValueError("Celery worker concurrency must be at least 1")
        cmd.append(f"--concurrency={resolved_concurrency}")
    return cmd


def handle_scheduler(args: argparse.Namespace):
    """
    Start the Celery scheduler (beat).
    If embedded_worker is True, also start a worker.
    """
    cmd = [
        sys.executable,
        "-m",
        "celery",
        "-A",
        "citadel.celery_app",
        "beat",
        "--loglevel=info",
    ]

    if settings.embedded_worker:
        logger.info("Starting embedded Celery worker...")
        # Start worker in background
        worker_cmd = build_worker_command()
        if args.reload:
            # If reloading, we might want to start the worker with its own reloader too?
            # Or just let the scheduler reloader handle both if they are in the same dir.
            # However, subprocess.Popen doesn't block.
            # For simplicity, if reload is on, we run the worker in a separate reloader process if EMBEDDED.
            # But the scheduler itself will be the main blocking process.
            subprocess.Popen([sys.executable, sys.argv[0], "worker", "--reload"])
        else:
            subprocess.Popen(worker_cmd)

    logger.info("Starting Celery scheduler...")
    if args.reload:
        run_with_reloader(cmd)
    else:
        subprocess.run(cmd)


def handle_worker(args: argparse.Namespace):
    """Start the Celery worker with configured pool and concurrency."""
    logger.info("Starting Celery worker...")
    cmd = build_worker_command(
        pool=getattr(args, "pool", None),
        concurrency=getattr(args, "concurrency", None),
    )
    if args.reload:
        run_with_reloader(cmd)
    else:
        subprocess.run(cmd)


def handle_queue_flush(args: argparse.Namespace):
    """
    Flush/purge all Celery task queues.
    """
    from citadel.celery_app import app
    logger.info("Purging Celery task queues...")
    purged_count = app.control.purge()
    logger.info(f"Purged {purged_count} tasks from the queue.")


def get_parser() -> argparse.ArgumentParser:
    """
    Construct argument parser
    """
    parser = argparse.ArgumentParser(
        description="Citadel CLI",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command")

    # run
    run_cmd = subparsers.add_parser("run", help="Run the application")
    run_cmd.add_argument("-p", "--port", dest="port", type=int, default=8000)
    run_cmd.add_argument("-b", "--bind", dest="host", type=str, default="127.0.0.1")
    run_cmd.add_argument(
        "-l",
        "--log-file",
        dest="log_file",
        type=str,
        default="logs/citadel.log",
        help="Path to log file",
    )
    run_cmd.set_defaults(handler=handle_run)

    # db
    db_cmd = subparsers.add_parser("db", help="Database operations")
    db_cmd.add_argument(
        "-f",
        "--config",
        dest="config",
        type=str,
        default=_get_default_config_path(),
        help="Path to alembic.ini configuration file",
    )
    db_cmd_subparser = db_cmd.add_subparsers(dest="db_command")

    # db migrate
    db_migrate_cmd = db_cmd_subparser.add_parser("migrate", help="Run DB migrations")
    db_migrate_cmd.set_defaults(handler=handle_migrate)

    # db downgrade
    db_downgrade_cmd = db_cmd_subparser.add_parser("downgrade", help="Run DB downgrades")
    db_downgrade_cmd.add_argument(
        "-r", "--revision", dest="revision", type=str, required=True, help="Revision to downgrade to (e.g. -1, base, or a revision ID)"
    )
    db_downgrade_cmd.set_defaults(handler=handle_downgrade)

    # db history
    db_history_cmd = db_cmd_subparser.add_parser("history", help="List database migrations")
    db_history_cmd.add_argument(
        "-v", "--verbose", action="store_true", help="Use more verbose output"
    )
    db_history_cmd.add_argument(
        "-c", "--current", dest="indicate_current", action="store_true", help="Indicate current revision"
    )
    db_history_cmd.set_defaults(handler=handle_history)

    # db create migration
    db_revision_cmd = db_cmd_subparser.add_parser(
        "revision", help="Generate DB migration"
    )
    db_revision_cmd.add_argument(
        "-m", "--message", dest="message", required=True, type=str
    )
    db_revision_cmd.add_argument(
        "-a", "--autogenerate", dest="autogenerate", action="store_true", default=False
    )
    db_revision_cmd.set_defaults(handler=handle_revision)

    # db reset
    if settings.enable_db_reset:
        db_reset_cmd = db_cmd_subparser.add_parser(
            "reset", help="Drop and reset database"
        )
        db_reset_cmd.set_defaults(handler=handle_reset)

    # crypto
    crypto_cmd = subparsers.add_parser("crypto", help="Cryptographic operations")
    crypto_cmd_subparser = crypto_cmd.add_subparsers(dest="crypto_command")

    # crypto generate-key
    crypto_generate_key_cmd = crypto_cmd_subparser.add_parser(
        "generate-key", help="Generate a new Fernet encryption key"
    )
    crypto_generate_key_cmd.set_defaults(handler=handle_crypto_generate_key)

    # crypto rotate-key
    crypto_rotate_key_cmd = crypto_cmd_subparser.add_parser(
        "rotate-key", help="Rotate encryption keys for all data sources"
    )
    crypto_rotate_key_cmd.add_argument(
        "--old-key",
        dest="old_key",
        required=True,
        type=str,
        help="Current encryption key",
    )
    crypto_rotate_key_cmd.add_argument(
        "--new-key", dest="new_key", required=True, type=str, help="New encryption key"
    )
    crypto_rotate_key_cmd.set_defaults(handler=handle_crypto_rotate_key)

    # scheduler
    scheduler_cmd = subparsers.add_parser("scheduler", help="Start Celery scheduler")
    scheduler_cmd.add_argument(
        "--reload", action="store_true", help="Auto-reload on code changes"
    )
    scheduler_cmd.set_defaults(handler=handle_scheduler)

    # worker
    worker_cmd = subparsers.add_parser("worker", help="Start Celery worker")
    worker_cmd.add_argument(
        "--reload", action="store_true", help="Auto-reload on code changes"
    )
    worker_cmd.add_argument(
        "--pool",
        type=str,
        default=None,
        help="Celery worker pool (prefork, solo, gevent, eventlet)",
    )
    worker_cmd.add_argument(
        "-c",
        "--concurrency",
        type=int,
        default=None,
        help="Celery worker concurrency (defaults to max(4, CPU count))",
    )
    worker_cmd.set_defaults(handler=handle_worker)

    # stack
    stack_cmd = subparsers.add_parser("stack", help="Stack operations")
    stack_cmd_subparser = stack_cmd.add_subparsers(dest="stack_command")

    # stack import
    stack_import_cmd = stack_cmd_subparser.add_parser(
        "import", help="Import default stacks from yaml files"
    )
    stack_import_cmd.add_argument(
        "--path",
        dest="path",
        type=str,
        default=None,
        help="Path to directory containing stack YAML files",
    )
    stack_import_cmd.set_defaults(handler=handle_stack_import)

    # queue
    queue_cmd = subparsers.add_parser("queue", help="Queue operations")
    queue_cmd_subparser = queue_cmd.add_subparsers(dest="queue_command")

    # queue flush
    queue_flush_cmd = queue_cmd_subparser.add_parser(
        "flush", help="Flush the Celery task queue"
    )
    queue_flush_cmd.set_defaults(handler=handle_queue_flush)

    # license
    license_cmd = subparsers.add_parser("license", help="Enterprise license keygen, signing, and verification")
    license_cmd_subparser = license_cmd.add_subparsers(dest="license_command")

    # license keygen
    license_keygen_cmd = license_cmd_subparser.add_parser(
        "keygen", help="Generate an Ed25519 keypair for signing enterprise licenses"
    )
    license_keygen_cmd.add_argument(
        "--out-dir", default=".", help="Directory to write koslab-private.pem and koslab-public.pem"
    )
    license_keygen_cmd.set_defaults(handler=handle_license_keygen)

    # license sign
    license_sign_cmd = license_cmd_subparser.add_parser(
        "sign", help="Sign a new enterprise license file with an Ed25519 private key"
    )
    license_sign_cmd.add_argument("--private-key", required=True, help="Path to Ed25519 private key PEM")
    license_sign_cmd.add_argument("--request-file", default=None, help="Path to license-request.json (or '-' for stdin)")
    license_sign_cmd.add_argument("--stdin", action="store_true", help="Read license-request JSON from stdin")
    license_sign_cmd.add_argument("--default-vcpu", type=int, default=None, help="Fallback vCPU per cluster if cpu_total is 0")
    license_sign_cmd.add_argument("-y", "--yes", action="store_true", help="Non-interactive mode (use suggested vCPU without prompting)")
    license_sign_cmd.add_argument("--installation-id", default=None, help="Target Citadel installation ID (INST-...)")
    license_sign_cmd.add_argument(
        "--cluster",
        action="append",
        default=None,
        dest="clusters",
        help="Cluster allocation as '<cluster_uid>:<environment>:<vcpu>' (repeatable)",
    )
    license_sign_cmd.add_argument("--customer", required=True, help="Customer / Licensee legal name")
    license_sign_cmd.add_argument("--email", default=None, help="Customer contact email")
    license_sign_cmd.add_argument("--order-ref", default=None, help="Order reference ID")
    license_sign_cmd.add_argument("--license-id", default=None, help="Unique license ID (auto-generated if omitted)")
    license_sign_cmd.add_argument("--days", type=int, default=365, help="Validity duration in days (default: 365)")
    license_sign_cmd.add_argument("--out", default="citadel-enterprise.lic", help="Output .lic file path")
    license_sign_cmd.set_defaults(handler=handle_license_sign)

    # license verify
    license_verify_cmd = license_cmd_subparser.add_parser(
        "verify", help="Verify an enterprise license file against an Ed25519 public key"
    )
    license_verify_cmd.add_argument("license_file", help="Path to .lic / .json license file")
    license_verify_cmd.add_argument("--public-key", default=None, help="Optional path to Ed25519 public key PEM")
    license_verify_cmd.add_argument("--installation-id", default=None, help="Optional expected installation ID")
    license_verify_cmd.set_defaults(handler=handle_license_verify)

    return parser



class MainArgs(argparse.Namespace):
    handler: Callable[[argparse.Namespace], None]


def handle_license_keygen(args: argparse.Namespace):
    """Generate an Ed25519 keypair for signing enterprise licenses."""
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    private_pem, public_pem = generate_keypair()
    priv_path = out_dir / "koslab-private.pem"
    pub_path = out_dir / "koslab-public.pem"
    priv_path.write_text(private_pem, encoding="utf-8")
    pub_path.write_text(public_pem, encoding="utf-8")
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


def handle_license_sign(args: argparse.Namespace):
    """Sign an enterprise license file with an Ed25519 private key."""
    private_pem = Path(args.private_key).read_text(encoding="utf-8")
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
                        f"Cluster '{c_name}' in request JSON has no cluster_id (sync cluster in Citadel first).",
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
                        f"Invalid cpu_total/licensed_vcpu for cluster '{c_uid}'. Pass --default-vcpu.",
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
            print(f"Invalid --cluster '{spec}'. Expected '<cluster_uid>:<environment>:<vcpu>'.", file=sys.stderr)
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
    signed = sign_license_payload(payload, private_pem)
    out_path = Path(args.out)
    out_path.write_text(signed, encoding="utf-8")
    print(f"Signed enterprise license written to {out_path} (ID: {payload['license_id']})")


def handle_license_verify(args: argparse.Namespace):
    """Verify an enterprise license file against an Ed25519 public key."""
    raw = Path(args.license_file).read_text(encoding="utf-8")
    try:
        verified = verify_license_document(
            raw,
            public_key_pem=args.public_key,
            expected_installation_id=args.installation_id,
        )
    except LicenseValidationError as exc:
        print(f"INVALID LICENSE: {exc}")
        sys.exit(1)
    print(
        f"VALID ({verified.status}): {verified.license_id} | Customer: {verified.customer_name} | "
        f"vCPU: {verified.licensed_vcpu} | Expires: {verified.expires_at.isoformat()} ({verified.days_remaining}d left)"
    )


def main():
    parser = get_parser()
    args: MainArgs = parser.parse_args()
    if hasattr(args, "handler"):
        args.handler(args)
    else:
        parser.print_help()
