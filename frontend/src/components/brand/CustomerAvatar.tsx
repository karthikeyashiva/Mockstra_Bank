import { useEffect, useState } from 'react';
import type { Gender } from '@/types';

export interface CustomerAvatarProps {
  photoUrl?: string | null;
  gender?: Gender | '' | string | null;
  name?: string;
  sizeClass?: string;
  ariaLabel?: string;
  className?: string;
}

function MaleAnimeSvg() {
  return (
    <svg viewBox="0 0 96 96" className="h-full w-full" aria-hidden="true">
      <defs>
        <linearGradient id="maleBg" x1="0" y1="0" x2="96" y2="96" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#9BB7F4" />
          <stop offset="100%" stopColor="#83E4D5" />
        </linearGradient>
      </defs>
      <rect width="96" height="96" rx="48" fill="url(#maleBg)" />
      <path d="M20 96C23 76 34 68 48 68C62 68 73 76 76 96H20Z" fill="#172033" />
      <path d="M41 68L48 77L55 68" fill="#FFFFFF" />
      <path d="M48 77L45 92H51L48 77Z" fill="#C48AF2" />
      <rect x="42" y="56" width="12" height="14" rx="5" fill="#F6D5BE" />
      <circle cx="48" cy="43" r="17" fill="#FCE0CC" />
      <path
        d="M29 41C29 25 38 18 48 18C60 18 67 27 67 41C63 34 58 31 52 33C46 28 38 30 33 36C31 38 30 40 29 41Z"
        fill="#1E293B"
      />
      <ellipse cx="41.5" cy="44" rx="2.3" ry="3.1" fill="#172033" />
      <ellipse cx="54.5" cy="44" rx="2.3" ry="3.1" fill="#172033" />
      <circle cx="40.8" cy="42.8" r="0.9" fill="#FFFFFF" />
      <circle cx="53.8" cy="42.8" r="0.9" fill="#FFFFFF" />
      <path d="M43 52C46 54.5 50 54.5 53 52" stroke="#B45309" strokeWidth="1.8" strokeLinecap="round" fill="none" />
    </svg>
  );
}

function FemaleAnimeSvg() {
  return (
    <svg viewBox="0 0 96 96" className="h-full w-full" aria-hidden="true">
      <defs>
        <linearGradient id="femaleBg" x1="0" y1="0" x2="96" y2="96" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#C48AF2" />
          <stop offset="100%" stopColor="#83E4D5" />
        </linearGradient>
      </defs>
      <rect width="96" height="96" rx="48" fill="url(#femaleBg)" />
      <path d="M24 68C24 41 31 20 48 20C65 20 72 41 72 68V82H24V68Z" fill="#2D1E3E" />
      <path d="M21 96C24 76 35 68 48 68C61 68 72 76 75 96H21Z" fill="#172033" />
      <path d="M41 69L48 76L55 69" stroke="#FFFFFF" strokeWidth="2.5" fill="none" strokeLinecap="round" />
      <rect x="42" y="56" width="12" height="14" rx="5" fill="#FCE0CC" />
      <circle cx="48" cy="44" r="16.5" fill="#FFE6D5" />
      <path
        d="M30 41C32 25 40 20 48 20C57 20 65 26 66 41C61 32 54 30 48 34C42 30 35 33 30 41Z"
        fill="#2D1E3E"
      />
      <ellipse cx="41.5" cy="45" rx="2.5" ry="3.4" fill="#172033" />
      <ellipse cx="54.5" cy="45" rx="2.5" ry="3.4" fill="#172033" />
      <circle cx="40.7" cy="43.7" r="1" fill="#FFFFFF" />
      <circle cx="53.7" cy="43.7" r="1" fill="#FFFFFF" />
      <circle cx="37" cy="49.5" r="2.2" fill="#F472B6" opacity="0.45" />
      <circle cx="59" cy="49.5" r="2.2" fill="#F472B6" opacity="0.45" />
      <path d="M44 53C46.5 55 49.5 55 52 53" stroke="#BE185D" strokeWidth="1.8" strokeLinecap="round" fill="none" />
    </svg>
  );
}

function NeutralBankingAvatarSvg() {
  return (
    <svg viewBox="0 0 96 96" className="h-full w-full" aria-hidden="true">
      <defs>
        <linearGradient id="neutralBg" x1="0" y1="0" x2="96" y2="96" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#C48AF2" />
          <stop offset="50%" stopColor="#9BB7F4" />
          <stop offset="100%" stopColor="#83E4D5" />
        </linearGradient>
      </defs>
      <rect width="96" height="96" rx="48" fill="url(#neutralBg)" />
      <circle cx="48" cy="36" r="15" fill="#172033" opacity="0.88" />
      <path d="M22 92C25 70 35 62 48 62C61 62 71 70 74 92H22Z" fill="#172033" opacity="0.88" />
    </svg>
  );
}

/**
 * Renders uploaded customer photograph cleanly, or falls back deterministically
 * to Male Anime / Female Anime / Neutral avatar strictly from explicit gender selection.
 */
export function CustomerAvatar({
  photoUrl,
  gender,
  name = 'Customer',
  sizeClass = 'h-12 w-12',
  ariaLabel,
  className = '',
}: CustomerAvatarProps) {
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setImgFailed(false);
  }, [photoUrl]);

  const showPhoto = Boolean(photoUrl && !imgFailed);

  return (
    <div
      aria-label={ariaLabel}
      className={`overflow-hidden rounded-full border border-mockstra-purple/35 bg-mockstra-gradient shadow-soft ${sizeClass} ${className}`}
    >
      {showPhoto ? (
        <img
          src={photoUrl!}
          alt={`${name} profile`}
          onError={() => setImgFailed(true)}
          className="h-full w-full object-cover object-center"
        />
      ) : gender === 'Male' ? (
        <MaleAnimeSvg />
      ) : gender === 'Female' ? (
        <FemaleAnimeSvg />
      ) : (
        <NeutralBankingAvatarSvg />
      )}
    </div>
  );
}
