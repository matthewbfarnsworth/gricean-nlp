import { shuffle } from "./assign";
import { candidatePrompts, judgePrompt, systemPrompts } from "./study";

export type Message = { role: "user" | "assistant"; content: string };

export type JudgeCall = { order: string[]; answer: string; at: string };

// Tokens summed over every model call behind one reply. Null if any call came back without a count.
export type Tokens = { prompt: number; completion: number } | null;

function addTokens(a: Tokens, b: Tokens): Tokens {
    return a && b ? { prompt: a.prompt + b.prompt, completion: a.completion + b.completion } : null;
}

export type Reply = {
    content: string;
    model: string;
    tokens: Tokens;
    rerank?: { candidates: Record<string, string>; chosen: string; judgeCalls: JudgeCall[] };
};

const ATTEMPTS = 3;
const LABELS = ["A", "B", "C", "D"];
const CANDIDATE_NAMES = ["question", "short", "medium", "long"];

type ChatResult = { text: string; tokens: Tokens };

async function chat(env: Env, model: string, messages: object[], options: object = {}): Promise<ChatResult> {
    for (let attempt = 1; ; attempt++) {
        try {
            const response = await fetch(env.LLM_ENDPOINT, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    Authorization: `Bearer ${env.LLM_API_KEY}`,
                },
                body: JSON.stringify({
                    model,
                    messages,
                    max_tokens: 2000,
                    chat_template_kwargs: { enable_thinking: false },
                    reasoning_effort: false,
                    ...options,
                }),
            });
            if (!response.ok) {
                throw new Error(`Model call failed with status ${response.status}: ${await response.text()}`);
            }
            const data = await response.json<{
                choices: { message: { content: string } }[];
                usage?: { prompt_tokens?: number; completion_tokens?: number };
            }>();
            const prompt = data.usage?.prompt_tokens;
            const completion = data.usage?.completion_tokens;
            return {
                text: data.choices[0].message.content.trim(),
                tokens: prompt !== undefined && completion !== undefined ? { prompt, completion } : null,
            };
        } catch (error) {
            if (attempt === ATTEMPTS) throw error;
            await new Promise((resolve) => setTimeout(resolve, 1000 * attempt));
        }
    }
}

export async function reply(env: Env, condition: string, history: Message[]): Promise<Reply> {
    if (condition === "reranked") {
        return rerank(env, history);
    }

    const messages = [{ role: "system", content: systemPrompts[condition] }, ...history];
    const { text, tokens } = await chat(env, env.MODEL_BASE, messages);
    return { content: text, model: env.MODEL_BASE, tokens };
}

async function rerank(env: Env, history: Message[]): Promise<Reply> {
    const model = env.MODEL_BASE;

    const results = await Promise.all(
        CANDIDATE_NAMES.map((name) =>
            chat(env, model, [{ role: "system", content: candidatePrompts[name] }, ...history]),
        ),
    );
    const candidates = Object.fromEntries(CANDIDATE_NAMES.map((name, i) => [name, results[i].text]));
    let tokens: Tokens = results.map((r) => r.tokens).reduce(addTokens);

    const shuffled = shuffle(CANDIDATE_NAMES);
    const rotations = shuffled.map((_, i) => [...shuffled.slice(i), ...shuffled.slice(0, i)]);
    const judged = await Promise.all(rotations.map((order) => judge(env, history, candidates, order)));
    const judgeCalls = judged.map((j) => j.call);
    tokens = judged.map((j) => j.tokens).reduce(addTokens, tokens);

    let tied = mostPicked(judgeCalls);
    if (tied.length > 1) {
        const reversed = rotations.map((order) => [...order].reverse());
        const rejudged = await Promise.all(reversed.map((order) => judge(env, history, candidates, order)));
        judgeCalls.push(...rejudged.map((j) => j.call));
        tokens = rejudged.map((j) => j.tokens).reduce(addTokens, tokens);
        tied = mostPicked(judgeCalls);
    }

    const chosen = tied[Math.floor(Math.random() * tied.length)];
    return { content: candidates[chosen], model, tokens, rerank: { candidates, chosen, judgeCalls } };
}

async function judge(
    env: Env,
    history: Message[],
    candidates: Record<string, string>,
    order: string[],
): Promise<{ call: JudgeCall; tokens: Tokens }> {
    const conversation = history
        .map((m) => `${m.role === "user" ? "User" : "Assistant"}: ${m.content}`)
        .join("\n\n");
    const fill: Record<string, string> = { conversation };
    order.forEach((name, i) => (fill[LABELS[i]] = candidates[name]));
    const prompt = judgePrompt.replace(/\{(conversation|A|B|C|D)\}/g, (_, key: string) => fill[key]);

    // Every attempt is counted, including ones whose answer had no letter and had to be asked again.
    let tokens: Tokens = { prompt: 0, completion: 0 };
    for (let attempt = 1; ; attempt++) {
        const result = await chat(env, env.MODEL_BASE, [{ role: "user", content: prompt }], { max_tokens: 5 });
        tokens = addTokens(tokens, result.tokens);
        const text = result.text;
        const letter = text.match(/\b([ABCD])\b/);
        if (letter) return { call: { order, answer: letter[1], at: new Date().toISOString() }, tokens };
        if (attempt === ATTEMPTS) throw new Error(`The judge answered "${text}" instead of a letter`);
    }
}

function mostPicked(calls: JudgeCall[]): string[] {
    const counts: Record<string, number> = {};
    for (const call of calls) {
        const name = call.order[LABELS.indexOf(call.answer)];
        counts[name] = (counts[name] ?? 0) + 1;
    }
    const most = Math.max(...Object.values(counts));
    return Object.keys(counts)
        .filter((name) => counts[name] === most)
        .sort();
}
