import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { KeyRound, Lock, Mail } from 'lucide-react';
import { AlertBanner, Button, Input, PasswordInput } from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useToast } from '@/context/ToastContext';
import { EntryLayout } from '@/layouts/EntryLayout';
import { ApiRequestError } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { emailSchema } from '@/utils/validation';

/** Screen 7: Customer Sign In (uses locked Mockstra Bank building header icon). */
export function SignInPage() {
  const navigate = useNavigate();
  const { applyAuthenticatedSession } = useAuth();
  const { pushToast } = useToast();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [lockoutSec, setLockoutSec] = useState(0);
  const [fieldErrors, setFieldErrors] = useState<{ email?: string; password?: string }>({});

  useEffect(() => {
    setErrorMsg(null);
    setLockoutSec(0);
  }, [email, password]);

  useEffect(() => {
    if (lockoutSec <= 0) return;
    const t = window.setInterval(() => setLockoutSec((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearInterval(t);
  }, [lockoutSec]);

  const formatCountdown = (totalSec: number): string => {
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    return mins > 0 ? `${mins}m ${String(secs).padStart(2, '0')}s` : `${secs}s`;
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const errs: { email?: string; password?: string } = {};
    const parsedEmail = emailSchema.safeParse(email);
    if (!parsedEmail.success) {
      errs.email = parsedEmail.error.issues[0]?.message ?? 'Enter a valid email address.';
    }
    if (!password) {
      errs.password = 'Enter your password.';
    }
    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) return;

    setSubmitting(true);
    setErrorMsg(null);
    setLockoutSec(0);
    try {
      const { data } = await authService.signIn({
        email: parsedEmail.data!,
        password,
      });
      await applyAuthenticatedSession(data);
      pushToast('success', 'Signed in to Mockstra Bank.', 'Welcome Back');
      navigate('/dashboard', { replace: true });
    } catch (err) {
      if (err instanceof ApiRequestError) {
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (err.status === 429 && retrySec > 0) {
          setLockoutSec(retrySec);
        }
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Unable to sign in right now. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <EntryLayout showBankHeader pillLabel="Sign In" pillIcon={<Lock size={15} />} maxWidthClass="max-w-md">
      <form
        onSubmit={handleSubmit}
        noValidate
        className="mockstra-surface-card w-full max-w-md space-y-5 p-6 sm:p-8"
      >
        {errorMsg && (
          <AlertBanner
            tone={lockoutSec > 0 ? 'warning' : 'error'}
            title={lockoutSec > 0 ? `Sign-In Locked (${formatCountdown(lockoutSec)} remaining)` : 'Sign In Failed'}
            message={errorMsg}
          />
        )}

        <Input
          label="Email"
          type="email"
          autoComplete="email"
          placeholder="Enter email"
          leftIcon={<Mail size={16} />}
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={fieldErrors.email}
          required
        />

        <PasswordInput
          label="Password"
          autoComplete="current-password"
          placeholder="Password"
          leftIcon={<Lock size={16} />}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={fieldErrors.password}
          required
        />

        <div className="space-y-3 pt-1">
          <Button
            variant="outlined"
            fullWidth
            leftIcon={<KeyRound size={15} />}
            onClick={() => navigate('/forgot-password')}
          >
            Forgot Password?
          </Button>

          <Button type="submit" variant="gradient" size="lg" fullWidth loading={submitting}>
            Sign In
          </Button>
        </div>

        <p className="text-center text-xs text-mockstra-secondary">
          New to Mockstra Bank?{' '}
          <Link to="/register" className="font-bold text-mockstra-purple-deep hover:underline">
            Create Account
          </Link>
        </p>
      </form>
    </EntryLayout>
  );
}
