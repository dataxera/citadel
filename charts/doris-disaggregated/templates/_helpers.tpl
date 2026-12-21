{{/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/}}

{{- define "doris-disaggregated.name" -}}
{{- default .Chart.Name .Values.clusterName | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "ms.fdb.namespace" -}}
{{- default .Release.Namespace .Values.msSpec.fdb.namespace -}}
{{- end }}

{{- define "ms.fdb.configmap.name" -}}
{{ .Values.msSpec.fdb.fdbClusterName }}-config
{{- end }}

{{- define "ms.configmap.name" -}}
{{ include "doris-disaggregated.name" . }}-ms-config
{{- end }}

{{- define "ms.configmap.mountpath" -}}
{{- print "/etc/doris" -}}
{{- end }}

{{- define "fe.electionnumber" -}}
{{- default 3 .Values.feSpec.electionNumber -}}
{{- end }}

{{- define "fe.configmap.name" -}}
{{ include "doris-disaggregated.name" . }}-fe-config
{{- end }}

{{- define "fe.configmap.mountpath" -}}
{{- print "/etc/doris" -}}
{{- end }}

{{- define "be.configmap.name" -}}
{{ include "doris-disaggregated.name" . }}-be-config
{{- end }}

{{- define "be.configmap.mountpath" -}}
{{- print "/etc/doris" -}}
{{- end }}
