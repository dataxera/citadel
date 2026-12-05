# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .model import DataPlatform
from .service import DataPlatformService
from . import views  # noqa: F401

router = DataPlatformService.router()

__all__ = ["DataPlatform", "DataPlatformService", "router"]
