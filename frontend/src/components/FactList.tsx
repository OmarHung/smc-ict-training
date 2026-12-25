import { DETAIL_GRID, DetailItem } from "./DetailList";

/** 清單裡的一項：名稱與已經格式化好的值。 */
export interface Fact {
  label: string;
  value: string;
}

type FactListProps = {
  facts: readonly Fact[];
};

/** 「名稱：值」的清單。值是已經格式化好的文字，原樣顯示。 */
export function FactList({ facts }: FactListProps) {
  return (
    <dl className={DETAIL_GRID}>
      {facts.map((fact) => (
        <DetailItem key={fact.label} label={fact.label}>
          <span className="figure break-words">{fact.value}</span>
        </DetailItem>
      ))}
    </dl>
  );
}
