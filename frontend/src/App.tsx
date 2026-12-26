import { AuthProvider } from '@/context/AuthContext';
import { CardApplicationProvider } from '@/context/CardApplicationContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { RegistrationProvider } from '@/context/RegistrationContext';
import { ToastProvider } from '@/context/ToastContext';
import { AppRouter } from '@/routes/AppRouter';

/** Root Mockstra Bank Application wiring shared providers and all 18 + 4 routes. */
export function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <NotificationProvider>
          <RegistrationProvider>
            <CardApplicationProvider>
              <AppRouter />
            </CardApplicationProvider>
          </RegistrationProvider>
        </NotificationProvider>
      </AuthProvider>
    </ToastProvider>
  );
}
