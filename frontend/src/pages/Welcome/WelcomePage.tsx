import { useNavigate } from 'react-router-dom';
import { CircleArrowButton, FounderCredit, MockstraLogo } from '@/components';
import { EntryLayout } from '@/layouts/EntryLayout';

/** Screen 1: Mockstra Welcome / Splash Screen. */
export function WelcomePage() {
  const navigate = useNavigate();

  return (
    <EntryLayout maxWidthClass="max-w-lg">
      <div className="flex flex-col items-center gap-7 text-center">
        <MockstraLogo variant="square-lg" />
        <FounderCredit size="md" />
        <CircleArrowButton
          ariaLabel="Continue to Choose Your Experience"
          onClick={() => navigate('/experience')}
        />
      </div>
    </EntryLayout>
  );
}
