# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .service import SmtpConfigService
from .model import SmtpConfig, SmtpConfigSchema
import citadel.service.smtp_config.views  # noqa: F401

router = SmtpConfigService.router()

__all__ = ["SmtpConfigService", "SmtpConfig", "SmtpConfigSchema", "router"]
