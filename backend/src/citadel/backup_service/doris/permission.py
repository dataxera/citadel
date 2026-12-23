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
    """Base permission for all operations on Doris backup repositories."""

    name: str = "doris_backup:manage"


class Read(Manage, FwRead):
    """Permission to perform read-only operations on Doris backup repositories."""

    name: str = "doris_backup:read"


class List(Read, FwList):
    """Permission to list Doris backup repositories."""

    name: str = "doris_backup:list"


class View(Read, FwView):
    """Permission to view a Doris backup repository and its records."""

    name: str = "doris_backup:view"


class Write(Manage, FwWrite):
    """Permission to perform mutating operations on Doris backup repositories."""

    name: str = "doris_backup:write"


class Create(Write, FwCreate):
    """Permission to create Doris backup repositories."""

    name: str = "doris_backup:create"


class Update(Write, FwUpdate):
    """Permission to update Doris backup repositories."""

    name: str = "doris_backup:update"


class Delete(Write, FwDelete):
    """Permission to delete Doris backup repositories."""

    name: str = "doris_backup:delete"


class Execute(Manage, FwExecute):
    """Permission to trigger backups, syncs, schedules, and restores."""

    name: str = "doris_backup:execute"
