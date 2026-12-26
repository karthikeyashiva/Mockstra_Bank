import { Wifi } from 'lucide-react';
import { CARD_CATEGORY_LABELS, type CardCategory, type CardStatus } from '@/types';
import { BankIcon } from '@/components/brand/BankIcon';

export interface CardPreviewProps {
  cardCategory: CardCategory;
  cardholderName: string;
  maskedNumber?: string;
  expiryMonth?: number | null;
  expiryYear?: number | null;
  status?: CardStatus;
  compact?: boolean;
  className?: string;
}

const CATEGORY_GRADIENTS: Record<CardCategory, string> = {
  debit: 'linear-gradient(135deg, #BE8BF2 0%, #99B5F4 52%, #8CE3D6 100%)',
  credit: 'linear-gradient(135deg, #9C72E8 0%, #7C9FF2 50%, #5ECFC4 100%)',
  shopping: 'linear-gradient(135deg, #D38CF0 0%, #AE9FF4 50%, #8CE6CF 100%)',
  prepaid: 'linear-gradient(135deg, #A993F2 0%, #88C2F4 55%, #79DFD2 100%)',
};

/** Fictional Mockstra virtual card preview matching PDF pages 9 and 13. */
export function CardPreview({
  cardCategory,
  cardholderName,
  maskedNumber = '•••• •••• •••• 0000',
  expiryMonth,
  expiryYear,
  status = 'active',
  compact = false,
  className = '',
}: CardPreviewProps) {
  const validity =
    expiryMonth && expiryYear
      ? `${String(expiryMonth).padStart(2, '0')}/${String(expiryYear).slice(-2)}`
      : 'MM/YY';

  const inactive = status !== 'active';

  return (
    <div
      className={`relative overflow-hidden rounded-2xl text-mockstra-ink shadow-card transition ${
        compact ? 'aspect-[1.75/1] max-w-[220px] p-3.5' : 'aspect-[1.68/1] w-full max-w-sm p-5'
      } ${inactive ? 'grayscale-[0.45] opacity-85' : ''} ${className}`}
      style={{ backgroundImage: CATEGORY_GRADIENTS[cardCategory] }}
    >
      {/* Subtle watermark bank icon */}
      <div className="pointer-events-none absolute -bottom-3 right-3 opacity-[0.12]">
        <BankIcon size={compact ? 58 : 108} color="ink" />
      </div>

      <div className="relative z-10 flex h-full flex-col justify-between">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <BankIcon size={compact ? 16 : 22} color="ink" />
            <span className={`${compact ? 'text-[11px]' : 'text-sm'} font-extrabold tracking-tight`}>
              Mockstra Bank
            </span>
          </div>
          <span
            className={`rounded-full bg-white/45 px-2.5 py-0.5 font-bold text-mockstra-ink backdrop-blur-sm ${
              compact ? 'text-[9px]' : 'text-[11px]'
            }`}
          >
            {CARD_CATEGORY_LABELS[cardCategory]}
          </span>
        </div>

        {/* EMV Chip + Contactless */}
        <div className="flex items-center gap-2">
          <div
            className={`${compact ? 'h-5 w-7' : 'h-7 w-10'} rounded-md border border-mockstra-ink/35 bg-white/40`}
          />
          <Wifi size={compact ? 14 : 18} className="rotate-90 text-mockstra-ink" />
          <span className={`${compact ? 'text-[8px]' : 'text-[10px]'} ml-auto font-semibold uppercase tracking-wider text-mockstra-ink`}>
            Simulation
          </span>
        </div>

        <div>
          <div
            className={`font-mono font-bold tracking-[0.18em] ${
              compact ? 'text-[10px]' : 'text-sm sm:text-base'
            }`}
          >
            {maskedNumber}
          </div>
          <div className={`mt-2 flex items-end justify-between ${compact ? 'text-[9px]' : 'text-xs'}`}>
            <div>
              <div className="text-[9px] font-semibold uppercase tracking-wider text-mockstra-ink">Cardholder</div>
              <div className="max-w-[180px] truncate font-bold uppercase">
                {cardholderName || 'CARDHOLDER NAME'}
              </div>
            </div>
            <div className="text-right">
              <div className="text-[9px] font-semibold uppercase tracking-wider text-mockstra-ink">Valid Thru</div>
              <div className="font-bold tabular-nums">{validity}</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
