# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any
from fastapi import HTTPException
from pydantic import ValidationError

from citadel.crypto import decrypt_password, EncryptionError
from citadel.fw.exc import FieldValidationError
from citadel.fw.service import Service

from .model import SmtpConfig, SmtpConfigSchema
from . import permission


class SmtpConfigService(Service[SmtpConfig]):
    """Service for managing SMTP server configurations."""

    permissions = permission

    @classmethod
    def model_class(cls) -> type[SmtpConfig]:
        """Return the SQLModel class managed by this service."""
        return SmtpConfig

    @classmethod
    def redacted_fields(cls) -> list[str]:
        """Return field names that must be encrypted at rest and redacted in responses."""
        return ["password"]

    @staticmethod
    def _validate_schema(payload: dict[str, Any]) -> None:
        """Validate payload against SmtpConfigSchema and raise FieldValidationError on failure."""
        try:
            SmtpConfigSchema(**payload)
        except ValidationError as e:
            error = e.errors()[0]
            field = str(error["loc"][0]) if error["loc"] else "unknown"
            raise FieldValidationError(
                field_location=[field],
                message=error["msg"],
            )

    async def create(self, data: SmtpConfig) -> SmtpConfig:
        """Create a new SMTP configuration after validating fields."""
        self._validate_schema(data.model_dump())
        return await super().create(data)

    async def update(self, model_id: int, data: SmtpConfig) -> SmtpConfig:
        """Update an existing SMTP configuration after validating merged fields."""
        existing = await self.get(model_id)
        if not existing:
            raise HTTPException(status_code=404, detail="SMTP config not found")

        data_dict = (
            data.model_dump(exclude_unset=True)
            if hasattr(data, "model_dump")
            else dict(data)
        )

        merged_data = existing.model_dump()
        merged_data.update(data_dict)

        secret_is_encrypted = True
        password = data_dict.get("password")
        if password:
            if password == "__CLEAR__":
                merged_data["password"] = ""
            elif password == "__REDACTED__":
                merged_data["password"] = existing.password
            else:
                merged_data["password"] = password
                secret_is_encrypted = False

        v_data = merged_data.copy()
        if secret_is_encrypted and v_data.get("password"):
            v_data["password"] = "dummy"

        self._validate_schema(v_data)
        return await super().update(model_id, data)

    def verify_password(self, model: SmtpConfig, password: str) -> bool:
        """Verify if the provided plaintext password matches the encrypted password in the model."""
        if not model.password:
            return False
        try:
            return decrypt_password(model.password) == password
        except EncryptionError:
            return False

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        """Return UI widget metadata for rendering SMTP configuration forms."""
        return {
            "host": {"order": 3, "label": "SMTP Host", "placeholder": "smtp.example.com"},
            "port": {"order": 4, "type": "integer", "label": "SMTP Port", "placeholder": "587"},
            "encryption": {
                "order": 5,
                "type": "select",
                "label": "Encryption",
                "options": [
                    {"label": "None", "value": "none"},
                    {"label": "STARTTLS", "value": "starttls"},
                    {"label": "SSL/TLS", "value": "tls"},
                ],
            },
            "verify_ssl": {"order": 6, "type": "boolean", "label": "Verify SSL/TLS Certificate"},
            "username": {"order": 7, "label": "Username", "placeholder": "mailer@example.com"},
            "password": {"order": 8, "type": "password", "label": "Password"},
            "from_email": {"order": 9, "label": "From Email", "placeholder": "noreply@example.com"},
            "from_name": {"order": 10, "label": "From Name", "placeholder": "Citadel"},
        }
