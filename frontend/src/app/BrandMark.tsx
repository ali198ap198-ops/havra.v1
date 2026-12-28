import { useId } from "react";

// Havra's mark: an H whose bar is a wave, drawn in the mint-to-blue gradient
// on a dark tile. It has its own colours, so it is the same on a light page,
// in the dark menu, on the website (havra.se) and in public/favicon.svg.
function BrandMark({ size = 28 }: { size?: number }) {
  const id = useId();
  const paint = `url(#${id})`;
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#bdf9e2" />
          <stop offset="0.55" stopColor="#5ee6b8" />
          <stop offset="1" stopColor="#63bcff" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="30" height="30" rx="9" fill="#0c1017" stroke={paint} strokeOpacity="0.6" />
      <rect x="8" y="8" width="3.2" height="16" rx="1.6" fill={paint} />
      <rect x="20.8" y="8" width="3.2" height="16" rx="1.6" fill={paint} />
      <path d="M9.6 17.2c2.2-3 4.2-3 6.4 0s4.2 3 6.4 0" stroke={paint} strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  );
}

export default BrandMark;
