import { lazy, Suspense, type ComponentType } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Skeleton } from '@/components';
import { BankEntryPage } from '@/pages/Auth/BankEntryPage';
import { ExperiencePage } from '@/pages/Experience/ExperiencePage';
import { WelcomePage } from '@/pages/Welcome/WelcomePage';
import { ProtectedRoute } from './ProtectedRoute';

function lazyPage<TModule extends Record<string, ComponentType<any>>, TKey extends keyof TModule>(
  importer: () => Promise<TModule>,
  exportName: TKey
) {
  return lazy(async () => {
    const mod = await importer();
    return { default: mod[exportName] };
  });
}

const CreateAccountPage = lazyPage(() => import('@/pages/Registration/CreateAccountPage'), 'CreateAccountPage');
const RegistrationReviewPage = lazyPage(
  () => import('@/pages/Registration/RegistrationReviewPage'),
  'RegistrationReviewPage'
);
const SignInPage = lazyPage(() => import('@/pages/Auth/SignInPage'), 'SignInPage');
const ForgotPasswordPage = lazyPage(() => import('@/pages/Auth/ForgotPasswordPage'), 'ForgotPasswordPage');
const DashboardPage = lazyPage(() => import('@/pages/Dashboard/DashboardPage'), 'DashboardPage');
const DepositPage = lazyPage(() => import('@/pages/Deposit/DepositPage'), 'DepositPage');
const WithdrawalPage = lazyPage(() => import('@/pages/Withdrawal/WithdrawalPage'), 'WithdrawalPage');
const AtmPage = lazyPage(() => import('@/pages/ATM/AtmPage'), 'AtmPage');
const CardsManagementPage = lazyPage(() => import('@/pages/Cards/CardsManagementPage'), 'CardsManagementPage');
const CardApplicationPage = lazyPage(() => import('@/pages/Cards/CardApplicationPage'), 'CardApplicationPage');
const MoneyTransferPage = lazyPage(() => import('@/pages/Transfer/MoneyTransferPage'), 'MoneyTransferPage');
const AnalyticsPage = lazyPage(() => import('@/pages/Analytics/AnalyticsPage'), 'AnalyticsPage');
const TransactionHistoryPage = lazyPage(
  () => import('@/pages/History/TransactionHistoryPage'),
  'TransactionHistoryPage'
);
const ProfilePage = lazyPage(() => import('@/pages/Profile/ProfilePage'), 'ProfilePage');
const NotificationsPage = lazyPage(() => import('@/pages/Notifications/NotificationsPage'), 'NotificationsPage');
const AiAssistantPage = lazyPage(() => import('@/pages/AI/AiAssistantPage'), 'AiAssistantPage');
const AdminPage = lazyPage(() => import('@/pages/Admin/AdminPage'), 'AdminPage');

function RouteFallback() {
  return (
    <div
      role="status"
      aria-label="Loading page"
      className="mockstra-canvas flex min-h-screen items-center justify-center p-6"
    >
      <div className="w-full max-w-xl">
        <Skeleton className="h-48 w-full rounded-2xl" />
      </div>
    </div>
  );
}

/** Route tree usable inside both BrowserRouter and MemoryRouter (tests). */
export function AppRoutes() {
  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        {/* Entry, Onboarding, & Auth Screens (1–8) */}
        <Route path="/" element={<WelcomePage />} />
        <Route path="/experience" element={<ExperiencePage />} />
        <Route path="/bank" element={<BankEntryPage />} />
        <Route path="/register" element={<CreateAccountPage mode="create" />} />
        <Route path="/register/review" element={<RegistrationReviewPage />} />
        <Route path="/register/modify" element={<CreateAccountPage mode="modify" />} />
        <Route path="/sign-in" element={<SignInPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />

        {/* Authenticated Digital Banking Platform (Screens 9–18 + 4 Supporting Modules) */}
        <Route element={<ProtectedRoute />}>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/deposit" element={<DepositPage />} />
          <Route path="/withdraw" element={<WithdrawalPage />} />
          <Route path="/atm" element={<AtmPage />} />
          <Route path="/cards" element={<CardsManagementPage />} />
          <Route path="/cards/apply/:category" element={<CardApplicationPage step="apply" />} />
          <Route path="/cards/review" element={<CardApplicationPage step="review" />} />
          <Route path="/cards/modify" element={<CardApplicationPage step="modify" />} />
          <Route path="/transfer" element={<MoneyTransferPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/transactions" element={<TransactionHistoryPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/ai" element={<AiAssistantPage />} />
          <Route path="/admin/*" element={<AdminPage />} />
        </Route>

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}

export function AppRouter() {
  return (
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AppRoutes />
    </BrowserRouter>
  );
}
