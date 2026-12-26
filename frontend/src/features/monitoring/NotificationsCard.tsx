"use client";

import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { StatusBadge } from "@/components/StatusBadge";
import { SubmitError } from "@/components/SubmitError";
import { useTestNotification } from "@/hooks/useMonitoring";
import { toApiError } from "@/services/apiError";

function TestButton() {
  const mutation = useTestNotification();

  return (
    <>
      <Button disabled={mutation.isPending} onClick={() => mutation.mutate()}>
        {mutation.isPending ? "送出中…" : "送出測試通知"}
      </Button>
      {mutation.isSuccess && (
        <p className="text-secondary" role="status">
          已送出，請到 Slack 或 Discord 確認有沒有收到。
        </p>
      )}
      {mutation.error !== null && (
        <SubmitError error={toApiError(mutation.error)} title="測試通知沒有送出" />
      )}
    </>
  );
}

/** 主動通知有沒有設定。網址是機密，只在伺服器端，這裡不顯示。 */
export function NotificationsCard({ isEnabled }: { isEnabled: boolean }) {
  return (
    <Card
      aside={
        <StatusBadge
          label={isEnabled ? "已設定" : "沒有設定"}
          tone={isEnabled ? "neutral" : "muted"}
        />
      }
      title="主動通知"
    >
      <div className="flex flex-col items-start gap-3 px-card pb-card text-secondary">
        {isEnabled ? (
          <>
            <p>有新的警示、以及警示恢復時，會送到你的 Slack 或 Discord。</p>
            <TestButton />
          </>
        ) : (
          <p>
            目前只有打開網頁才看得到警示。想收到通知，請在 <code className="figure">.env</code> 填入{" "}
            <code className="figure">ALERT_WEBHOOK_URL</code>（Slack 或 Discord 的 webhook
            網址），再重新啟動服務。
          </p>
        )}
      </div>
    </Card>
  );
}
