# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
from typing import Optional
from pydantic import BaseModel, field_validator
from sqlmodel import Field
from citadel.fw.model import NamedBase

ALLOWED_ENCRYPTION_MODES = ("none", "starttls", "tls")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SmtpConfigSchema(BaseModel):
    """Configuration schema for SMTP mail server settings."""

    host: str
    port: int = 587
    username: Optional[str] = None
    password: Optional[str] = None
    from_email: str
    from_name: Optional[str] = None
    encryption: str = "starttls"
    verify_ssl: bool = True

    @field_validator("host")
    @classmethod
    def validate_host(cls, v: str) -> str:
        """Validate that SMTP host is non-empty and does not include a URL scheme."""
        if not v or not v.strip():
            raise ValueError("SMTP host cannot be empty")
        v = v.strip()
        if "://" in v or any(ch.isspace() for ch in v):
            raise ValueError("SMTP host must be a valid hostname without scheme or spaces")
        return v

    @field_validator("port")
    @classmethod
    def validate_port(cls, v: int) -> int:
        """Validate that SMTP port is within valid TCP port range (1-65535)."""
        if v < 1 or v > 65535:
            raise ValueError("SMTP port must be between 1 and 65535")
        return v

    @field_validator("from_email")
    @classmethod
    def validate_from_email(cls, v: str) -> str:
        """Validate that sender email address is non-empty and well-formed."""
        if not v or not v.strip():
            raise ValueError("From email cannot be empty")
        v = v.strip()
        if not EMAIL_REGEX.match(v):
            raise ValueError("From email must be a valid email address")
        return v

    @field_validator("encryption")
    @classmethod
    def validate_encryption(cls, v: str) -> str:
        """Validate that encryption mode is one of none, starttls, or tls."""
        if not v or v.strip().lower() not in ALLOWED_ENCRYPTION_MODES:
            raise ValueError("Encryption must be one of: none, starttls, tls")
        return v.strip().lower()


class SmtpConfig(NamedBase, table=True):
    """Database model representing an SMTP server configuration."""

    __tablename__ = "dxc_smtp_config"

    host: str
    port: int = Field(default=587)
    username: Optional[str] = Field(default=None)
    password: Optional[str] = Field(default=None)
    from_email: str
    from_name: Optional[str] = Field(default=None)
    encryption: str = Field(default="starttls")
    verify_ssl: bool = Field(default=True)
