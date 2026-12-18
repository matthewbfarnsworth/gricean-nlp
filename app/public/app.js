const API = "/labs/gricean-nlp/api";
const STORAGE_KEY = "gricean-nlp-session";
const screens = ["intro", "conversation", "rating", "survey", "thanks"];

let sessionId = null;
let conversations = [];
let surveyDone = false;
let current = 0;

function show(id) {
    for (const screen of screens) {
        document.getElementById(screen).hidden = screen !== id;
    }
    window.scrollTo(0, 0);
}

async function post(path, body) {
    const response = await fetch(API + path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
    });
    if (!response.ok) {
        alert("Something went wrong. Please try again.");
        throw new Error(`${path} failed with status ${response.status}`);
    }
    return response.json();
}

function addMessage(role, text) {
    const message = document.createElement("p");
    message.className = role;
    message.textContent = text;
    document.getElementById("messages").append(message);
    return message;
}

function loadSession(data) {
    sessionId = data.sessionId;
    conversations = data.conversations;
    surveyDone = data.surveyDone;
    localStorage.setItem(STORAGE_KEY, sessionId);
}

function resume() {
    current = conversations.findIndex((c) => !c.rated);
    if (current === -1) {
        show(surveyDone ? "thanks" : "survey");
    } else if (conversations[current].done) {
        startConversation();
        showRating();
    } else {
        startConversation();
    }
}

function startConversation() {
    const conversation = conversations[current];
    document.getElementById("progress").textContent = `Conversation ${current + 1} of ${conversations.length}`;
    document.getElementById("card").textContent = conversation.card;
    document.getElementById("messages").replaceChildren();
    for (const message of conversation.messages) {
        addMessage(message.role, message.content);
    }
    document.getElementById("done").disabled = !conversation.messages.some((m) => m.role === "assistant");
    updateMessageLimit();
    show("conversation");
}

const MAX_USER_MESSAGES = 10;

function updateMessageLimit() {
    const input = document.getElementById("input");
    const sent = conversations[current].messages.filter((m) => m.role === "user").length;
    const reached = sent >= MAX_USER_MESSAGES;
    input.disabled = reached;
    document.querySelector("#send-form button").disabled = reached;
    input.placeholder = reached ? "You've reached the message limit. Please click Rate." : "Type your message";
}

function showRating() {
    document.getElementById("transcript").innerHTML = document.getElementById("messages").innerHTML;
    document.getElementById("rating-form").reset();
    show("rating");
}

const slides = document.querySelectorAll(".slide");
const backButton = document.getElementById("intro-back");
const nextButton = document.getElementById("intro-next");
let slide = 0;

function showSlide(number) {
    slides[slide].hidden = true;
    slide = number;
    slides[slide].hidden = false;
    backButton.hidden = slide === 0;
    nextButton.textContent = slide === slides.length - 1 ? "Continue" : "Next";
}

backButton.addEventListener("click", () => showSlide(slide - 1));

nextButton.addEventListener("click", async () => {
    if (slide < slides.length - 1) {
        showSlide(slide + 1);
        return;
    }
    nextButton.disabled = true;
    try {
        loadSession(await post("/session", {}));
        current = 0;
        startConversation();
    } finally {
        nextButton.disabled = false;
    }
});

document.getElementById("send-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = document.getElementById("input");
    const sendButton = event.target.querySelector("button");
    const text = input.value.trim();
    if (!text) return;

    const conversation = conversations[current];
    input.value = "";
    const userMessage = addMessage("user", text);
    const thinking = addMessage("assistant thinking", "…");
    sendButton.disabled = true;
    document.getElementById("done").disabled = true;

    try {
        const { reply } = await post("/message", { sessionId, conversationId: conversation.id, content: text });
        thinking.remove();
        addMessage("assistant", reply);
        conversation.messages.push({ role: "user", content: text }, { role: "assistant", content: reply });
    } catch {
        thinking.remove();
        userMessage.remove();
        input.value = text;
    } finally {
        sendButton.disabled = false;
        document.getElementById("done").disabled = !conversation.messages.some((m) => m.role === "assistant");
        updateMessageLimit();
    }
});

document.getElementById("done").addEventListener("click", async () => {
    const doneButton = document.getElementById("done");
    doneButton.disabled = true;
    try {
        await post("/done", { sessionId, conversationId: conversations[current].id });
        conversations[current].done = true;
        showRating();
    } catch {
        doneButton.disabled = false;
    }
});

document.getElementById("rating-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const submitButton = form.querySelector("button[type=submit]");
    submitButton.disabled = true;
    try {
        await post("/rating", {
            sessionId,
            conversationId: conversations[current].id,
            quantity: Number(form.elements.quantity.value),
            missing: Number(form.elements.missing.value),
            unneeded: Number(form.elements.unneeded.value),
            extraQuestions: Number(form.elements.extra_questions.value),
            guessed: Number(form.elements.guessed.value),
            readAll: form.elements.read_all.value,
            helpful: Number(form.elements.helpful.value),
            comment: form.elements.comment.value.trim(),
        });
        conversations[current].rated = true;
        current += 1;
        if (current < conversations.length) {
            startConversation();
        } else {
            show("survey");
        }
    } finally {
        submitButton.disabled = false;
    }
});

document.getElementById("survey-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const submitButton = form.querySelector("button[type=submit]");
    submitButton.disabled = true;
    try {
        await post("/survey", {
            sessionId,
            preference: form.elements.preference.value,
            chatbotUse: form.elements.chatbot_use.value,
        });
        surveyDone = true;
        show("thanks");
    } finally {
        submitButton.disabled = false;
    }
});

async function start() {
    if (new URLSearchParams(location.search).has("reset")) {
        localStorage.removeItem(STORAGE_KEY);
        history.replaceState(null, "", location.pathname);
    }

    const savedId = localStorage.getItem(STORAGE_KEY);
    if (!savedId) return;

    const response = await fetch(`${API}/session/${savedId}`);
    if (response.ok) {
        loadSession(await response.json());
        resume();
    } else {
        localStorage.removeItem(STORAGE_KEY);
    }
}

start();
