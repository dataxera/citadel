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
    """Base permission for all operations on NiFi backup repositories."""

    name: str = "nifi_backup:manage"


class Read(Manage, FwRead):
    """Permission to perform read-only operations on NiFi backup repositories."""

    name: str = "nifi_backup:read"


class List(Read, FwList):
    """Permission to list NiFi backup repositories."""

    name: str = "nifi_backup:list"


class View(Read, FwView):
    """Permission to view a NiFi backup repository and its records."""

    name: str = "nifi_backup:view"


class Write(Manage, FwWrite):
    """Permission to perform mutating operations on NiFi backup repositories."""

    name: str = "nifi_backup:write"


class Create(Write, FwCreate):
    """Permission to create NiFi backup repositories."""

    name: str = "nifi_backup:create"


class Update(Write, FwUpdate):
    """Permission to update NiFi backup repositories."""

    name: str = "nifi_backup:update"


class Delete(Write, FwDelete):
    """Permission to delete NiFi backup repositories."""

    name: str = "nifi_backup:delete"


class Execute(Manage, FwExecute):
    """Permission to trigger NiFi backups, syncs, schedules, and restores."""

    name: str = "nifi_backup:execute"
