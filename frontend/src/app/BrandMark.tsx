// Havra's mark: an H that is a storage shelf with parcels on it, under a thin
// wave. The parcels are toned down so that the H is what one sees first. It
// has its own colours and tile, so it is the same on a light page, in the dark
// menu, on the website (havra.se) and in public/icons. public/favicon.svg is a
// simpler drawing, for the 16 pixels of a browser tab.
function BrandMark({ size = 32 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="12" fill="#17212b" />
      <g opacity="0.72">
        <path d="M20 17.75C24.56 15.75 27.92 15.75 32 17.75S39.44 19.75 44 17.75" fill="none" stroke="#7cc8ff" strokeWidth="1.1" />
        <rect x="22.7" y="21.6" width="5.6" height="8.4" rx="0.6" fill="#7cc8ff" />
        <path d="M22.7 23.50V22.20a.6 .6 0 0 1 .6-.6h4.40a.6 .6 0 0 1 .6 .6V23.50z" fill="#5aaeea" />
        <rect x="24.75" y="21.6" width="1.5" height="4.20" fill="#e9f6ff" />
        <rect x="29.2" y="24.4" width="6.6" height="5.6" rx="0.6" fill="#ffffff" />
        <path d="M29.2 26.30V25.00a.6 .6 0 0 1 .6-.6h5.40a.6 .6 0 0 1 .6 .6V26.30z" fill="#c3ced6" />
        <rect x="31.75" y="24.4" width="1.5" height="3.08" fill="#35cf98" />
        <rect x="36.7" y="22.6" width="4.6" height="7.4" rx="0.6" fill="#5eeab5" />
        <path d="M36.7 24.50V23.20a.6 .6 0 0 1 .6-.6h3.40a.6 .6 0 0 1 .6 .6V24.50z" fill="#38c892" />
        <rect x="38.25" y="22.6" width="1.5" height="4.07" fill="#e6fff5" />
      </g>
      <path fill="#fff" d="M21 31h22v7.5H21z" />
      <path fill="#b4c0c9" d="M21 36.9h22v1.6H21z" />
      <rect x="15" y="9.5" width="7" height="46" rx="2.2" fill="#fff" />
      <path fill="#b4c0c9" d="M20.1 9.5a1.9 2.2 0 0 1 1.9 2.2v41.6a1.9 2.2 0 0 1-1.9 2.2z" />
      <rect x="42" y="9.5" width="7" height="46" rx="2.2" fill="#fff" />
      <path fill="#b4c0c9" d="M47.1 9.5a1.9 2.2 0 0 1 1.9 2.2v41.6a1.9 2.2 0 0 1-1.9 2.2z" />
    </svg>
  );
}

export default BrandMark;
