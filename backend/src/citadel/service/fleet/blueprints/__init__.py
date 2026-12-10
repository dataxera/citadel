# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .analytical_warehouse import ANALYTICAL_WAREHOUSE
from .analytical_warehouse_decoupled import ANALYTICAL_WAREHOUSE_DECOUPLED
from .batch_orchestration import BATCH_ORCHESTRATION
from .data_engineering import DATA_ENGINEERING
from .managed_postgresql import MANAGED_POSTGRESQL
from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep
from .realtime_streaming import REALTIME_STREAMING
from .sql_lakehouse import SQL_LAKEHOUSE

BLUEPRINT_CATALOG: dict[str, BlueprintDefinition] = {
    bp.id: bp
    for bp in (
        DATA_ENGINEERING,
        MANAGED_POSTGRESQL,
        SQL_LAKEHOUSE,
        ANALYTICAL_WAREHOUSE,
        ANALYTICAL_WAREHOUSE_DECOUPLED,
        REALTIME_STREAMING,
        BATCH_ORCHESTRATION,
    )
}

__all__ = [
    "BLUEPRINT_CATALOG",
    "BlueprintDefinition",
    "BlueprintResourceEstimate",
    "BlueprintStep",
]
