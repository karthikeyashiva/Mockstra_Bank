import { ArrowRight } from 'lucide-react';

export interface CircleArrowButtonProps {
  onClick: () => void;
  ariaLabel?: string;
  size?: 'sm' | 'lg';
  disabled?: boolean;
  className?: string;
}

/** Circular right-facing navigation arrow button with gradient ring matching PDF pages 1 & 2. */
export function CircleArrowButton({
  onClick,
  ariaLabel = 'Continue',
  size = 'lg',
  disabled = false,
  className = '',
}: CircleArrowButtonProps) {
  const sizeClass = size === 'lg' ? 'h-14 w-14' : 'h-9 w-9';
  const iconSize = size === 'lg' ? 24 : 16;

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={ariaLabel}
      className={`${sizeClass} mockstra-gradient-border inline-flex items-center justify-center rounded-full text-mockstra-ink shadow-glow transition duration-200 hover:scale-105 hover:shadow-card-hover active:scale-95 disabled:cursor-not-allowed disabled:opacity-50 ${className}`}
    >
      <ArrowRight size={iconSize} strokeWidth={2.2} />
    </button>
  );
}
