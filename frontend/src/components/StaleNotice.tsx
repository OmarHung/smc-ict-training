type StaleNoticeProps = {
  /** 重新整理失敗的錯誤代碼。 */
  code: string;
};

/** 重新整理失敗、畫面上是先前取得的資料時，放在區塊底部的提醒。 */
export function StaleNotice({ code }: StaleNoticeProps) {
  return (
    <p className="border-t border-rule px-card py-3 text-small text-warning" role="status">
      無法更新，顯示的是先前取得的資料 <span className="figure">({code})</span>
    </p>
  );
}
