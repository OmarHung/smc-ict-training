import { useCallback, useState, type RefCallback } from "react";

/** 瀏覽器縮放時捲動位置會有小數，差不到這個距離就當作已經到底。 */
const TOLERANCE_PX = 2;

interface MoreRight {
  /** 放在可以水平捲動的元素上。 */
  ref: RefCallback<HTMLElement>;
  /** 右邊還有沒看到的內容。 */
  hasMore: boolean;
}

/** 水平捲動的區域右邊還有沒有內容；捲動、視窗或內容的寬度改變時重新判斷。 */
export function useHasMoreRight(): MoreRight {
  const [hasMore, setHasMore] = useState(false);

  const ref = useCallback((element: HTMLElement | null) => {
    if (element === null) {
      return;
    }
    const measure = () => {
      const hidden = element.scrollWidth - element.clientWidth - element.scrollLeft;
      setHasMore(hidden > TOLERANCE_PX);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    if (element.firstElementChild !== null) {
      observer.observe(element.firstElementChild);
    }
    element.addEventListener("scroll", measure, { passive: true });
    measure();
    return () => {
      observer.disconnect();
      element.removeEventListener("scroll", measure);
    };
  }, []);

  return { ref, hasMore };
}
