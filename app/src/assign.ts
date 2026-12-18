export type Assignment = {
    scenario: number;
    card: "vague" | "detailed";
    condition: (typeof CONDITIONS)[number];
};

const CONDITIONS = ["baseline", "gricean-prompted", "reranked", "brief-prompted"] as const;

// Every session gets all four scenarios, each with a different condition, two vague and two detailed.
// Scenario s gets condition (s - 1 + k) % 4, where k advances every two sessions, so over four values
// of k every scenario meets every condition once. Odd scenarios are vague in even sessions and detailed
// in odd ones, so each pair of sessions shows every scenario and condition with both cards, and every
// 8 sessions cover each scenario/card/condition combination exactly once.
export function assign(sessionNumber: number): Assignment[] {
    const shift = Math.floor(sessionNumber / 2) % CONDITIONS.length;
    const flipped = sessionNumber % 2 === 1;
    return [1, 2, 3, 4].map((scenario) => ({
        scenario,
        card: (scenario % 2 === 1) !== flipped ? "vague" : "detailed",
        condition: CONDITIONS[(scenario - 1 + shift) % CONDITIONS.length],
    }));
}

export function shuffle<T>(items: T[]): T[] {
    const shuffled = [...items];
    for (let i = shuffled.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
    }
    return shuffled;
}
