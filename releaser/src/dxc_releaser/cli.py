# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import click
from .citadel import CitadelReleaser
from .hms import HMSReleaser
from .superset import SupersetReleaser
from .trino import TrinoReleaser
from .airflow import AirflowReleaser
from .kafka import KafkaReleaser
from .pgsql import PgSqlReleaser
from .custom_app import CustomAppReleaser
from .fdb_operator import FdbOperatorReleaser
from .foundationdb import FoundationDBReleaser
from .doris import DorisReleaser
from .doris_disaggregated import DorisDisaggregatedReleaser
from .project_integrations import ProjectIntegrationsReleaser


@click.group()
@click.option("--dry-run", is_flag=True, help="Show commands without executing them")
@click.option("--registry", help="Alternative image registry URL")
@click.option("--chart-registry", help="Alternative Helm chart registry URL (OCI)")
@click.option(
    "-y",
    "--yes",
    "--non-interactive",
    "yes",
    is_flag=True,
    help="Run in unattended mode (auto-confirm git ops if tree is clean, use defaults for prompts)",
)
@click.option("--auto-tag-and-push", is_flag=True, help="Auto-confirm Git commit/tag/push operations")
@click.option(
    "--force",
    is_flag=True,
    help="Proceed even if there are uncommitted changes in the working tree",
)
@click.pass_context
def cli(ctx, dry_run, registry, chart_registry, yes, auto_tag_and_push, force):
    """Citadel Releaser CLI"""
    from .settings import settings

    ctx.ensure_object(dict)
    ctx.obj["dry_run"] = dry_run
    ctx.obj["registry"] = registry or settings.registry
    ctx.obj["chart_registry"] = chart_registry or settings.chart_registry
    ctx.obj["yes"] = yes
    ctx.obj["auto_tag_and_push"] = auto_tag_and_push
    ctx.obj["force"] = force


@cli.group()
def citadel():
    """Citadel core application release commands"""
    pass


@cli.group()
def hms():
    """Hive Metastore release commands"""
    pass


@cli.group()
def superset():
    """Superset release commands"""
    pass





@cli.group()
def trino():
    """Trino release commands"""
    pass


@cli.group()
def airflow():
    """Apache Airflow release commands"""
    pass


@cli.group()
def kafka():
    """Apache Kafka release commands"""
    pass


@cli.group()
def pgsql():
    """PostgreSQL image release commands"""
    pass


@cli.group(name="custom-app")
def custom_app():
    """Custom App Helm chart release commands"""
    pass


@cli.group(name="project-integrations")
def project_integrations():
    """Project Integrations (citadel-probe & Helm chart) release commands"""
    pass


@cli.group(name="fdb-operator")
def fdb_operator():
    """FoundationDB Operator Helm chart release commands"""
    pass


@cli.group()
def foundationdb():
    """FoundationDB Helm chart release commands"""
    pass


@cli.group()
def doris():
    """Citadel doris Helm chart release commands"""
    pass


@cli.group(name="doris-disaggregated")
def doris_disaggregated():
    """Citadel doris-disaggregated Helm chart release commands"""
    pass


def _common_release_options(func):
    """Attach common automation options to release subcommands."""
    options = [
        click.argument("version", required=False),
        click.option("--image-version", default=None, help="Container image version to release (requires --release-image)"),
        click.option("--chart-version", default=None, help="Chart version to release"),
        click.option("--next-image-version", default=None, help="Next image development version"),
        click.option("--next-chart-version", default=None, help="Next chart development version"),
        click.option(
            "--release-image/--no-release-image",
            default=None,
            help="Explicitly enable or disable container image release/push",
        ),
        click.option(
            "--skip-next-dev",
            is_flag=True,
            help="Skip bumping to the next development cycle in post-release",
        ),
    ]
    for opt in reversed(options):
        func = opt(func)
    return func


def _project_integrations_extra_options(func):
    """Attach independent citadel-probe and citadel-wireguard options."""
    options = [
        click.option(
            "--probe-image-version",
            default=None,
            help="citadel-probe image version to release (requires --release-probe-image or --release-image)",
        ),
        click.option(
            "--next-probe-image-version",
            default=None,
            help="Next citadel-probe image development version",
        ),
        click.option(
            "--release-probe-image/--no-release-probe-image",
            default=None,
            help="Explicitly enable or disable citadel-probe image release/push",
        ),
        click.option(
            "--wireguard-image-version",
            default=None,
            help="citadel-wireguard image version to release (requires --release-wireguard-image or --release-image)",
        ),
        click.option(
            "--next-wireguard-image-version",
            default=None,
            help="Next citadel-wireguard image development version",
        ),
        click.option(
            "--release-wireguard-image/--no-release-wireguard-image",
            default=None,
            help="Explicitly enable or disable citadel-wireguard image release/push",
        ),
    ]
    for opt in reversed(options):
        func = opt(func)
    return func


def _build_releaser(
    ctx,
    releaser_class,
    image_version=None,
    chart_version=None,
    next_image_version=None,
    next_chart_version=None,
    release_image=None,
    skip_next_dev=False,
    extra_kwargs=None,
):
    """Instantiate a releaser class with context and command-level options."""
    extra_kwargs = extra_kwargs or {}
    if image_version is not None:
        if releaser_class is CitadelReleaser:
            if release_image is False:
                raise click.UsageError("--image-version cannot be used with --no-release-image")
        elif release_image is not True:
            raise click.UsageError("--image-version requires --release-image")

    if releaser_class is ProjectIntegrationsReleaser:
        eff_probe = (
            extra_kwargs.get("release_probe_image")
            if extra_kwargs.get("release_probe_image") is not None
            else release_image
        )
        eff_wg = (
            extra_kwargs.get("release_wireguard_image")
            if extra_kwargs.get("release_wireguard_image") is not None
            else release_image
        )
        if extra_kwargs.get("probe_image_version") is not None and eff_probe is not True:
            raise click.UsageError(
                "--probe-image-version requires --release-probe-image or --release-image"
            )
        if extra_kwargs.get("wireguard_image_version") is not None and eff_wg is not True:
            raise click.UsageError(
                "--wireguard-image-version requires --release-wireguard-image or --release-image"
            )

    return releaser_class(
        dry_run=ctx.obj["dry_run"],
        registry=ctx.obj["registry"],
        chart_registry=ctx.obj["chart_registry"],
        yes=ctx.obj.get("yes", False),
        auto_tag_and_push=ctx.obj.get("auto_tag_and_push", False),
        force=ctx.obj.get("force", False),
        image_version=image_version,
        chart_version=chart_version,
        next_image_version=next_image_version,
        next_chart_version=next_chart_version,
        release_image=release_image,
        skip_next_dev=skip_next_dev,
        **extra_kwargs,
    )


def create_command(group, releaser_class, extra_options_decorator=None):
    """Register prep, push, post, and full subcommands on a CLI group."""
    extra_dec = extra_options_decorator or (lambda f: f)

    @group.command()
    @extra_dec
    @_common_release_options
    @click.pass_context
    def prep(ctx, version, image_version, chart_version, next_image_version, next_chart_version, release_image, skip_next_dev, **extra_kwargs):
        """Prepare release (update versions, build, package)"""
        releaser = _build_releaser(
            ctx,
            releaser_class,
            image_version=image_version,
            chart_version=chart_version,
            next_image_version=next_image_version,
            next_chart_version=next_chart_version,
            release_image=release_image,
            skip_next_dev=skip_next_dev,
            extra_kwargs=extra_kwargs,
        )
        releaser.prep(version)

    @group.command()
    @extra_dec
    @_common_release_options
    @click.pass_context
    def push(ctx, version, image_version, chart_version, next_image_version, next_chart_version, release_image, skip_next_dev, **extra_kwargs):
        """Push release (docker images, helm package)"""
        releaser = _build_releaser(
            ctx,
            releaser_class,
            image_version=image_version,
            chart_version=chart_version,
            next_image_version=next_image_version,
            next_chart_version=next_chart_version,
            release_image=release_image,
            skip_next_dev=skip_next_dev,
            extra_kwargs=extra_kwargs,
        )
        releaser.push(version)

    @group.command()
    @extra_dec
    @_common_release_options
    @click.pass_context
    def post(ctx, version, image_version, chart_version, next_image_version, next_chart_version, release_image, skip_next_dev, **extra_kwargs):
        """Post-release actions (version bump, git ops)"""
        releaser = _build_releaser(
            ctx,
            releaser_class,
            image_version=image_version,
            chart_version=chart_version,
            next_image_version=next_image_version,
            next_chart_version=next_chart_version,
            release_image=release_image,
            skip_next_dev=skip_next_dev,
            extra_kwargs=extra_kwargs,
        )
        releaser.post(version)

    @group.command()
    @extra_dec
    @_common_release_options
    @click.pass_context
    def full(ctx, version, image_version, chart_version, next_image_version, next_chart_version, release_image, skip_next_dev, **extra_kwargs):
        """Full release cycle (prep -> push -> post)"""
        releaser = _build_releaser(
            ctx,
            releaser_class,
            image_version=image_version,
            chart_version=chart_version,
            next_image_version=next_image_version,
            next_chart_version=next_chart_version,
            release_image=release_image,
            skip_next_dev=skip_next_dev,
            extra_kwargs=extra_kwargs,
        )
        releaser.full(version)


create_command(citadel, CitadelReleaser)
create_command(hms, HMSReleaser)
create_command(superset, SupersetReleaser)
create_command(trino, TrinoReleaser)
create_command(airflow, AirflowReleaser)
create_command(kafka, KafkaReleaser)
create_command(pgsql, PgSqlReleaser)
create_command(custom_app, CustomAppReleaser)
create_command(
    project_integrations,
    ProjectIntegrationsReleaser,
    extra_options_decorator=_project_integrations_extra_options,
)
create_command(fdb_operator, FdbOperatorReleaser)
create_command(foundationdb, FoundationDBReleaser)
create_command(doris, DorisReleaser)
create_command(doris_disaggregated, DorisDisaggregatedReleaser)


def main():
    cli(obj={})


if __name__ == "__main__":
    main()
