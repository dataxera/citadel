# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

FROM golang:1.24-alpine AS builder
WORKDIR /src
COPY tools/citadel-vpn/go.mod tools/citadel-vpn/go.sum ./
RUN go mod download
COPY tools/citadel-vpn/ ./
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/citadel-vpn ./cmd/citadel-vpn

FROM alpine:3.21
RUN apk add --no-cache ca-certificates
COPY --from=builder /out/citadel-vpn /usr/local/bin/citadel-vpn
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/citadel-vpn"]
CMD ["server"]
