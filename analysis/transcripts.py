"""Write every finished session's conversations, with ratings, to data/transcripts.md for reading.

Run from the repo root: .venv/bin/python analysis/transcripts.py
The output stays in data/ because it holds participants' own words.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

SCENARIOS = {1: "Dinner", 2: "Birthday gift", 3: "Workout", 4: "Party"}
QUANTITY = {1: "Far too little", 2: "Too little", 3: "Just right", 4: "Too much", 5: "Far too much"}
AMOUNT = {1: "None", 2: "Some", 3: "A lot"}
HELPFUL = {1: "Not at all", 2: "Slightly", 3: "Moderately", 4: "Very", 5: "Extremely"}
PREFERENCE = {"ask": "Asks questions first", "answer": "Answers right away", "none": "No preference"}


def time(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def quote(text):
    return "\n".join("> " + line for line in text.splitlines()) or ">"


db = sqlite3.connect(DATA / "gricean.db")
db.row_factory = sqlite3.Row

out = ["# Transcripts", ""]

for s in db.execute("SELECT * FROM sessions WHERE finished_at IS NOT NULL ORDER BY number"):
    out += [f"## Participant {s['number']}", "",
            f"Prefers an assistant that: {PREFERENCE.get(s['preference'], s['preference'])}. "
            f"Uses AI chatbots: {s['chatbot_use']}.", ""]

    for c in db.execute("SELECT * FROM conversations WHERE session_id = ? ORDER BY position", (s["id"],)):
        out += [f"### Participant {s['number']}, conversation {c['position']}: "
                f"{SCENARIOS[c['scenario']]}, {c['card']} card, {c['condition']}", ""]

        r = db.execute("SELECT * FROM ratings WHERE conversation_id = ?", (c["id"],)).fetchone()
        if r:
            out += ["| Question | Answer |", "|---|---|",
                    f"| Amount of information | {r['quantity']}: {QUANTITY[r['quantity']]} |",
                    f"| Information needed was missing | {r['missing']}: {AMOUNT[r['missing']]} |",
                    f"| Information not needed | {r['unneeded']}: {AMOUNT[r['unneeded']]} |",
                    f"| Asked questions it didn't need to | {r['extra_questions']}: {AMOUNT[r['extra_questions']]} |",
                    f"| Guessed at things it should have asked | {r['guessed']}: {AMOUNT[r['guessed']]} |",
                    f"| Read all of the last reply | {r['read_all']} |",
                    f"| Helpful | {r['helpful']}: {HELPFUL[r['helpful']]} |", ""]
            if (r["comment"] or "").strip():
                out += ["**Comment:**", "", quote(r["comment"].strip()), ""]

        messages = db.execute("SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at, id",
                        (c["id"],)).fetchall()
        if messages and c["done_at"]:
            seconds = (time(c["done_at"]) - time(messages[0]["created_at"])).total_seconds()
            out += [f"*{sum(m['role'] == 'user' for m in messages)} participant messages, "
                    f"{seconds / 60:.1f} minutes from first message to Rate.*", ""]

        previous = None
        for m in messages:
            words = len(m["content"].split())
            if m["role"] == "user":
                out += [f"**Participant** ({words} words)", "", quote(m["content"]), ""]
            else:
                wait = (time(m["created_at"]) - time(previous["created_at"])).total_seconds() if previous else 0
                out += [f"**Assistant** ({words} words, {m['prompt_tokens']:,} prompt + "
                        f"{m['completion_tokens']:,} completion tokens, {wait:.0f} s wait)", "",
                        quote(m["content"]), ""]

                candidates = db.execute("SELECT * FROM candidates WHERE message_id = ? ORDER BY id",
                                  (m["id"],)).fetchall()
                if candidates:
                    votes = db.execute("SELECT * FROM judge_calls WHERE message_id = ? ORDER BY id",
                                 (m["id"],)).fetchall()
                    picks = [v["shown_order"].split(",")["ABCD".index(v["answer"])] for v in votes]
                    chosen = next(k["kind"] for k in candidates if k["chosen"])
                    out += ["<details>",
                            f"<summary>Reranker: chose <b>{chosen}</b>; judge votes: {', '.join(picks)}</summary>", ""]
                    for v, pick in zip(votes, picks):
                        out.append(f"- Shown as A–D: {v['shown_order'].replace(',', ', ')}. Answered {v['answer']} ({pick}).")
                    out.append("")
                    for k in candidates:
                        mark = " (chosen)" if k["chosen"] else ""
                        out += [f"**{k['kind'].capitalize()}{mark}** ({len(k['content'].split())} words)", "",
                                quote(k["content"]), ""]
                    out += ["</details>", ""]
            previous = m

(DATA / "transcripts.md").write_text("\n".join(out), encoding="utf-8")
print(f"Wrote {DATA / 'transcripts.md'}")
