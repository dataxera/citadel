{{/*
Expand the name of the chart.
*/}}
{{- define "citadel-project-integrations.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "citadel-project-integrations.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "citadel-project-integrations.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "citadel-project-integrations.labels" -}}
helm.sh/chart: {{ include "citadel-project-integrations.chart" . }}
{{ include "citadel-project-integrations.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- if .Values.global.projectName }}
citadel.dataxera.io/project: {{ .Values.global.projectName | quote }}
{{- end }}
{{- end }}

{{/*
Selector labels for the probe agent
*/}}
{{- define "citadel-project-integrations.selectorLabels" -}}
app.kubernetes.io/name: {{ include "citadel-project-integrations.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: probe-agent
{{- end }}

{{/*
Common labels for WireGuard VPN resources
*/}}
{{- define "citadel-project-integrations.wireguardLabels" -}}
helm.sh/chart: {{ include "citadel-project-integrations.chart" . }}
{{ include "citadel-project-integrations.wireguardSelectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- if .Values.global.projectName }}
citadel.dataxera.io/project: {{ .Values.global.projectName | quote }}
{{- end }}
{{- end }}

{{/*
Selector labels for the WireGuard VPN pod
*/}}
{{- define "citadel-project-integrations.wireguardSelectorLabels" -}}
app.kubernetes.io/name: {{ include "citadel-project-integrations.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: citadel-wireguard
{{- end }}

{{/*
Secret name for probe agent bearer token
*/}}
{{- define "citadel-project-integrations.probeSecretName" -}}
{{- if .Values.probeAgent.auth.existingSecret }}
{{- .Values.probeAgent.auth.existingSecret }}
{{- else }}
{{- printf "%s-token" .Values.probeAgent.service.name }}
{{- end }}
{{- end }}
