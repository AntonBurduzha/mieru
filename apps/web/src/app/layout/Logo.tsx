import { Link } from '@tanstack/react-router';

/** The viewfinder mark: four corner brackets in the text colour around the amber dot. */
export function LogoMark({ className }: { className: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={className}>
      <path
        d="M3 8V3h5M16 3h5v5M21 16v5h-5M8 21H3v-5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
      />
      <circle cx="12" cy="12" r="3.6" className="fill-primary" />
    </svg>
  );
}

/** The mark beside the wordmark; `large` is the size above the auth forms. */
export function Logo({ large = false }: { large?: boolean }) {
  return (
    <Link
      to="/"
      aria-label="Mieru"
      className="inline-flex items-center gap-2 rounded-md text-foreground"
    >
      <LogoMark className={large ? 'size-7' : 'size-5'} />
      <span
        className={`font-mono font-semibold tracking-[-0.02em] ${large ? 'text-[19px]' : 'text-[15px]'}`}
      >
        mieru
      </span>
    </Link>
  );
}
