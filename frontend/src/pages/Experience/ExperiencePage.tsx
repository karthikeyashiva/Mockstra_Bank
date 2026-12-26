import { useNavigate } from 'react-router-dom';
import {
  BankIcon,
  CircleArrowButton,
  FounderCredit,
  GradientBorderCard,
  MockstraHubBadge,
  MockstraLogo,
} from '@/components';
import { EntryLayout } from '@/layouts/EntryLayout';

/** Screen 2: Choose Your Experience ("Mockstra hub"). */
export function ExperiencePage() {
  const navigate = useNavigate();

  return (
    <EntryLayout topLeftSlot={<MockstraHubBadge onClick={() => navigate('/')} />} maxWidthClass="max-w-xl">
      <div className="flex flex-col items-center gap-6 text-center">
        <MockstraLogo variant="square-sm" />
        <FounderCredit size="sm" />

        <div className="space-y-1">
          <h1 className="text-2xl font-extrabold tracking-tight text-mockstra-ink sm:text-3xl">
            Choose your Experience
          </h1>
          <p className="text-sm font-medium text-mockstra-secondary">One platform</p>
        </div>

        <GradientBorderCard
          padding="lg"
          className="flex w-72 cursor-pointer flex-col items-center gap-3 transition duration-200 hover:-translate-y-0.5 hover:shadow-card-hover"
        >
          <button
            type="button"
            onClick={() => navigate('/bank')}
            className="flex w-full flex-col items-center gap-3 text-center focus:outline-none"
          >
            <BankIcon size={56} color="gradient" />
            <div>
              <div className="text-xl font-extrabold tracking-tight text-mockstra-ink">
                Mockstra Bank
              </div>
              <p className="mt-1 text-xs font-medium text-mockstra-secondary">
                Your Digital Banking Experience
              </p>
            </div>
          </button>
          <CircleArrowButton
            size="sm"
            ariaLabel="Enter Mockstra Bank"
            onClick={() => navigate('/bank')}
          />
        </GradientBorderCard>
      </div>
    </EntryLayout>
  );
}
