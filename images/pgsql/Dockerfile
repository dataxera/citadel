# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

FROM ghcr.io/konnektr-io/age-pgvector-postgis-timescale:18-1.8.0

USER root

RUN apt-get update && \
    apt-get install -y --no-install-recommends barman-cli-cloud && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

USER 26
