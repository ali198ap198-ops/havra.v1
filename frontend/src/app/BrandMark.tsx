// Havra's mark: an H whose bar is a level line. The bar has the accent
// colour, the posts the colour of the text around it.
function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <path d="M8 5v22M24 5v22" stroke="currentColor" strokeWidth="5" />
      <path className="brand-mark-bar" d="M8 18.5c3-4 5.3-4 8 0s5 4 8 0" stroke="currentColor" strokeWidth="4" />
    </svg>
  );
}

export default BrandMark;
