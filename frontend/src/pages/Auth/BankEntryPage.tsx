import { useNavigate } from 'react-router-dom';
import { BankIcon, Button, GradientBorderCard } from '@/components';
import { EntryLayout } from '@/layouts/EntryLayout';

/** Screen 3: Mockstra Bank Entry Gateway (Create Account / Sign In). */
export function BankEntryPage() {
  const navigate = useNavigate();

  return (
    <EntryLayout maxWidthClass="max-w-md">
      <div className="flex w-full flex-col items-center gap-5">
        <GradientBorderCard padding="lg" className="flex w-full max-w-xs flex-col items-center gap-4 text-center">
          <BankIcon size={64} color="gradient" />
          <div>
            <h1 className="text-2xl font-extrabold tracking-tight text-mockstra-ink">
              Mockstra Bank
            </h1>
            <p className="mt-1 text-sm font-medium text-mockstra-secondary">
              Your Digital Banking Experience
            </p>
          </div>
        </GradientBorderCard>

        <div className="flex w-full max-w-xs flex-col gap-3">
          <Button variant="gradient" size="lg" fullWidth onClick={() => navigate('/register')}>
            Create Account
          </Button>
          <Button variant="outlined" size="lg" fullWidth onClick={() => navigate('/sign-in')}>
            Sign In
          </Button>
          <Button variant="ghost" size="sm" onClick={() => navigate('/experience')}>
            Back to Experiences
          </Button>
        </div>
      </div>
    </EntryLayout>
  );
}
