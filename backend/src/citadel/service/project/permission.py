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
    """Base permission for all operations on Project resources."""
    name: str = "project:manage"


class Read(Manage, FwRead):
    """Permission to perform read-only operations on projects."""
    name: str = "project:read"


class List(Read, FwList):
    """Permission to list projects."""
    name: str = "project:list"


class View(Read, FwView):
    """Permission to view a specific project and its properties."""
    name: str = "project:view"


class Write(Manage, FwWrite):
    """Permission to perform mutating operations on projects."""
    name: str = "project:write"


class Create(Write, FwCreate):
    """Permission to create a new project."""
    name: str = "project:create"


class Update(Write, FwUpdate):
    """Permission to update an existing project."""
    name: str = "project:update"


class Delete(Write, FwDelete):
    """Permission to delete an existing project."""
    name: str = "project:delete"


class Execute(Manage, FwExecute):
    """Permission to execute project-level actions and tasks."""
    name: str = "project:execute"


class Refresh(View):
    """Permission to refresh project status and poll clusters."""
    name: str = "project:refresh"


class DownloadCert(View):
    """Permission to download HAProxy certificates."""
    name: str = "project:download_cert"


class CertManager(View):
    """Permission to inspect project Cert Manager status."""
    name: str = "project:cert_manager"


class IssuerCert(View):
    """Permission to inspect and download project Issuer CA certificate."""
    name: str = "project:issuer_cert"


class CertificateDetails(View):
    """Permission to inspect project certificate details."""
    name: str = "project:certificate_details"


class RenewCertificate(Execute):
    """Permission to renew project certificates."""
    name: str = "project:renew_certificate"


class VpnManage(Execute):
    """Permission to configure project VPN and manage all peers."""
    name: str = "project:vpn_manage"


class NetworkManage(Execute):
    """Permission to manage project network isolation and whitelist rules."""
    name: str = "project:network_manage"


# Canonical Aliases
ManageProject = Manage
ManageProjectPermission = Manage
Project = Manage
ProjectPermission = Manage
ProjectRead = Read
ProjectList = List
ProjectView = View
ProjectWrite = Write
ProjectCreate = Create
ProjectUpdate = Update
ProjectDelete = Delete
ProjectExecute = Execute
ProjectRefresh = Refresh
ProjectDownloadCert = DownloadCert
ProjectCertManager = CertManager
ProjectIssuerCert = IssuerCert
ProjectCertificateDetails = CertificateDetails
ProjectRenewCertificate = RenewCertificate
ProjectVpnManage = VpnManage
ProjectNetworkManage = NetworkManage
