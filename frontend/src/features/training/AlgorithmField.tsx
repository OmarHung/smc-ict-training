import { ChoiceChip } from "@/components/ChoiceChip";
import { Field } from "@/components/Field";
import type { AlgorithmOption } from "@/types/training";

import { describeAlgorithm } from "./trainingLabels";

const LEGEND = "演算法 algorithm";

type AlgorithmFieldProps = {
  /** 選的那一種模型可以用的演算法；還沒有選模型的種類時是空的。 */
  algorithms: readonly AlgorithmOption[];
  hasTask: boolean;
  /** 選的演算法（代碼）；還沒有選的時候是空字串。 */
  value: string;
  error?: string;
  onChange: (algorithm: string) => void;
};

/**
 * 演算法只列出選的那一種模型可以用的。後端回報不能使用的（例如套件沒有安裝）不能選，
 * 並且在下方原樣列出後端說明的原因。
 */
export function AlgorithmField({ algorithms, hasTask, value, error, onChange }: AlgorithmFieldProps) {
  if (!hasTask) {
    return (
      <Field error={error} legend={LEGEND}>
        <p className="text-muted">先選模型的種類，這裡才會列出可以用的演算法。</p>
      </Field>
    );
  }
  if (algorithms.length === 0) {
    return (
      <Field error={error} legend={LEGEND}>
        <p className="text-muted">後端沒有任何支援這種模型的演算法。</p>
      </Field>
    );
  }
  const unavailable = algorithms.filter((algorithm) => !algorithm.is_available);

  return (
    <Field error={error} legend={LEGEND}>
      <div className="flex flex-wrap gap-2">
        {algorithms.map((algorithm) => (
          <ChoiceChip
            checked={algorithm.name === value}
            disabled={!algorithm.is_available}
            key={algorithm.name}
            label={describeAlgorithm(algorithm.name)}
            name="training-algorithm"
            onChange={onChange}
            type="radio"
            value={algorithm.name}
          />
        ))}
      </div>
      {unavailable.length > 0 && (
        <ul aria-label="不能使用的演算法" className="flex flex-col gap-1 text-small text-warning">
          {unavailable.map((algorithm) => (
            <li className="break-words" key={algorithm.name}>
              {describeAlgorithm(algorithm.name)} 不能使用：
              {algorithm.unavailable_reason ?? "後端沒有說明原因"}
            </li>
          ))}
        </ul>
      )}
    </Field>
  );
}
