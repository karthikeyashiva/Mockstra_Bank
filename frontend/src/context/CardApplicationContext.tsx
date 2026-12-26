import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react';
import type { BankAccount, CardApplicationFormState, CardCategory, CustomerProfile } from '@/types';
import { useAuth } from './AuthContext';

const DEFAULT_DAILY_LIMIT_PAISE = 5_000_000; // ₹50,000 default

interface CardApplicationContextValue {
  draft: CardApplicationFormState | null;
  initApplication: (
    category: CardCategory,
    profile: CustomerProfile,
    account: BankAccount
  ) => void;
  updateDraft: (patch: Partial<CardApplicationFormState>) => void;
  clearDraft: () => void;
}

const CardApplicationContext = createContext<CardApplicationContextValue | null>(null);

export function CardApplicationProvider({ children }: { children: ReactNode }) {
  const { session } = useAuth();
  const [draft, setDraft] = useState<CardApplicationFormState | null>(null);
  const currentCustomerId = session?.customerId ?? null;

  useEffect(() => {
    setDraft(null);
  }, [currentCustomerId]);

  const initApplication = useCallback(
    (category: CardCategory, profile: CustomerProfile, account: BankAccount) => {
      setDraft({
        cardCategory: category,
        fullName: profile.fullName,
        accountNumber: account.accountNumber,
        mockIfscCode: account.mockIfscCode,
        email: profile.email,
        emailVerified: profile.emailVerified,
        pin: '',
        confirmPin: '',
        pinConfigured: false,
        dailyLimitPaise: DEFAULT_DAILY_LIMIT_PAISE,
      });
    },
    []
  );

  const updateDraft = useCallback((patch: Partial<CardApplicationFormState>) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...patch };
      next.pinConfigured = /^\d{4}$/.test(next.pin) && next.pin === next.confirmPin;
      return next;
    });
  }, []);

  const clearDraft = useCallback(() => {
    setDraft(null);
  }, []);

  return (
    <CardApplicationContext.Provider value={{ draft, initApplication, updateDraft, clearDraft }}>
      {children}
    </CardApplicationContext.Provider>
  );
}

export function useCardApplication(): CardApplicationContextValue {
  const ctx = useContext(CardApplicationContext);
  if (!ctx) throw new Error('useCardApplication must be used within CardApplicationProvider.');
  return ctx;
}
