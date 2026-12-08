import React, { useState } from 'react';
import { useMatch, useNavigate } from 'react-router-dom';
import {
    Database,
    Link as LinkIcon,
    RefreshCcw,
    AlertCircle,
    CheckCircle2,
    Globe,
    FileUp,
    Server,
    HardDrive,
    Library,
    Edit2,
    Trash2
} from 'lucide-react';
import { cn } from '../../utils/cn';
import Modal from '../../components/Modal';
import DynamicForm from '../../components/DynamicForm';
import GenericListingView from '../../components/GenericListingView';
import ProbeTestControls from '../../components/ProbeTestControls';
import ResourceCreatePage from '../../components/ResourceCreatePage';

const BaseSourceListingView = ({ 
    darkMode, 
    hook, 
    title, 
    description, 
    entityPath, 
    basePath = entityPath,
    icon: DefaultIcon,
    createTitle = "Register Source",
    createButtonText = "New Source",
    searchPlaceholder = "Search sources...",
    renderSubtitle
}) => {
    const navigate = useNavigate();
    const isCreateRoute = Boolean(useMatch(`${basePath}/new`));
    const { items, loading, deleteItem, testConnection, fetchItems } = hook;
    const [editItem, setEditItem] = useState(null);
    const [testingId, setTestingId] = useState(null);
    const [testResult, setTestResult] = useState(null);
    const [modalTestResult, setModalTestResult] = useState(null);
    const [testingConnection, setTestingConnection] = useState(false);

    const runModalTestConnection = async (formData, probeProjectId = null) => {
        setTestingConnection(true);
        setModalTestResult(null);
        try {
            const payload = { ...formData };
            if (probeProjectId) {
                payload.probe_project_id = probeProjectId;
            }
            const result = editItem?.id
                ? await testConnection(editItem.id, payload)
                : await testConnection(payload);
            setModalTestResult({
                success: true,
                message: result.message || 'Connection successful!',
            });
        } catch (err) {
            setModalTestResult({
                success: false,
                message: err.response?.data?.detail?.msg || err.response?.data?.detail || err.message || 'Connection failed',
            });
        } finally {
            setTestingConnection(false);
        }
    };

    const handleTest = async (e, id) => {
        e.stopPropagation();
        setTestingId(id);
        setTestResult(null);
        try {
            const result = await testConnection(id);
            setTestResult({ id, success: true, message: result.message || 'Connection successful' });
        } catch (err) {
            setTestResult({ id, success: false, message: err.response?.data?.detail || 'Connection failed' });
        } finally {
            setTestingId(null);
        }
    };

    const renderActions = (item, state, { onDelete, canUpdate, canDelete, canExecute }) => (
        <React.Fragment>
            {canUpdate && (
                <button
                    onClick={(e) => {
                        e.stopPropagation();
                        setEditItem(item);
                    }}
                    className="dxc-btn-icon p-2"
                    title="Edit"
                >
                    <Edit2 size={16} />
                </button>
            )}
            {canDelete && onDelete && (
                <button
                    onClick={(e) => onDelete(e, item)}
                    className="dxc-btn-icon-danger p-2"
                    title="Delete"
                >
                    <Trash2 size={16} />
                </button>
            )}
            {canExecute && (
                <button
                    onClick={(e) => handleTest(e, item.id)}
                    disabled={testingId === item.id}
                    className="dxc-btn-icon p-2 disabled:opacity-50"
                    title={testingId === item.id ? 'TESTING...' : 'Test Connection'}
                >
                    {testingId === item.id ? <RefreshCcw className="w-4 h-4 animate-spin" /> : <LinkIcon className="w-4 h-4" />}
                </button>
            )}
        </React.Fragment>
    );

    const renderExtraItemContent = (item) => (
        testResult?.id === item.id && (
            <div className="px-4 pb-4">
                <div className={cn(
                    "p-3 rounded-xl border flex items-center gap-2 text-sm font-bold animate-in fade-in zoom-in-95",
                    testResult.success
                        ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-500"
                        : "bg-rose-500/10 border-rose-500/20 text-rose-500"
                )}>
                    {testResult.success ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                    {testResult.message}
                </div>
            </div>
        )
    );

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title={createTitle}
                description={description}
                breadcrumbParent={title}
                icon={DefaultIcon}
                entityPath={entityPath}
                darkMode={darkMode}
                onBack={() => {
                    setModalTestResult(null);
                    navigate(basePath);
                }}
                onSuccess={async () => {
                    setModalTestResult(null);
                    await fetchItems?.();
                    navigate(basePath);
                }}
                renderExtraActions={(formData) => (
                    <ProbeTestControls
                        darkMode={darkMode}
                        testingConnection={testingConnection}
                        onTest={runModalTestConnection}
                        formData={formData}
                    />
                )}
                extraContent={modalTestResult && (
                    <div className={cn(
                        "p-4 rounded-xl border flex items-center gap-3 text-sm font-bold",
                        modalTestResult.success
                            ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-600"
                            : "bg-rose-500/10 border-rose-500/20 text-rose-600"
                    )}>
                        {modalTestResult.success ? <CheckCircle2 size={18} /> : <AlertCircle size={18} />}
                        {modalTestResult.message}
                    </div>
                )}
            />
        );
    }

    return (
        <>
            <GenericListingView
                title={title}
                description={description}
                items={items}
                loading={loading}
                fetchItems={fetchItems}
                deleteItem={deleteItem}
                icon={DefaultIcon}
                entityPath={entityPath}
                createConfig={{
                    title: createTitle,
                    buttonText: createButtonText,
                    to: `${basePath}/new`,
                }}
                searchPlaceholder={searchPlaceholder}
                emptyState={{
                    title: `No ${title.toLowerCase()} found`,
                    description: "Register a new source to use it in your data platform.",
                    icon: <Library size={48} className="text-slate-700" />
                }}
                renderSubtitle={renderSubtitle}
                renderIcon={() => DefaultIcon}
                renderActions={renderActions}
                renderExtraItemContent={renderExtraItemContent}
                darkMode={darkMode}
                searchFields={["name", "title"]}
            />

            <Modal
                isOpen={!!editItem}
                onClose={() => {
                    setEditItem(null);
                    setModalTestResult(null);
                }}
                title={`Edit ${title}`}
                darkMode={darkMode}
            >
                <div className="space-y-4">
                    {modalTestResult && (
                        <div className={cn(
                            "p-4 rounded-xl border flex items-center gap-3 text-sm font-bold",
                            modalTestResult.success
                                ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-600"
                                : "bg-rose-500/10 border-rose-500/20 text-rose-600"
                        )}>
                            {modalTestResult.success ? <CheckCircle2 size={18} /> : <AlertCircle size={18} />}
                            {modalTestResult.message}
                        </div>
                    )}
                    {editItem && (
                        <DynamicForm
                            entityPath={entityPath}
                            mode="edit"
                            initialData={editItem}
                            darkMode={darkMode}
                            onSuccess={() => {
                                setEditItem(null);
                                setModalTestResult(null);
                                fetchItems();
                            }}
                            onCancel={() => {
                                setEditItem(null);
                                setModalTestResult(null);
                            }}
                            renderExtraActions={(formData) => (
                                <ProbeTestControls
                                    darkMode={darkMode}
                                    testingConnection={testingConnection}
                                    onTest={runModalTestConnection}
                                    formData={formData}
                                />
                            )}
                        />
                    )}
                </div>
            </Modal>
        </>
    );
};

export default BaseSourceListingView;
