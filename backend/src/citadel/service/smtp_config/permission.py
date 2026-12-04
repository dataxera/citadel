# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.permission import (
    Permission,
    Read as FwRead,
    Write as FwWrite,
    List as FwList,
    View as FwView,
    Create as FwCreate,
    Update as FwUpdate,
    Delete as FwDelete,
    Execute as FwExecute,
)


class Manage(Permission):
    """Base permission for all operations on SMTP Config resources."""

    name: str = "smtp_config:manage"


class Read(Manage, FwRead):
    """Permission to perform read-only operations on SMTP configs."""

    name: str = "smtp_config:read"


class List(Read, FwList):
    """Permission to list SMTP configs."""

    name: str = "smtp_config:list"


class View(Read, FwView):
    """Permission to view a specific SMTP config and its properties."""

    name: str = "smtp_config:view"


class Write(Manage, FwWrite):
    """Permission to perform mutating operations on SMTP configs."""

    name: str = "smtp_config:write"


class Create(Write, FwCreate):
    """Permission to create a new SMTP config."""

    name: str = "smtp_config:create"


class Update(Write, FwUpdate):
    """Permission to update an existing SMTP config."""

    name: str = "smtp_config:update"


class Delete(Write, FwDelete):
    """Permission to delete an existing SMTP config."""

    name: str = "smtp_config:delete"


class Execute(Manage, FwExecute):
    """Permission to execute SMTP config actions and tasks."""

    name: str = "smtp_config:execute"


class TestConnection(Execute):
    """Permission to test connection to an SMTP server."""

    name: str = "smtp_config:test_connection"


# Canonical Aliases
ManageSmtpConfig = Manage
ManageSmtpConfigPermission = Manage
SmtpConfig = Manage
SmtpConfigPermission = Manage
SmtpConfigRead = Read
SmtpConfigList = List
SmtpConfigView = View
SmtpConfigWrite = Write
SmtpConfigCreate = Create
SmtpConfigUpdate = Update
SmtpConfigDelete = Delete
SmtpConfigExecute = Execute
SmtpConfigTestConnection = TestConnection
