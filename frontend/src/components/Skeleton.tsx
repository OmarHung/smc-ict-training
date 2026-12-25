type SkeletonProps = {
  /** 用寬高 utility 指定尺寸，讓它與之後出現的內容一樣大，避免版面跳動。 */
  className?: string;
};

/** 載入中的佔位色塊：純色、不閃爍。 */
export function Skeleton({ className = "" }: SkeletonProps) {
  return <span aria-hidden="true" className={`block rounded-chip bg-raised ${className}`} />;
}
