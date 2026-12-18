import { assign, shuffle } from "./assign";
import { reply, type Message } from "./llm";
import { cards } from "./study";

const API = "/labs/gricean-nlp/api";

export default {
    async fetch(request, env): Promise<Response> {
        const url = new URL(request.url);
        const path = url.pathname;

        if (request.method === "POST" && path === `${API}/session`) {
            return startSession(env);
        }
        if (request.method === "GET" && path.startsWith(`${API}/session/`)) {
            return getSession(env, path.slice(`${API}/session/`.length));
        }
        if (request.method === "POST" && path === `${API}/message`) {
            return sendMessage(env, await request.json());
        }
        if (request.method === "POST" && path === `${API}/done`) {
            return markDone(env, await request.json());
        }
        if (request.method === "POST" && path === `${API}/rating`) {
            return saveRating(env, await request.json());
        }
        if (request.method === "POST" && path === `${API}/survey`) {
            return saveSurvey(env, await request.json());
        }

        return new Response("Not found", { status: 404 });
    },
} satisfies ExportedHandler<Env>;

function now(): string {
    return new Date().toISOString();
}

async function startSession(env: Env): Promise<Response> {
    const sessionId = crypto.randomUUID();

    const session = await env.DB.prepare(
        "INSERT INTO sessions (id, number, started_at) " +
            "SELECT ?, COALESCE(MAX(number), -1) + 1, ? FROM sessions RETURNING number",
    )
        .bind(sessionId, now())
        .first<{ number: number }>();

    const assignments = shuffle(assign(session!.number));

    await env.DB.batch(
        assignments.map((a, i) =>
            env.DB.prepare(
                "INSERT INTO conversations (session_id, position, scenario, card, condition) VALUES (?, ?, ?, ?, ?)",
            ).bind(sessionId, i + 1, a.scenario, a.card, a.condition),
        ),
    );

    return getSession(env, sessionId);
}

async function getSession(env: Env, sessionId: string): Promise<Response> {
    const [session, conversations, messages] = await env.DB.batch<any>([
        env.DB.prepare("SELECT preference IS NOT NULL AS survey_done FROM sessions WHERE id = ?").bind(sessionId),
        env.DB.prepare(
            "SELECT c.id, c.scenario, c.card, c.done_at IS NOT NULL AS done, r.id IS NOT NULL AS rated " +
                "FROM conversations c LEFT JOIN ratings r ON r.conversation_id = c.id " +
                "WHERE c.session_id = ? ORDER BY c.position",
        ).bind(sessionId),
        env.DB.prepare(
            "SELECT m.conversation_id, m.role, m.content FROM messages m " +
                "JOIN conversations c ON c.id = m.conversation_id " +
                "WHERE c.session_id = ? ORDER BY m.id",
        ).bind(sessionId),
    ]);

    if (conversations.results.length === 0) {
        return new Response("Session not found", { status: 404 });
    }

    return Response.json({
        sessionId,
        surveyDone: session.results[0]?.survey_done === 1,
        conversations: conversations.results.map((c) => ({
            id: c.id,
            card: cards[`${c.card}-${c.scenario}`],
            done: c.done === 1,
            rated: c.rated === 1,
            messages: messages.results
                .filter((m) => m.conversation_id === c.id)
                .map((m) => ({ role: m.role, content: m.content })),
        })),
    });
}

const MAX_MESSAGE_LENGTH = 2000;
const MAX_USER_MESSAGES = 10;

type MessageRequest = { sessionId: string; conversationId: number; content: string };

async function sendMessage(env: Env, body: MessageRequest): Promise<Response> {
    const sentAt = now();
    const content = body.content.trim();

    const conversation = await env.DB.prepare(
        "SELECT condition FROM conversations WHERE id = ? AND session_id = ? AND done_at IS NULL",
    )
        .bind(body.conversationId, body.sessionId)
        .first<{ condition: string }>();
    if (!conversation || !content) {
        return new Response("Conversation not found", { status: 404 });
    }

    const earlier = await env.DB.prepare("SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id")
        .bind(body.conversationId)
        .all<Message>();
    const userMessages = earlier.results.filter((m) => m.role === "user").length;
    if (content.length > MAX_MESSAGE_LENGTH || userMessages >= MAX_USER_MESSAGES) {
        return new Response("Message too long or too many messages", { status: 400 });
    }
    const history: Message[] = [...earlier.results, { role: "user", content }];

    let answer;
    try {
        answer = await reply(env, conversation.condition, history);
    } catch (error) {
        console.error(error);
        return new Response("The model could not reply", { status: 502 });
    }

    const statements = [
        env.DB.prepare(
            "INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
        ).bind(body.conversationId, content, sentAt),
        env.DB.prepare(
            "INSERT INTO messages (conversation_id, role, content, model, prompt_tokens, completion_tokens, created_at) " +
                "VALUES (?, 'assistant', ?, ?, ?, ?, ?)",
        ).bind(
            body.conversationId,
            answer.content,
            answer.model,
            answer.tokens?.prompt ?? null,
            answer.tokens?.completion ?? null,
            now(),
        ),
    ];

    if (answer.rerank) {
        const replyId =
            "(SELECT id FROM messages WHERE conversation_id = ? AND role = 'assistant' ORDER BY id DESC LIMIT 1)";
        for (const [kind, text] of Object.entries(answer.rerank.candidates)) {
            statements.push(
                env.DB.prepare(
                    `INSERT INTO candidates (message_id, kind, content, chosen) VALUES (${replyId}, ?, ?, ?)`,
                ).bind(body.conversationId, kind, text, kind === answer.rerank.chosen ? 1 : 0),
            );
        }
        for (const call of answer.rerank.judgeCalls) {
            statements.push(
                env.DB.prepare(
                    `INSERT INTO judge_calls (message_id, shown_order, answer, created_at) VALUES (${replyId}, ?, ?, ?)`,
                ).bind(body.conversationId, call.order.join(","), call.answer, call.at),
            );
        }
    }

    await env.DB.batch(statements);

    return Response.json({ reply: answer.content });
}

type DoneRequest = { sessionId: string; conversationId: number };

async function markDone(env: Env, body: DoneRequest): Promise<Response> {
    await env.DB.prepare(
        "UPDATE conversations SET done_at = COALESCE(done_at, ?) WHERE id = ? AND session_id = ?",
    )
        .bind(now(), body.conversationId, body.sessionId)
        .run();

    return Response.json({ ok: true });
}

type RatingRequest = DoneRequest & {
    quantity: number;
    missing: number;
    unneeded: number;
    extraQuestions: number;
    guessed: number;
    readAll: string;
    helpful: number;
    comment: string;
};

async function saveRating(env: Env, body: RatingRequest): Promise<Response> {
    const time = now();

    await env.DB.batch([
        env.DB.prepare(
            "INSERT INTO ratings (conversation_id, quantity, missing, unneeded, extra_questions, guessed, read_all, " +
                "helpful, comment, created_at) " +
                "SELECT id, ?, ?, ?, ?, ?, ?, ?, ?, ? FROM conversations " +
                "WHERE id = ? AND session_id = ? AND done_at IS NOT NULL " +
                "ON CONFLICT DO NOTHING",
        ).bind(
            body.quantity,
            body.missing,
            body.unneeded,
            body.extraQuestions,
            body.guessed,
            body.readAll,
            body.helpful,
            body.comment || null,
            time,
            body.conversationId,
            body.sessionId,
        ),
        env.DB.prepare(
            "UPDATE sessions SET finished_at = ? WHERE id = ? AND finished_at IS NULL AND " +
                "(SELECT COUNT(*) FROM ratings r JOIN conversations c ON c.id = r.conversation_id WHERE c.session_id = ?) = " +
                "(SELECT COUNT(*) FROM conversations WHERE session_id = ?)",
        ).bind(time, body.sessionId, body.sessionId, body.sessionId),
    ]);

    return Response.json({ ok: true });
}

type SurveyRequest = { sessionId: string; preference: string; chatbotUse: string };

async function saveSurvey(env: Env, body: SurveyRequest): Promise<Response> {
    await env.DB.prepare("UPDATE sessions SET preference = ?, chatbot_use = ? WHERE id = ? AND preference IS NULL")
        .bind(body.preference, body.chatbotUse, body.sessionId)
        .run();

    return Response.json({ ok: true });
}
