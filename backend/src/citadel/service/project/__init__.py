# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .service import ProjectService
from .model import Project
from .vpn_model import ProjectVpnConfig, ProjectVpnPeer
import citadel.service.project.state
import citadel.service.project.actions
from . import views
from . import vpn_views


router = ProjectService.router()

__all__ = [
    "ProjectService",
    "Project",
    "ProjectVpnConfig",
    "ProjectVpnPeer",
    "router",
]
