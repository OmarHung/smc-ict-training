const MARK_SIZE = 20;

type BrandMarkProps = {
  className?: string;
};

/**
 * 產品標誌：一段市場結構線突破前高（Break of Structure），
 * 灰色水平線是被突破的前高位置。
 */
export function BrandMark({ className }: BrandMarkProps) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      fill="none"
      height={MARK_SIZE}
      strokeLinecap="round"
      strokeLinejoin="round"
      viewBox="0 0 20 20"
      width={MARK_SIZE}
    >
      <path className="stroke-muted" d="M6.5 8.5h11" strokeWidth={1.25} />
      <path className="stroke-accent" d="M2.5 15.5l4-7 3.5 4 4.5-9 3 4" strokeWidth={1.75} />
    </svg>
  );
}
