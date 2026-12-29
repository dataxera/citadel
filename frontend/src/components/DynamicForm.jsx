import React, { useState, useEffect, useCallback, useMemo } from 'react';
import apiClient from '../services/api';
import { cn } from '../utils/cn';
import { Save, X, RefreshCcw, AlertCircle } from 'lucide-react';
import KeyValueWidget from './form_widgets/KeyValueWidget';
import SecretKeyValueWidget from './form_widgets/SecretKeyValueWidget';
import PortMappingsWidget from './form_widgets/PortMappingsWidget';
import AuthRoleMappingWidget from './form_widgets/AuthRoleMappingWidget';
import RelationshipWidget from './form_widgets/RelationshipWidget';
import SelectWidget from './form_widgets/SelectWidget';
import RangeWidget from './form_widgets/RangeWidget';
import BooleanWidget from './form_widgets/BooleanWidget';
import PasswordWidget from './form_widgets/PasswordWidget';
import TextAreaWidget from './form_widgets/TextAreaWidget';
import InputWidget from './form_widgets/InputWidget';
import S3PathWidget from './form_widgets/S3PathWidget';
import S3LocationWidget from './form_widgets/S3LocationWidget';
import DbObjectSelectionWidget from './form_widgets/DbObjectSelectionWidget';
import DataPlatformServicesWidget from './form_widgets/DataPlatformServicesWidget';



const DEFAULT_WIDGET = {};

const DynamicForm = ({
    entityPath,
    mode = 'create',
    initialData = {},
    onSuccess,
    onCancel,
    darkMode,
    renderExtraActions,
    fieldsetLayout = 'tabs',
    formView = null,
    submitPath = null,
    submitLabel = null,
    transformPayload = null,
}) => {
    // Note: initialData is used as the basis for initial state, but shouldn't trigger
    // a re-fetch of the schema itself. The schema is determined by entityPath and mode.
    const [schema, setSchema] = useState(null);
    const [formData, setFormData] = useState(initialData);
    const [fieldErrors, setFieldErrors] = useState({});
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState(null);
    const [relationshipOptions, setRelationshipOptions] = useState({});
    const [selectEndpointOptions, setSelectEndpointOptions] = useState({});
    const [activeFieldset, setActiveFieldset] = useState(null);
    const [clusterStackVersion, setClusterStackVersion] = useState(null);
    const inputBg = darkMode ? "bg-slate-950 border-slate-800 text-slate-200" : "bg-slate-100 border-slate-200 text-slate-900";
    const disabledBg = darkMode ? "bg-slate-900 border-slate-800 text-slate-500" : "bg-slate-200 border-slate-300 text-slate-400";

    useEffect(() => {
        const fetchSchema = async () => {
            try {
                const viewName = formView || (mode === 'create' ? '_create-form' : '_edit-form');
                const response = await apiClient.get(`${entityPath}/${viewName}`);
                const data = response.data.data;
                setSchema(data);

                // Merge initial data with defaults from schema if needed
                let initialFormValues = { ...initialData };
                if (mode === 'create') {
                    const defaults = {};
                    const properties = data.jsonschema.properties || {};
                    Object.entries(properties).forEach(([key, prop]) => {
                        // Check for jsonschema default
                        if (prop.default !== undefined) {
                            defaults[key] = prop.default;
                        }
                        // Check for widget metadata default
                        const widget = data.widgets?.[key];
                        if (widget?.default_value !== undefined) {
                            defaults[key] = widget.default_value;
                        }
                        // Default name proposal for platform services at UI level
                        if (key === 'name' && entityPath && entityPath.includes('/platform/') && !initialData.name) {
                            const rawService = entityPath.split('/').pop().toLowerCase().replace(/[^a-z0-9-]/g, '');
                            const prefix = widget?.name_prefix || rawService;
                            const timeHash = Math.floor(Date.now() / 1000).toString(36).slice(-4);
                            const randPart = Math.random().toString(36).slice(2, 6);
                            defaults[key] = `${prefix}-${timeHash}${randPart}`;
                        }
                    });

                    if (data.widgets) {
                        Object.entries(data.widgets).forEach(([key, widget]) => {
                            if (widget.type === 'json') {
                                if (defaults[key] !== undefined && defaults[key] !== null && typeof defaults[key] === 'object') {
                                    defaults[key] = JSON.stringify(defaults[key], null, 2);
                                }
                                if (initialFormValues[key] !== undefined && initialFormValues[key] !== null && typeof initialFormValues[key] === 'object') {
                                    initialFormValues[key] = JSON.stringify(initialFormValues[key], null, 2);
                                }
                            }
                        });
                    }

                    setFormData(prev => ({ ...defaults, ...initialFormValues, ...prev }));
                } else {
                    if (data.widgets) {
                        Object.entries(data.widgets).forEach(([key, widget]) => {
                            if (widget.type === 'json' && initialFormValues[key] !== undefined && initialFormValues[key] !== null) {
                                if (typeof initialFormValues[key] === 'object') {
                                    initialFormValues[key] = JSON.stringify(initialFormValues[key], null, 2);
                                }
                            }
                        });
                    }
                    setFormData(initialFormValues);
                }

                // Fetch relationship options
                if (data.widgets) {
                    const relOptions = {};
                    for (const [key, widget] of Object.entries(data.widgets)) {
                        if (widget.type === 'relationship' && widget.endpoint) {
                            try {
                                let url = widget.endpoint;
                                // Handle potential double prefixing
                                if (url.startsWith('/api/v1')) {
                                    url = url.substring(7);
                                }

                                console.log(`Fetching options for ${key} from ${url}`);
                                const relResponse = await apiClient.get(url);
                                console.log(`Response for ${key}:`, relResponse.data);

                                let items = [];
                                if (Array.isArray(relResponse.data)) {
                                    items = relResponse.data;
                                } else if (relResponse.data.data) {
                                    items = relResponse.data.data;
                                } else if (relResponse.data.records) {
                                    items = relResponse.data.records;
                                }

                                relOptions[key] = items;
                            } catch (err) {
                                console.error(`Failed to fetch options for ${key}:`, err);
                            }
                        }
                    }
                    setRelationshipOptions(relOptions);

                    // Fetch dynamic select options (type: 'select' with endpoint)
                    const selOptions = {};
                    for (const [key, widget] of Object.entries(data.widgets)) {
                        if (widget.type === 'select' && widget.endpoint) {
                            try {
                                let url = widget.endpoint;
                                if (url.startsWith('/api/v1')) {
                                    url = url.substring(7);
                                }
                                const selResponse = await apiClient.get(url);
                                let items = [];
                                if (Array.isArray(selResponse.data)) {
                                    items = selResponse.data;
                                } else if (selResponse.data?.data) {
                                    items = selResponse.data.data;
                                }
                                // Normalise to { label, value }
                                selOptions[key] = items.map(item =>
                                    typeof item === 'object' ? item : { label: item, value: item }
                                );
                            } catch (err) {
                                console.error(`Failed to fetch select options for ${key}:`, err);
                            }
                        }
                    }
                    setSelectEndpointOptions(selOptions);
                }

            } catch (err) {
                console.error('Failed to fetch schema:', err);
                setError('Failed to load form schema');
            } finally {
                setLoading(false);
            }
        };

        fetchSchema();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [entityPath, mode, formView]); // Removed initialData from dependencies to prevent infinite loop

    const handleSubmit = async (e) => {
        e.preventDefault();
        setSaving(true);
        setError(null);
        setFieldErrors({});

        // Clean up data before sending (e.g. converting string numbers back to numbers if needed)
        const cleanData = { ...formData };
        if (schema) {
            const getEffectiveType = (p) => {
                if (p.type) return p.type;
                if (p.anyOf) {
                    const types = p.anyOf.map(a => a.type).filter(t => t && t !== 'null');
                    if (types.length === 1) return types[0];
                }
                return null;
            };

            Object.entries(schema.jsonschema.properties || {}).forEach(([key, prop]) => {
                const effectiveType = getEffectiveType(prop);
                if (effectiveType === 'integer' && cleanData[key] !== undefined && cleanData[key] !== null) {
                    cleanData[key] = parseInt(cleanData[key], 10);
                }
                if (effectiveType === 'number' && cleanData[key] !== undefined && cleanData[key] !== null) {
                    cleanData[key] = parseFloat(cleanData[key]);
                }
            });

            if (schema.widgets) {
                let hasJsonErrors = false;
                const newFieldErrors = {};
                Object.entries(schema.widgets).forEach(([key, widget]) => {
                    if (widget.type === 'json' && cleanData[key] !== undefined && cleanData[key] !== null) {
                        const strVal = cleanData[key];
                        if (typeof strVal === 'string' && strVal.trim()) {
                            try {
                                cleanData[key] = JSON.parse(strVal);
                            } catch (e) {
                                newFieldErrors[key] = `Invalid JSON: ${e.message}`;
                                hasJsonErrors = true;
                            }
                        } else if (typeof strVal === 'string' && !strVal.trim()) {
                            cleanData[key] = null;
                        }
                    }
                });
                if (hasJsonErrors) {
                    setFieldErrors(newFieldErrors);
                    setSaving(false);
                    return;
                }
            }
        }

        try {
            const payload = transformPayload ? transformPayload(cleanData) : cleanData;
            const targetUrl = submitPath || (mode === 'create' ? entityPath : `${entityPath}/${initialData.id}`);
            const response = submitPath || mode === 'create'
                ? await apiClient.post(targetUrl, payload)
                : await apiClient.put(targetUrl, payload);

            if (onSuccess) await onSuccess(response.data);
        } catch (err) {
            console.error('Form submission failed:', err);
            const detail = err.response?.data?.detail;
            if (detail) {
                const errors = {};
                const formLevelMessages = [];
                const details = Array.isArray(detail) ? detail : [detail];
                const knownProps = schema?.jsonschema?.properties || {};

                details.forEach(item => {
                    if (typeof item === 'string') {
                        formLevelMessages.push(item);
                        return;
                    }
                    if (item?.loc && Array.isArray(item.loc)) {
                        let pathParts = item.loc;
                        // Skip request parts
                        if (['body', 'query', 'header'].includes(pathParts[0])) {
                            pathParts = pathParts.slice(1);
                        }
                        const fieldName = pathParts[pathParts.length - 1];
                        if (fieldName && fieldName !== '__root__' && Object.prototype.hasOwnProperty.call(knownProps, fieldName)) {
                            errors[fieldName] = item.msg;
                        } else if (item.msg) {
                            formLevelMessages.push(item.msg);
                        }
                    } else if (item?.msg) {
                        formLevelMessages.push(item.msg);
                    }
                });

                if (Object.keys(errors).length > 0) {
                    setFieldErrors(errors);
                    setError(
                        formLevelMessages.length > 0
                            ? formLevelMessages.join(' ')
                            : 'Please fix the errors below.'
                    );
                    if (groupedFieldsets.length > 0) {
                        const firstErrorFs = groupedFieldsets.find(fs =>
                            fs.properties.some(([fieldName]) => errors[fieldName])
                        );
                        if (firstErrorFs) {
                            setActiveFieldset(firstErrorFs.id);
                        }
                    }
                } else if (formLevelMessages.length > 0) {
                    setError(formLevelMessages.join(' '));
                } else {
                    setError(err.response?.data?.detail?.msg || err.message || 'Submission failed');
                }
            } else {
                setError(err.message || 'Submission failed');
            }
        } finally {
            setSaving(false);
        }
    };

    const handleChange = useCallback((name, value) => {
        setFieldErrors(prev => {
            const next = { ...prev };
            delete next[name];
            return next;
        });
        setFormData(prev => ({ ...prev, [name]: value }));
    }, []);

    // Collect fields consumed by composite widgets so they aren't rendered standalone
    const mergedFields = useMemo(() => {
        const set = new Set();
        if (schema?.widgets) {
            Object.values(schema.widgets).forEach(w => {
                if (Array.isArray(w?.merged_fields)) {
                    w.merged_fields.forEach(f => set.add(f));
                }
            });
        }
        return set;
    }, [schema]);

    // Filter out internal fields
    const properties = useMemo(() => {
        if (!schema) return [];
        const internalFields = schema.internal_fields || [];
        return Object.entries(schema.jsonschema.properties || {})
            .filter(([key]) => !internalFields.includes(key))
            .sort(([keyA], [keyB]) => {
                const orderA = schema.widgets?.[keyA]?.order ?? 999;
                const orderB = schema.widgets?.[keyB]?.order ?? 999;
                return orderA - orderB;
            });
    }, [schema]);

    useEffect(() => {
        const hasStackGate = Object.values(schema?.widgets || {}).some(
            w => Boolean(w?.min_stack_version || w?.max_stack_version)
        );
        if (!hasStackGate) return;
        const projects = relationshipOptions?.project_id || [];
        const selectedProj = projects.find(p => String(p.id) === String(formData?.project_id));
        const clusterId = selectedProj?.k8s_cluster_id;
        if (!clusterId) {
            setClusterStackVersion(null);
            return;
        }
        let cancelled = false;
        apiClient.get(`/k8s_clusters/${clusterId}/_state`)
            .then(res => {
                if (!cancelled) {
                    setClusterStackVersion(res.data?.stack_version || null);
                }
            })
            .catch(() => {
                if (!cancelled) setClusterStackVersion(null);
            });
        return () => {
            cancelled = true;
        };
    }, [schema, relationshipOptions, formData?.project_id]);

    const isFieldVisible = useCallback((name) => {
        const widget = schema?.widgets?.[name];
        const parseVer = (v) => String(v).replace(/^v/i, '').split('.').map(n => parseInt(n, 10) || 0);
        const compareVer = (a, b) => {
            const [aMaj, aMin, aPatch = 0] = parseVer(a);
            const [bMaj, bMin, bPatch = 0] = parseVer(b);
            if (aMaj !== bMaj) return aMaj - bMaj;
            if (aMin !== bMin) return aMin - bMin;
            return aPatch - bPatch;
        };
        if (clusterStackVersion) {
            if (widget?.min_stack_version && compareVer(clusterStackVersion, widget.min_stack_version) < 0) {
                return false;
            }
            if (widget?.max_stack_version != null && compareVer(clusterStackVersion, widget.max_stack_version) > 0) {
                return false;
            }
        }
        const rule = widget?.visible_when;
        if (!rule || !rule.field) return true;
        return formData[rule.field] === rule.equals;
    }, [schema, formData, clusterStackVersion]);

    // Group properties into fieldsets when schema.fieldsets is provided
    const groupedFieldsets = useMemo(() => {
        if (!schema?.fieldsets || schema.fieldsets.length === 0) {
            return [];
        }
        const sorted = [...schema.fieldsets].sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
        const buckets = sorted.map(fs => ({
            ...fs,
            properties: [],
        }));
        const byId = Object.fromEntries(buckets.map(b => [b.id, b]));
        const fallbackBucket = byId.general || buckets[0];

        properties.forEach(([name, prop]) => {
            let target = buckets.find(b => Array.isArray(b.fields) && b.fields.includes(name));
            if (!target) {
                const widgetFs = schema.widgets?.[name]?.fieldset;
                if (widgetFs && byId[widgetFs]) {
                    target = byId[widgetFs];
                }
            }
            (target || fallbackBucket).properties.push([name, prop]);
        });

        return buckets.filter(b =>
            b.properties.some(([name]) => !mergedFields.has(name) && isFieldVisible(name))
        );
    }, [schema, properties, mergedFields, isFieldVisible]);

    useEffect(() => {
        if (groupedFieldsets.length > 0) {
            setActiveFieldset(prev =>
                groupedFieldsets.some(fs => fs.id === prev) ? prev : groupedFieldsets[0].id
            );
        } else {
            setActiveFieldset(null);
        }
    }, [groupedFieldsets]);

    if (loading) {
        return (
            <div className="p-12 flex flex-col items-center justify-center space-y-4">
                <RefreshCcw className="animate-spin text-blue-500" size={32} />
                <p className="text-slate-500 text-base font-medium">Loading form configuration...</p>
            </div>
        );
    }

    if (!schema) return null;


    const renderField = (name, prop, widget) => {
        const hasError = !!fieldErrors[name];
        const label = widget.label || prop.title || name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, ' ');
        // If editing and field is immutable, disable it
        const isImmutable = mode === 'edit' && (schema.immutable_fields || []).includes(name);

        const getEffectiveType = (p) => {
            if (p.type) return p.type;
            if (p.anyOf) {
                const types = p.anyOf.map(a => a.type).filter(t => t && t !== 'null');
                if (types.length === 1) return types[0];
            }
            return null;
        };

        const effectiveType = getEffectiveType(prop);

        // -- Widget Type: Relationship --
        if (widget.type === 'relationship') {
            return (
                <RelationshipWidget
                    name={name}
                    label={label}
                    widget={widget}
                    value={formData[name]}
                    projectId={formData.project_id}
                    relationshipOptions={relationshipOptions}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                    hasError={hasError}
                    required={!!prop.required}
                />
            );
        }

        // -- Widget Type: Select (Enum or Explicit Options) --
        if (prop.enum || (widget.type === 'select' && (widget.options || widget.endpoint))) {
            return (
                <SelectWidget
                    name={name}
                    label={label}
                    prop={prop}
                    widget={widget}
                    value={formData[name]}
                    selectEndpointOptions={selectEndpointOptions}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                    hasError={hasError}
                    required={!!prop.required}
                />
            );
        }

        // -- Widget Type: Range --
        if (widget.type === 'range') {
            return (
                <RangeWidget
                    name={name}
                    widget={widget}
                    value={formData[name]}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                />
            );
        }

        // -- Widget Type: JSON (renders as a textarea, but handled specially) --
        if (widget.type === 'json') {
            return (
                <TextAreaWidget
                    name={name}
                    label={label}
                    widget={widget}
                    value={formData[name]}
                    onChange={handleChange}
                    isImmutable={isImmutable}
                    disabledBg={disabledBg}
                    inputBg={inputBg}
                    hasError={hasError}
                />
            );
        }

        // -- Widget Type: Key-Value --
        if (widget.type === 'key-value') {
            return (
                <KeyValueWidget
                    name={name}
                    value={formData[name]}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                />
            );
        }

        // -- Widget Type: Secret Key-Value --
        if (widget.type === 'secret-key-value') {
            return (
                <SecretKeyValueWidget
                    name={name}
                    value={formData[name]}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                />
            );
        }

        // -- Widget Type: Data Platform Services --
        if (widget.type === 'data-platform-services') {
            return (
                <DataPlatformServicesWidget
                    value={formData[name]}
                    darkMode={darkMode}
                />
            );
        }

        // -- Widget Type: Port Mappings --
        if (widget.type === 'port-mappings') {
            return (
                <PortMappingsWidget
                    name={name}
                    value={formData[name]}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                />
            );
        }

        // -- Widget Type: Auth-Role Mapping --
        if (widget.type === 'auth-role-mapping') {
            return (
                <AuthRoleMappingWidget
                    name={name}
                    value={formData[name]}
                    roles={widget.roles}
                    entityLabel={widget.entity_label}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                />
            );
        }

        // -- Widget Type: DB Object Selection (Composite: Cluster/Instance + DB/Schema/Table/Column/Partition) --
        if (widget.type === 'db-object-selection') {
            const sourceField = widget.source_field || 'platform_id';
            return (
                <DbObjectSelectionWidget
                    name={name}
                    sourceField={sourceField}
                    widget={widget}
                    value={formData[name]}
                    sourceId={formData[sourceField]}
                    sourceOptions={relationshipOptions[sourceField] || []}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                    isSourceImmutable={mode === 'edit' && (schema.immutable_fields || []).includes(sourceField)}
                    hasError={hasError}
                    sourceError={fieldErrors[sourceField]}
                    scopeError={fieldErrors[name]}
                    required={!!prop.required}
                />
            );
        }

        // -- Widget Type: S3-Location (Composite: S3 Storage + Bucket + Path) --
        if (widget.type === 's3-location') {
            const storageField = widget.storage_field || 's3_storage_id';
            return (
                <S3LocationWidget
                    name={name}
                    storageField={storageField}
                    widget={widget}
                    value={formData[name]}
                    storageId={formData[storageField]}
                    projectId={formData.project_id}
                    storageOptions={relationshipOptions[storageField] || []}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                    isStorageImmutable={mode === 'edit' && (schema.immutable_fields || []).includes(storageField)}
                    hasError={hasError}
                    storageError={fieldErrors[storageField]}
                    destinationError={fieldErrors[name]}
                    required={!!prop.required}
                />
            );
        }

        // -- Widget Type: S3-Path --
        if (widget.type === 's3-path') {
            return (
                <S3PathWidget
                    name={name}
                    label={label}
                    widget={widget}
                    value={formData[name]}
                    storageId={formData[widget.storage_field || 's3_storage_id']}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                    hasError={hasError}
                    required={!!prop.required}
                />
            );
        }

        // -- Widget Type: Boolean --
        if (effectiveType === 'boolean') {
            return (
                <BooleanWidget
                    name={name}
                    value={formData[name]}
                    onChange={handleChange}
                    darkMode={darkMode}
                    isImmutable={isImmutable}
                    hasError={hasError}
                    inputBg={inputBg}
                />
            );
        }

        // -- Widget Type: Password --
        if (widget.type === 'password' || prop.format === 'password') {
            return (
                <PasswordWidget
                    name={name}
                    label={label}
                    widget={widget}
                    value={formData[name]}
                    onChange={handleChange}
                    isImmutable={isImmutable}
                    disabledBg={disabledBg}
                    inputBg={inputBg}
                    hasError={hasError}
                />
            );
        }

        const isTextArea =
            name.includes('description') ||
            name.includes('config') ||
            name.includes('prompt') ||
            name.includes('sql') ||
            widget.type === 'textarea';

        if (isTextArea) {
            return (
                <TextAreaWidget
                    name={name}
                    label={label}
                    widget={widget}
                    value={formData[name]}
                    onChange={handleChange}
                    isImmutable={isImmutable}
                    disabledBg={disabledBg}
                    inputBg={inputBg}
                    hasError={hasError}
                />
            );
        }

        // -- Default Text/Number Input --
        return (
            <InputWidget
                name={name}
                label={label}
                widget={widget}
                value={formData[name]}
                onChange={handleChange}
                isImmutable={isImmutable}
                disabledBg={disabledBg}
                inputBg={inputBg}
                hasError={hasError}
                effectiveType={effectiveType}
            />
        );
    };

    const renderPropertyGrid = (propsList) => {
        const visibleProps = propsList.filter(([name]) => !mergedFields.has(name) && isFieldVisible(name));
        let colCursor = 0;
        return (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {visibleProps.map(([name, prop], idx) => {
                    const widget = schema.widgets?.[name] || DEFAULT_WIDGET;
                    const colSpan = widget.column_span ?? 2;
                    let isFullWidth = colSpan === 2;

                    // Prevent an awkward half-empty row when a colSpan=1 field precedes a full-width field or is last in row
                    if (!isFullWidth) {
                        const nextProp = visibleProps[idx + 1];
                        const nextColSpan = nextProp ? (schema.widgets?.[nextProp[0]]?.column_span ?? 2) : 2;
                        if (colCursor === 0 && nextColSpan === 2) {
                            isFullWidth = true;
                        }
                    }

                    colCursor = isFullWidth ? 0 : (colCursor + 1) % 2;

                    const label = widget.label || prop.title || name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, ' ');
                    const compositeErrorFields = [name, ...(Array.isArray(widget.merged_fields) ? widget.merged_fields : [])];
                    const compositeErrors = compositeErrorFields.map(f => fieldErrors[f]).filter(Boolean);
                    const hasError = compositeErrors.length > 0;

                    return (
                        <div key={name} className={cn(
                            "space-y-2",
                            isFullWidth ? "md:col-span-2" : "md:col-span-1"
                        )}>
                            <label className={cn(
                                "dxc-label block",
                                hasError ? "text-rose-500" : ""
                            )}>
                                {label} {prop.required ? '*' : ''}
                            </label>

                            {renderField(name, prop, widget)}

                            {compositeErrors.map((errMsg, errIdx) => (
                                <p key={errIdx} className="text-sm text-rose-500 px-1 font-medium">{errMsg}</p>
                            ))}
                            {prop.description && (
                                <p className="text-sm text-slate-600 dark:text-slate-400 px-1 italic">{prop.description}</p>
                            )}
                        </div>
                    );
                })}
            </div>
        );
    };

    const currentFieldsetId = activeFieldset || groupedFieldsets[0]?.id;

    return (
        <form onSubmit={handleSubmit} className="space-y-6">
            {error && (
                <div className="p-4 bg-rose-500/10 border border-rose-500/20 rounded-2xl flex items-center gap-3 text-rose-500 text-base">
                    <AlertCircle size={18} />
                    {error}
                </div>
            )}

            {groupedFieldsets.length === 0 ? (
                renderPropertyGrid(properties)
            ) : fieldsetLayout === 'sections' ? (
                <div className="dxc-form-sections space-y-6">
                    {groupedFieldsets.map(fs => (
                        <fieldset
                            key={fs.id}
                            className={cn(
                                "dxc-form-fieldset rounded-2xl border p-5 space-y-4",
                                darkMode ? "border-slate-800 bg-slate-950/30" : "border-slate-200 bg-slate-50/60"
                            )}
                        >
                            <legend className="px-2 text-sm font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                                {fs.label}
                            </legend>
                            {fs.description && (
                                <p className="text-sm text-slate-500 -mt-2">{fs.description}</p>
                            )}
                            {renderPropertyGrid(fs.properties)}
                        </fieldset>
                    ))}
                </div>
            ) : (
                <div className="dxc-form-tabs space-y-6">
                    <div
                        className={cn(
                            "dxc-form-tab-bar flex items-center gap-2 border-b overflow-x-auto",
                            darkMode ? "border-slate-800" : "border-slate-200"
                        )}
                        role="tablist"
                    >
                        {groupedFieldsets.map(fs => {
                            const isActive = currentFieldsetId === fs.id;
                            const fsErrorCount = fs.properties.filter(([fieldName]) => fieldErrors[fieldName]).length;
                            return (
                                <button
                                    key={fs.id}
                                    type="button"
                                    role="tab"
                                    aria-selected={isActive}
                                    onClick={() => setActiveFieldset(fs.id)}
                                    className={cn(
                                        "dxc-form-tab-btn min-h-[40px] px-3.5 py-2 text-sm font-semibold tracking-wide transition-all border-b-2 whitespace-nowrap flex items-center gap-2",
                                        isActive
                                            ? "border-blue-500 text-blue-500"
                                            : "border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-100"
                                    )}
                                >
                                    <span>{fs.label}</span>
                                    {fsErrorCount > 0 && (
                                        <span className="inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full text-xs font-bold bg-rose-500 text-white">
                                            {fsErrorCount}
                                        </span>
                                    )}
                                </button>
                            );
                        })}
                    </div>

                    {groupedFieldsets.map(fs => {
                        const isActive = currentFieldsetId === fs.id;
                        return (
                            <div
                                key={fs.id}
                                role="tabpanel"
                                className={isActive ? "dxc-form-tab-panel space-y-4" : "hidden"}
                            >
                                {fs.description && (
                                    <p className="text-sm text-slate-500">{fs.description}</p>
                                )}
                                {renderPropertyGrid(fs.properties)}
                            </div>
                        );
                    })}
                </div>
            )}

            <div className="pt-4 mt-5 border-t border-slate-200 dark:border-slate-800 space-y-3 pb-1 bg-transparent">
                <div className="flex items-center gap-4">
                    <button
                        type="submit"
                        disabled={saving}
                        className="dxc-btn-primary flex-1 px-4 py-2"
                    >
                        {saving ? <RefreshCcw size={16} className="animate-spin" /> : <Save size={16} />}
                        {saving ? 'Saving Changes...' : (submitLabel || (mode === 'create' ? 'Create Resource' : 'Save Changes'))}
                    </button>
                    {onCancel && (
                        <button
                            type="button"
                            onClick={onCancel}
                            className="dxc-btn-secondary px-4 py-2"
                        >
                            <X size={16} /> Cancel
                        </button>
                    )}
                </div>
                {renderExtraActions && (
                    <div className="dxc-form-extra-actions flex flex-wrap items-center justify-end gap-3">
                        {renderExtraActions(formData)}
                    </div>
                )}
            </div>
        </form >
    );
};

export default DynamicForm;
