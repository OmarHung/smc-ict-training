import type { MouseEvent, ReactNode } from "react";

type LinkStubProps = {
  href: string;
  onClick?: () => void;
  className?: string;
  "aria-current"?: "page";
  children: ReactNode;
};

/**
 * next/link 的測試替身：一般的 <a>。
 * 點擊時與 client-side 導覽一樣不做整頁載入，測試環境也就不會真的發出請求。
 *
 * 用法：`vi.mock("next/link", () => import("@/test/LinkStub"))`
 */
export default function LinkStub({ href, onClick, children, ...rest }: LinkStubProps) {
  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    onClick?.();
  };

  return (
    <a href={href} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}
