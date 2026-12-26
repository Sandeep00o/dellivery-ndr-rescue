interface BrandMarkProps {
  size?: 'sm' | 'md' | 'lg';
  inverted?: boolean;
}

export function BrandMark({ size = 'md', inverted = false }: BrandMarkProps) {
  const dims = size === 'sm' ? 'h-7 w-7' : size === 'lg' ? 'h-10 w-10' : 'h-8 w-8';
  const iconDims = size === 'sm' ? 'h-4 w-4' : size === 'lg' ? 'h-5 w-5' : 'h-4.5 w-4.5';

  return (
    <div
      className={`inline-flex shrink-0 items-center justify-center rounded-lg ${dims} ${
        inverted
          ? 'bg-indigo-500 text-white shadow-[0_0_0_1px_rgba(255,255,255,0.12)_inset]'
          : 'bg-[#0b1120] text-white shadow-xs'
      }`}
      aria-hidden="true"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        className={iconDims}
        xmlns="http://www.w3.org/2000/svg"
      >
        <path
          d="M12 2.75L20 7.25V16.75L12 21.25L4 16.75V7.25L12 2.75Z"
          stroke="currentColor"
          strokeWidth="1.75"
          strokeLinejoin="round"
        />
        <path
          d="M4.5 7.5L12 11.75L19.5 7.5"
          stroke="currentColor"
          strokeWidth="1.75"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M12 11.75V21"
          stroke="currentColor"
          strokeWidth="1.75"
          strokeLinecap="round"
        />
        <circle cx="16.5" cy="14.5" r="2.25" fill="#93c5fd" />
      </svg>
    </div>
  );
}
