import vague1 from "../../study/scenarios/vague-1.md";
import vague2 from "../../study/scenarios/vague-2.md";
import vague3 from "../../study/scenarios/vague-3.md";
import vague4 from "../../study/scenarios/vague-4.md";
import detailed1 from "../../study/scenarios/detailed-1.md";
import detailed2 from "../../study/scenarios/detailed-2.md";
import detailed3 from "../../study/scenarios/detailed-3.md";
import detailed4 from "../../study/scenarios/detailed-4.md";
import shared from "../../study/conditions/shared.md";
import griceanPrompted from "../../study/conditions/gricean-prompted.md";
import briefPrompted from "../../study/conditions/brief-prompted.md";
import rerankQuestion from "../../study/conditions/rerank/rerank-question.md";
import rerankShort from "../../study/conditions/rerank/rerank-short.md";
import rerankMedium from "../../study/conditions/rerank/rerank-medium.md";
import rerankLong from "../../study/conditions/rerank/rerank-long.md";
import rerankJudge from "../../study/conditions/rerank/rerank-judge.md";

function withShared(conditionPrompt: string): string {
    return conditionPrompt.trim() ? `${conditionPrompt.trim()}\n\n${shared.trim()}` : shared.trim();
}

export const systemPrompts: Record<string, string> = {
    baseline: withShared(""),
    "gricean-prompted": withShared(griceanPrompted),
    "brief-prompted": withShared(briefPrompted),
};

export const candidatePrompts: Record<string, string> = {
    question: withShared(rerankQuestion),
    short: withShared(rerankShort),
    medium: withShared(rerankMedium),
    long: withShared(rerankLong),
};

export const judgePrompt = rerankJudge.trim();

export const cards: Record<string, string> = {
    "vague-1": vague1,
    "vague-2": vague2,
    "vague-3": vague3,
    "vague-4": vague4,
    "detailed-1": detailed1,
    "detailed-2": detailed2,
    "detailed-3": detailed3,
    "detailed-4": detailed4,
};
