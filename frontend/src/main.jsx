import { StrictMode, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import './index.css'
import { AuthProvider } from './providers/AuthProvider'

const MainLayout = lazy(() => import('./layouts/MainLayout'))
const HomePage = lazy(() => import('./pages/HomePage'))
const BlueprintWizardPage = lazy(() => import('./pages/getting_started/BlueprintWizardPage'))
const DataPlatformsPage = lazy(() => import('./pages/data_platforms/Page'))
const LoginPage = lazy(() => import('./pages/LoginPage'))
const CallbackPage = lazy(() => import('./pages/CallbackPage'))
const ProjectsPage = lazy(() => import('./pages/projects/Page'))
const K8sClustersPage = lazy(() => import('./pages/k8s_clusters/Page'))
const PodTerminalPage = lazy(() => import('./pages/k8s_clusters/PodTerminalPage'))
const PodLogsPage = lazy(() => import('./pages/k8s_clusters/PodLogsPage'))
const DatabaseSourcesPage = lazy(() => import('./pages/data_sources/DatabaseSourcesPage'))
const PgSqlPage = lazy(() => import('./pages/pgsql/Page'))
const S3StoragePage = lazy(() => import('./pages/s3_storage/Page'))
const LdapConfigPage = lazy(() => import('./pages/ldap_config/Page'))
const SmtpConfigPage = lazy(() => import('./pages/smtp_config/Page'))
const SSHKeysPage = lazy(() => import('./pages/ssh_keys/Page'))
const GitReposPage = lazy(() => import('./pages/git_repos/Page'))
const ContainerRegistriesPage = lazy(() => import('./pages/container_registries/Page'))
const TrustedCertsPage = lazy(() => import('./pages/trusted_certs/Page'))
const HiveMetastorePage = lazy(() => import('./pages/hive_metastore/Page'))
const TrinoPage = lazy(() => import('./pages/trino/Page'))
const SupersetPage = lazy(() => import('./pages/superset/Page'))
const AirflowPage = lazy(() => import('./pages/airflow/Page'))
const KafkaPage = lazy(() => import('./pages/kafka/Page'))
const NifiPage = lazy(() => import('./pages/nifi/Page'))
const DorisPage = lazy(() => import('./pages/doris/Page'))
const DorisDisaggregatedPage = lazy(() => import('./pages/doris_disaggregated/Page'))
const PgSqlBackupPage = lazy(() => import('./pages/backup/pgsql/Page'))
const DorisBackupPage = lazy(() => import('./pages/backup/doris/Page'))
const NifiBackupPage = lazy(() => import('./pages/backup/nifi/Page'))
const FoundationDBPage = lazy(() => import('./pages/foundationdb/Page'))
const CustomAppPage = lazy(() => import('./pages/custom_app/Page'))
const StacksPage = lazy(() => import('./pages/stacks/Page'))
const UsersPage = lazy(() => import('./pages/users/Page'))
const UserSettingsPage = lazy(() => import('./pages/user_settings/Page'))
const SystemUpdatesPage = lazy(() => import('./pages/system_updates/SystemUpdatesPage'))
const SystemLicensePage = lazy(() => import('./pages/system_license/SystemLicensePage'))

import { ProtectedRoute } from './components/ProtectedRoute'

const router = createBrowserRouter([
  {
    path: '/',
    element: (
      <ProtectedRoute>
        <MainLayout />
      </ProtectedRoute>
    ),
    children: [
      {
        index: true,
        element: <HomePage />,
      },
      {
        path: 'getting-started',
        element: <BlueprintWizardPage />,
      },
      {
        path: 'data-platforms',
        element: <DataPlatformsPage />,
      },
      {
        path: 'data-platforms/:id',
        element: <DataPlatformsPage />,
      },
      {
        path: 'projects',
        element: <ProjectsPage />,
      },
      {
        path: 'projects/new',
        element: <ProjectsPage />,
      },
      {
        path: 'projects/:id',
        element: <ProjectsPage />,
      },
      {
        path: 'stacks',
        element: <StacksPage />,
      },
      {
        path: 'k8s-clusters',
        element: <K8sClustersPage />,
      },
      {
        path: 'k8s-clusters/new',
        element: <K8sClustersPage />,
      },
      {
        path: 'k8s-clusters/:id',
        element: <K8sClustersPage />,
      },
      {
        path: 'k8s-clusters/:id/pods/:namespace/:podName/terminal',
        element: <PodTerminalPage />,
      },
      {
        path: 'k8s-clusters/:id/pods/:namespace/:podName/logs',
        element: <PodLogsPage />,
      },

      {
        path: 'database-sources',
        element: <DatabaseSourcesPage />,
      },
      {
        path: 'database-sources/new',
        element: <DatabaseSourcesPage />,
      },
      {
        path: 's3-storages',
        element: <S3StoragePage />,
      },
      {
        path: 's3-storages/new',
        element: <S3StoragePage />,
      },
      {
        path: 's3-storages/:id',
        element: <S3StoragePage />,
      },
      {
        path: 'ldap-configs',
        element: <LdapConfigPage />,
      },
      {
        path: 'ldap-configs/new',
        element: <LdapConfigPage />,
      },
      {
        path: 'ldap-configs/:id',
        element: <LdapConfigPage />,
      },
      {
        path: 'smtp-configs',
        element: <SmtpConfigPage />,
      },
      {
        path: 'smtp-configs/new',
        element: <SmtpConfigPage />,
      },
      {
        path: 'smtp-configs/:id',
        element: <SmtpConfigPage />,
      },
      {
        path: 'ssh-keys',
        element: <SSHKeysPage />,
      },
      {
        path: 'ssh-keys/new',
        element: <SSHKeysPage />,
      },
      {
        path: 'ssh-keys/:id',
        element: <SSHKeysPage />,
      },
      {
        path: 'git-repos',
        element: <GitReposPage />,
      },
      {
        path: 'git-repos/new',
        element: <GitReposPage />,
      },
      {
        path: 'git-repos/:id',
        element: <GitReposPage />,
      },
      {
        path: 'container-registries',
        element: <ContainerRegistriesPage />,
      },
      {
        path: 'container-registries/new',
        element: <ContainerRegistriesPage />,
      },
      {
        path: 'container-registries/:id',
        element: <ContainerRegistriesPage />,
      },
      {
        path: 'trusted-certs',
        element: <TrustedCertsPage />,
      },
      {
        path: 'trusted-certs/new',
        element: <TrustedCertsPage />,
      },
      {
        path: 'trusted-certs/:id',
        element: <TrustedCertsPage />,
      },
      {
        path: 'users',
        element: <UsersPage />,
      },
      {
        path: 'users/new',
        element: <UsersPage />,
      },
      {
        path: 'user-settings',
        element: <UserSettingsPage />,
      },
      {
        path: 'system/updates',
        element: <SystemUpdatesPage />,
      },
      {
        path: 'system/license',
        element: <SystemLicensePage />,
      },

      {
        path: 'platform/pgsql',
        element: <PgSqlPage />,
      },
      {
        path: 'platform/pgsql/new',
        element: <PgSqlPage />,
      },
      {
        path: 'platform/pgsql/:id',
        element: <PgSqlPage />,
      },
      {
        path: 'platform/hive-metastore',
        element: <HiveMetastorePage />,
      },
      {
        path: 'platform/hive-metastore/new',
        element: <HiveMetastorePage />,
      },
      {
        path: 'platform/hive-metastore/:id',
        element: <HiveMetastorePage />,
      },
      {
        path: 'platform/trino',
        element: <TrinoPage />,
      },
      {
        path: 'platform/trino/new',
        element: <TrinoPage />,
      },
      {
        path: 'platform/trino/:id',
        element: <TrinoPage />,
      },
      {
        path: 'platform/superset',
        element: <SupersetPage />,
      },
      {
        path: 'platform/superset/new',
        element: <SupersetPage />,
      },
      {
        path: 'platform/superset/:id',
        element: <SupersetPage />,
      },
      {
        path: 'platform/custom-app',
        element: <CustomAppPage />,
      },
      {
        path: 'platform/custom-app/new',
        element: <CustomAppPage />,
      },
      {
        path: 'platform/custom-app/:id',
        element: <CustomAppPage />,
      },
      {
        path: 'platform/airflow',
        element: <AirflowPage />,
      },
      {
        path: 'platform/airflow/new',
        element: <AirflowPage />,
      },
      {
        path: 'platform/airflow/:id',
        element: <AirflowPage />,
      },
      {
        path: 'platform/kafka',
        element: <KafkaPage />,
      },
      {
        path: 'platform/kafka/new',
        element: <KafkaPage />,
      },
      {
        path: 'platform/kafka/:id',
        element: <KafkaPage />,
      },
      {
        path: 'platform/nifi',
        element: <NifiPage />,
      },
      {
        path: 'platform/nifi/new',
        element: <NifiPage />,
      },
      {
        path: 'platform/nifi/:id',
        element: <NifiPage />,
      },
      {
        path: 'platform/doris',
        element: <DorisPage />,
      },
      {
        path: 'platform/doris/new',
        element: <DorisPage />,
      },
      {
        path: 'platform/doris/:id',
        element: <DorisPage />,
      },
      {
        path: 'platform/doris-disaggregated',
        element: <DorisDisaggregatedPage />,
      },
      {
        path: 'platform/doris-disaggregated/new',
        element: <DorisDisaggregatedPage />,
      },
      {
        path: 'platform/doris-disaggregated/:id',
        element: <DorisDisaggregatedPage />,
      },
      {
        path: 'platform/foundationdb',
        element: <FoundationDBPage />,
      },
      {
        path: 'platform/foundationdb/new',
        element: <FoundationDBPage />,
      },
      {
        path: 'platform/foundationdb/:id',
        element: <FoundationDBPage />,
      },
      {
        path: 'backup/pgsql',
        element: <PgSqlBackupPage />,
      },
      {
        path: 'backup/pgsql/new',
        element: <PgSqlBackupPage />,
      },
      {
        path: 'backup/pgsql/:id',
        element: <PgSqlBackupPage />,
      },
      {
        path: 'backup/doris',
        element: <DorisBackupPage />,
      },
      {
        path: 'backup/doris/new',
        element: <DorisBackupPage />,
      },
      {
        path: 'backup/doris/:id',
        element: <DorisBackupPage />,
      },
      {
        path: 'backup/nifi',
        element: <NifiBackupPage />,
      },
      {
        path: 'backup/nifi/new',
        element: <NifiBackupPage />,
      },
      {
        path: 'backup/nifi/:id',
        element: <NifiBackupPage />,
      },
      {
        path: 'platform/:service',
        element: <div className="p-8 text-center text-slate-500 text-base italic">This platform service is not yet implemented in React.</div>,
      }
    ]
  },
  {
    path: '/login',
    element: <LoginPage />
  },
  {
    path: '/callback',
    element: <CallbackPage />
  }
])

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <AuthProvider>
      <Suspense fallback={<div className="flex h-screen w-screen items-center justify-center p-8 text-slate-500">Loading...</div>}>
        <RouterProvider router={router} />
      </Suspense>
    </AuthProvider>
  </StrictMode>,
)

