import argparse
import http.client
import json
import random
import re
import threading
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FINETUNE = Path(__file__).resolve().parent
CONDITIONS = FINETUNE.parent
STUDY = CONDITIONS.parent

LOG = FINETUNE / "finetune_log.jsonl"
TRAIN = FINETUNE / "finetune_train.jsonl"
TEST = FINETUNE / "finetune_test.jsonl"

ASSISTANT_MODEL = "Qwen/Qwen3.8-27B"
PARTICIPANT_MODEL = "moonshotai/Kimi-K2.6"
MAX_ASSISTANT_TURNS = 6
HELD_OUT_FRACTION = 0.05
SEED = 0
WORKERS = 8
REQUEST_ATTEMPTS = 5

CANDIDATE_NAMES = ["question", "short", "medium", "long"]
JUDGE_LETTER = re.compile(r"\b([ABCD])\b")

def read_text(path):
    return path.read_text().strip()

def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []

def write_jsonl(path, records):
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records))

def read_env():
    pairs = (line.split("=", 1) for line in (STUDY.parent / ".env").read_text().splitlines() if "=" in line)
    return {key.strip(): value.strip().strip('"') for key, value in pairs}

SHARED_PROMPT = read_text(CONDITIONS / "shared.md")
FINETUNED_PROMPT = read_text(FINETUNE / "finetuning.md")
CANDIDATE_PROMPTS = {name: read_text(CONDITIONS / "rerank" / f"rerank-{name}.md") for name in CANDIDATE_NAMES}
JUDGE_PROMPT = read_text(CONDITIONS / "rerank" / "rerank-judge.md")
PARTICIPANT_PROMPT = read_text(FINETUNE / "simulated-user.md")
VAGUE_TEMPLATE = read_text(STUDY / "scenarios" / "vague-1.md")
DETAILED_TEMPLATE = read_text(STUDY / "scenarios" / "detailed-1.md")
TEMPLATE_QUESTION = "What should I make for dinner tonight?"
TEMPLATE_DETAILS = "\n".join(line for line in DETAILED_TEMPLATE.splitlines() if line.startswith("- "))
assert TEMPLATE_QUESTION in VAGUE_TEMPLATE and TEMPLATE_QUESTION in DETAILED_TEMPLATE and TEMPLATE_DETAILS
ENV = read_env()

def with_shared_prompt(condition_prompt):
    return f"{condition_prompt}\n\n{SHARED_PROMPT}" if condition_prompt else SHARED_PROMPT

def chat(model, messages, **options):
    body = json.dumps({"model": model, "messages": messages, "reasoning_effort": False, **options}).encode()
    request = urllib.request.Request(ENV["LLM_ENDPOINT"], data=body, headers={
        "Authorization": f"Bearer {ENV['LLM_API_KEY']}", "Content-Type": "application/json", "User-Agent": "client/1.0"})
    for attempt in range(REQUEST_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                return json.load(response)["choices"][0]["message"]["content"].strip()
        except (OSError, http.client.HTTPException):
            if attempt == REQUEST_ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)

def card_text(topic, version):
    template = VAGUE_TEMPLATE if version == "vague" else DETAILED_TEMPLATE
    details = "\n".join(f"- {detail}" for detail in topic["details"])
    return template.replace(TEMPLATE_QUESTION, topic["question"]).replace(TEMPLATE_DETAILS, details)

def participant_message(card, conversation):
    swapped = [{"role": "assistant" if m["role"] == "user" else "user", "content": m["content"]} for m in conversation]
    first = {"role": "user", "content": PARTICIPANT_PROMPT.format(card=card)}
    return chat(PARTICIPANT_MODEL, [first] + swapped, max_completion_tokens=1000)

def is_done(message):
    return re.search(r"\bDONE\b", message) is not None

def judge_pick(conversation, candidates, order):
    labels = dict(zip("ABCD", order))
    transcript = "\n\n".join(f"{m['role'].title()}: {m['content']}" for m in conversation)
    prompt = JUDGE_PROMPT.format(conversation=transcript, **{label: candidates[name] for label, name in labels.items()})
    for attempt in range(REQUEST_ATTEMPTS):
        letter = JUDGE_LETTER.search(chat(ASSISTANT_MODEL, [{"role": "user", "content": prompt}], max_completion_tokens=5))
        if letter:
            return labels[letter.group(1)]
    raise RuntimeError("the judge never answered with a letter")

def most_picked(picks):
    counts = Counter(picks)
    return sorted(name for name, count in counts.items() if count == max(counts.values()))

def rerank(conversation, rng):
    candidates = {name: chat(ASSISTANT_MODEL, [{"role": "system", "content": with_shared_prompt(prompt)}] + conversation,
                             max_completion_tokens=2000)
                  for name, prompt in CANDIDATE_PROMPTS.items()}
    shuffled = rng.sample(CANDIDATE_NAMES, len(CANDIDATE_NAMES))
    orders = [shuffled[i:] + shuffled[:i] for i in range(len(shuffled))]
    picks = [judge_pick(conversation, candidates, order) for order in orders]
    tied = most_picked(picks)
    if len(tied) > 1:
        reversed_orders = [order[::-1] for order in orders]
        orders += reversed_orders
        picks += [judge_pick(conversation, candidates, order) for order in reversed_orders]
        tied = most_picked(picks)
    return {"candidates": candidates, "judge_orders": orders, "judge_picks": picks, "judge_choice": rng.choice(tied)}

def conversation_id(topic, version):
    return f"{topic['id']}-{version}"

def simulate_conversation(topic, version):
    card = card_text(topic, version)
    rng = random.Random(conversation_id(topic, version))
    conversation, turns = [], []
    while len(turns) < MAX_ASSISTANT_TURNS:
        message = participant_message(card, conversation)
        if is_done(message):
            if not turns:
                raise RuntimeError("the participant said DONE before writing an opening")
            break
        conversation.append({"role": "user", "content": message})
        turn = rerank(conversation, rng)
        turns.append(turn)
        conversation.append({"role": "assistant", "content": turn["candidates"][turn["judge_choice"]]})
    return {"id": conversation_id(topic, version), "topic": topic["id"], "version": version,
            "card": card, "conversation": conversation, "turns": turns}

def run_missing_conversations(topics):
    finished = {record["id"] for record in read_jsonl(LOG)}
    jobs = [(topic, version) for topic in topics for version in ["vague", "detailed"]
            if conversation_id(topic, version) not in finished]
    print(f"{len(jobs)} conversations to run, {len(finished)} already finished")
    log_lock = threading.Lock()

    def run_and_log(job):
        try:
            record = simulate_conversation(*job)
        except Exception as error:
            print(f"failed {conversation_id(*job)}: {error}")
            return
        with log_lock, LOG.open("a") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"{record['id']}: {[turn['judge_choice'] for turn in record['turns']]}")

    pool = ThreadPoolExecutor(WORKERS)
    try:
        list(pool.map(run_and_log, jobs))
    finally:
        pool.shutdown(cancel_futures=True)

def write_train_and_test(held_out_topics):
    records = sorted(read_jsonl(LOG), key=lambda record: record["id"])
    system = {"role": "system", "content": with_shared_prompt(FINETUNED_PROMPT)}
    train = [{"messages": [system] + record["conversation"]}
             for record in records if record["topic"] not in held_out_topics]
    random.Random(SEED).shuffle(train)
    test = [{"id": record["id"], "should_ask": record["version"] == "vague",
             "opening": record["conversation"][0]["content"],
             "reranker_reply": record["conversation"][1]["content"]}
            for record in records if record["topic"] in held_out_topics]
    write_jsonl(TRAIN, train)
    write_jsonl(TEST, test)
    cut_off = sum(len(record["turns"]) == MAX_ASSISTANT_TURNS for record in records)
    print(f"{len(train)} training conversations, {len(test)} held-out openings, {cut_off} cut off")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, help="number of topics to run")
    limit = parser.parse_args().limit
    topics = read_jsonl(FINETUNE / "cards.jsonl")
    rng = random.Random(SEED)
    held_out_topics = {topic["id"] for topic in rng.sample(topics, round(len(topics) * HELD_OUT_FRACTION))}
    run_missing_conversations(rng.sample(topics, len(topics))[:limit])
    write_train_and_test(held_out_topics)

if __name__ == "__main__":
    main()