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
    """Base permission for all operations on DataPlatform resources."""

    name: str = "data_platform:manage"


class Read(Manage, FwRead):
    """Permission to perform read-only operations on data platforms."""

    name: str = "data_platform:read"


class List(Read, FwList):
    """Permission to list data platforms."""

    name: str = "data_platform:list"


class View(Read, FwView):
    """Permission to view a specific data platform."""

    name: str = "data_platform:view"


class Write(Manage, FwWrite):
    """Permission to perform mutating operations on data platforms."""

    name: str = "data_platform:write"


class Create(Write, FwCreate):
    """Permission to create a new data platform."""

    name: str = "data_platform:create"


class Update(Write, FwUpdate):
    """Permission to update an existing data platform."""

    name: str = "data_platform:update"


class Delete(Write, FwDelete):
    """Permission to delete an existing data platform."""

    name: str = "data_platform:delete"


class Execute(Manage, FwExecute):
    """Permission to deploy or decommission a data platform."""

    name: str = "data_platform:execute"
