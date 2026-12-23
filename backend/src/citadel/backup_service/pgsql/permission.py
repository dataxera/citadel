# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.permission import (
    Create as FwCreate,
    Delete as FwDelete,
    Execute as FwExecute,
    List as FwList,
    Permission,
    Read as FwRead,
    Update as FwUpdate,
    View as FwView,
    Write as FwWrite,
)


class Manage(Permission):
    """Base permission for all operations on PostgreSQL backup repositories."""

    name: str = "pgsql_backup:manage"


class Read(Manage, FwRead):
    """Permission to perform read-only operations on PostgreSQL backup repositories."""

    name: str = "pgsql_backup:read"


class List(Read, FwList):
    """Permission to list PostgreSQL backup repositories."""

    name: str = "pgsql_backup:list"


class View(Read, FwView):
    """Permission to view a PostgreSQL backup repository and its records."""

    name: str = "pgsql_backup:view"


class Write(Manage, FwWrite):
    """Permission to perform mutating operations on PostgreSQL backup repositories."""

    name: str = "pgsql_backup:write"


class Create(Write, FwCreate):
    """Permission to create PostgreSQL backup repositories."""

    name: str = "pgsql_backup:create"


class Update(Write, FwUpdate):
    """Permission to update PostgreSQL backup repositories."""

    name: str = "pgsql_backup:update"


class Delete(Write, FwDelete):
    """Permission to delete PostgreSQL backup repositories."""

    name: str = "pgsql_backup:delete"


class Execute(Manage, FwExecute):
    """Permission to trigger backups, syncs, schedules, and restores."""

    name: str = "pgsql_backup:execute"
