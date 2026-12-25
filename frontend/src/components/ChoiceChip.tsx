type ChoiceChipProps = {
  /** `checkbox` 可以複選，`radio` 在同一個 `name` 裡只能選一個。 */
  type: "checkbox" | "radio";
  name: string;
  value: string;
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (value: string) => void;
};

/**
 * 以原生 checkbox / radio 為基礎的選項：鍵盤操作與表單語意都由瀏覽器處理。
 * 選取狀態用全站一致的標記表達：文字變亮，外框換成 1px 的 accent 線。
 */
export function ChoiceChip({
  type,
  name,
  value,
  label,
  checked,
  disabled = false,
  onChange,
}: ChoiceChipProps) {
  return (
    <label className="group inline-flex cursor-pointer has-disabled:cursor-not-allowed">
      <input
        checked={checked}
        className="peer sr-only"
        disabled={disabled}
        name={name}
        onChange={() => onChange(value)}
        type={type}
        value={value}
      />
      <span className="figure inline-flex h-control items-center rounded-chip border border-control px-3 whitespace-nowrap text-secondary transition-colors peer-checked:border-accent peer-checked:bg-raised peer-checked:text-ink peer-enabled:group-hover:text-ink peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent peer-disabled:border-border peer-disabled:text-muted">
        {label}
      </span>
    </label>
  );
}
