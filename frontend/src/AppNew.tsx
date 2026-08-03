/**
 * 新版 App.tsx - 使用新的布局和路由
 */
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from '@/components/theme-provider';
import ErrorBoundary from '@/components/ErrorBoundary';
import { AppLayout } from '@/components/layout/AppLayout';
import { queryClient } from '@/lib/query-client';
import { HomePage } from '@/pages/HomePage';
import { SitesPageNew } from '@/pages/SitesPageNew';
import { LogsPageNew } from '@/pages/LogsPageNew';
import { SettingsPage } from '@/pages/SettingsPage';
import { ActionManagementPage } from '@/pages/ActionManagementPage';
import { DiagnosisReportsPage } from '@/pages/DiagnosisReportsPage';
import { Toaster } from '@/components/ui/sonner';

function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider defaultTheme="system" storageKey="auto-login-theme">
          <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
            <AppLayout>
              <Routes>
                <Route path="/" element={<HomePage />} />
                <Route path="/sites" element={<SitesPageNew />} />
                <Route path="/logs" element={<LogsPageNew />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="/actions" element={<ActionManagementPage />} />
                <Route path="/diagnosis-reports" element={<DiagnosisReportsPage />} />
              </Routes>
            </AppLayout>
          </BrowserRouter>
          <Toaster richColors position="top-right" />
        </ThemeProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
