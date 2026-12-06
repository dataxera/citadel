# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from .batch_workflow_starter import BATCH_WORKFLOW_STARTER
from .data_engineering_starter import DATA_ENGINEERING_STARTER
from .doris_warehouse import DORIS_WAREHOUSE
from .lakehouse_starter import LAKEHOUSE_STARTER
from .models import BlueprintDefinition, BlueprintResourceEstimate, BlueprintStep
from .pgsql_starter import PGSQL_STARTER
from .streaming_starter import STREAMING_STARTER

BLUEPRINT_CATALOG: dict[str, BlueprintDefinition] = {
    bp.id: bp
    for bp in (
        DATA_ENGINEERING_STARTER,
        PGSQL_STARTER,
        LAKEHOUSE_STARTER,
        DORIS_WAREHOUSE,
        STREAMING_STARTER,
        BATCH_WORKFLOW_STARTER,
    )
}

__all__ = [
    "BLUEPRINT_CATALOG",
    "BlueprintDefinition",
    "BlueprintResourceEstimate",
    "BlueprintStep",
]
