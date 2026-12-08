import React from 'react';
import { HardDrive } from 'lucide-react';
import GenericListingView from '../../components/GenericListingView';

const ListingView = ({
    darkMode,
    selectedProject,
    s3Storages,
    onSelectStorage,
}) => {
    const { storages, loading, deleteStorage, fetchStorages } = s3Storages;

    const renderSubtitle = (storage) => (
        <span>{storage.bucket}</span>
    );

    const renderBadges = (storage) => ([
        { text: storage.region, variant: 'dxc-badge-neutral' },
    ]);

    return (
        <GenericListingView
            title="S3 Object Storage"
            description="Manage S3-compatible object storage connections for your data platform."
            items={storages}
            loading={loading}
            fetchItems={fetchStorages}
            deleteItem={deleteStorage}
            onSelectItem={(storage) => onSelectStorage(storage)}
            onEditItem={(storage) => onSelectStorage(storage, 'configure')}
            icon={HardDrive}
            entityPath="/s3_storages"
            createConfig={{
                title: 'New S3 Storage',
                buttonText: 'New Storage',
                to: '/s3-storages/new',
            }}
            searchPlaceholder="Search storages..."
            emptyState={{
                title: 'No storage buckets found',
                description: 'Create your first S3 storage connection to get started.',
                icon: <HardDrive size={48} className="text-slate-700" />,
            }}
            renderSubtitle={renderSubtitle}
            renderBadges={renderBadges}
            deleteModalConfig={{
                title: 'Delete S3 Storage',
                message: 'Are you sure you want to delete this S3 storage connection? Any projects using it will lose access to the associated bucket.',
            }}
            darkMode={darkMode}
            selectedProject={selectedProject}
            searchFields={['name', 'title', 'region']}
        />
    );
};

export default ListingView;
