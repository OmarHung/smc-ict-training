import type { Fact } from "@/components/FactList";
import { formatScore } from "@/features/backtesting/backtestFormat";
import { EMPTY_VALUE, formatCount } from "@/lib/format";
import type { PaperModel, PaperStrategy } from "@/types/paperTrading";

/** 使用中的策略與模型整理成清單。這裡只把後端的值整理成文字，不評價策略或模型的好壞。 */

/** 策略版本：名稱、第幾版、設定的雜湊，以及各模組的版本。 */
export function listStrategyFacts(strategy: PaperStrategy): Fact[] {
  return [
    { label: "策略名稱 Active Strategy", value: strategy.name },
    { label: "版本 version", value: formatCount(strategy.version) },
    { label: "設定指紋 fingerprint", value: strategy.fingerprint },
    { label: "策略版本編號 version_id", value: strategy.version_id },
    { label: "規則引擎 rule_version", value: strategy.rule_version },
    { label: "Setup 引擎 setup_version", value: strategy.setup_version },
    { label: "特徵 feature_version", value: strategy.feature_version },
    { label: "撮合引擎 engine_version", value: strategy.engine_version },
  ];
}

/** 過濾 Setup 的模型：是哪一個、門檻多少、有沒有通過啟用門檻。 */
export function listModelFacts(model: PaperModel, threshold: number | null): Fact[] {
  return [
    { label: "模型名稱 Active Model", value: model.name },
    { label: "模型版本", value: formatCount(model.version) },
    { label: "任務 task", value: model.task },
    { label: "演算法 algorithm", value: model.algorithm },
    { label: "分數門檻 threshold", value: formatScore(threshold) },
    { label: "啟用門檻 passed_gates", value: model.passed_gates ? "通過" : "沒有通過" },
    { label: "模型編號", value: model.id },
  ];
}

/** 策略有指定模型、後端卻沒有回報模型的內容時，只能列出編號與門檻。 */
export function listUnknownModelFacts(strategy: PaperStrategy): Fact[] {
  return [
    { label: "模型編號 model_id", value: strategy.model_id ?? EMPTY_VALUE },
    { label: "分數門檻 threshold", value: formatScore(strategy.threshold) },
  ];
}
