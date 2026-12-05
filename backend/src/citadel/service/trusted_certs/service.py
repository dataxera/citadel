# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.service import Service, after_update, after_delete
from citadel.fw.exc import FieldValidationError
from citadel.service.project.model import Project
from pydantic import ValidationError
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select
from typing import Any

from .model import TrustedCert, TrustedCertConfig
from . import permission


class TrustedCertService(Service[TrustedCert]):
    """Service for managing trusted certificates."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[TrustedCert]:
        """Return the SQLModel class managed by this service."""
        return TrustedCert

    async def create(self, data: TrustedCert) -> TrustedCert:
        """Create a new trusted certificate after validation."""
        try:
            TrustedCertConfig(**data.model_dump())
        except ValidationError as e:
            error = e.errors()[0]
            field = error["loc"][0] if error["loc"] else "unknown"
            message = error["msg"]
            raise FieldValidationError(
                field_location=[field],
                message=message,
            )
        return await super().create(data)

    async def update(self, model_id: int, data: TrustedCert) -> TrustedCert:
        """Update an existing trusted certificate after validation."""
        try:
            # We only validate incoming changes if the field is present/set
            data_dict = (
                data.model_dump(exclude_unset=True)
                if hasattr(data, "model_dump")
                else dict(data)
            )
            if "certificate" in data_dict:
                TrustedCertConfig(certificate=data_dict["certificate"])
        except ValidationError as e:
            error = e.errors()[0]
            field = error["loc"][0] if error["loc"] else "unknown"
            message = error["msg"]
            raise FieldValidationError(
                field_location=[field],
                message=message,
            )
        return await super().update(model_id, data)

    async def _sync_affected_projects(self, cert_id: int, *, remove_from_projects: bool = False) -> None:
        """Trigger trusted-certs secret sync for all projects referencing this certificate."""
        from citadel.tasks.project_tasks import sync_trusted_certs_secret_task

        res = await self.session.exec(select(Project))
        for project in res.all():
            cert_ids = list(project.trusted_cert_ids or [])
            if cert_id in cert_ids:
                if remove_from_projects:
                    project.trusted_cert_ids = [cid for cid in cert_ids if cid != cert_id]
                    flag_modified(project, "trusted_cert_ids")
                sync_trusted_certs_secret_task.delay(project.id)
        if remove_from_projects:
            await self.session.flush()

    @after_update()
    async def sync_certs_on_update(self, model: TrustedCert):
        """Sync trusted-certs secret for projects trusting this certificate upon update."""
        await self._sync_affected_projects(model.id)

    @after_delete()
    async def sync_certs_on_delete(self, model: TrustedCert):
        """Remove deleted certificate from projects and sync their trusted-certs secret."""
        await self._sync_affected_projects(model.id, remove_from_projects=True)

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return UI widgets for form fields."""
        return {
            "certificate": {
                "order": 3,
                "type": "textarea",
                "label": "Certificate (PEM)",
                "placeholder": "-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----",
            }
        }
