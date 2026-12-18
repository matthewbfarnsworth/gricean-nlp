"""Compute the study's measures, run the tests, and draw the charts.

Run from the repo root: .venv/bin/python analysis/analyze.py
Reads data/gricean.db. Writes analysis/results.md and analysis/figures/*.png, which hold only
counts, averages and test results, never participants' words.

Sections follow the questions:
  Q1 Does each strategy give the right amount of information?
  Q2 Is any improvement more than just being shorter?
  Q3 Does it ask when it should, and only then?
  Q4 Does getting the amount right cost helpfulness?
  Q5 Is it worth the cost?
  Aside: reading the whole last reply vs the Quantity rating.
  Design: balance and dropout.
"""

import itertools
import sqlite3
from datetime import datetime
from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
FIGURES = ROOT / "analysis" / "figures"
FIGURES.mkdir(exist_ok=True)

CONDITIONS = ["baseline", "brief-prompted", "gricean-prompted", "reranked"]
NAMES = {"baseline": "Baseline", "brief-prompted": "Brief", "gricean-prompted": "Gricean", "reranked": "Reranked"}
CARDS = ["vague", "detailed"]
SCENARIOS = {1: "Dinner", 2: "Birthday gift", 3: "Workout", 4: "Party"}

# Colors: one fixed hue per condition, in the reference palette's categorical order.
COLOR = {"baseline": "#257de0", "brief-prompted": "#f47230", "gricean-prompted": "#00b894", "reranked": "#f2a600"}
# Quantity, 1 to 5: blue for too little, gray for just right, red for too much.
QUANTITY_COLORS = ["#1757ac", "#84b9f3", "#c9c9c9", "#f4a3a3", "#c8312f"]
QUANTITY_LABELS = ["Far too little", "Too little", "Just right", "Too much", "Far too much"]
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT, "text.color": TEXT,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "figure.dpi": 150, "savefig.bbox": "tight",
})


def seconds(later, earlier):
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
    return (parse(later) - parse(earlier)).total_seconds()


# ---------------------------------------------------------------- load

db = sqlite3.connect(ROOT / "data" / "gricean.db")
sessions = pd.read_sql("SELECT * FROM sessions", db)
conversations = pd.read_sql("SELECT * FROM conversations", db)
ratings = pd.read_sql("SELECT * FROM ratings", db)
messages = pd.read_sql("SELECT * FROM messages ORDER BY created_at, id", db)
candidates = pd.read_sql("SELECT * FROM candidates", db)
judge = pd.read_sql("SELECT * FROM judge_calls ORDER BY id", db)

finished = sessions[sessions.finished_at.notna()]
messages["words"] = messages.content.str.split().str.len()
messages["tokens"] = messages.prompt_tokens.fillna(0) + messages.completion_tokens.fillna(0)
# Waiting time: from the participant's message to the reply that follows it.
messages["wait"] = np.nan
for _, group in messages.groupby("conversation_id"):
    rows = group.to_dict("records")
    for before, reply in zip(rows, rows[1:]):
        if reply["role"] == "assistant" and before["role"] == "user":
            messages.loc[reply["id"] == messages.id, "wait"] = seconds(reply["created_at"], before["created_at"])

assistant = messages[messages.role == "assistant"]
per_conversation = pd.DataFrame({
    "first_words": assistant.groupby("conversation_id").words.first(),
    "last_words": assistant.groupby("conversation_id").words.last(),
    "tokens": assistant.groupby("conversation_id").tokens.sum(),
    "turns": messages[messages.role == "user"].groupby("conversation_id").size(),
    "first_message_at": messages.groupby("conversation_id").created_at.first(),
})

data = (conversations.merge(finished[["id", "number", "preference", "chatbot_use"]],
                            left_on="session_id", right_on="id", suffixes=("", "_session"))
        .merge(ratings.drop(columns="id"), left_on="id", right_on="conversation_id")
        .merge(per_conversation, left_on="id", right_index=True))
data["distance"] = (data.quantity - 3).abs()
data["minutes"] = [seconds(d, f) / 60 for d, f in zip(data.done_at, data.first_message_at)]
data["participant"] = data.number

n_people = data.participant.nunique()
assert len(data) == 4 * n_people and (data.groupby("participant").condition.nunique() == 4).all()

# ---------------------------------------------------------------- helpers

out = []


def write(*lines):
    out.extend(lines)


def table(frame, digits=2):
    frame = frame.copy()
    header = "| " + " | ".join([str(frame.index.name or "")] + [str(c) for c in frame.columns]) + " |"
    lines = [header, "|" + "---|" * (len(frame.columns) + 1)]
    for index in frame.index:
        cells = [f"{v:.{digits}f}" if isinstance(v, (float, np.floating)) else str(v)
                 for v in (frame.at[index, c] for c in frame.columns)]
        lines.append("| " + " | ".join([str(index)] + cells) + " |")
    write(*lines, "")


def pvalue(p):
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def wilson(k, n, z=1.96):
    """95% interval for a proportion k/n."""
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def holm(pvalues):
    order = np.argsort(pvalues)
    adjusted, running = np.empty(len(pvalues)), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(pvalues) - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted


def compare(measure, heading, scale):
    """Friedman across the four conditions, then a Wilcoxon signed-rank test for each pair, Holm-corrected.

    Each participant contributes one conversation per condition, so the tests compare each person
    with themselves.
    """
    wide = data.pivot(index="participant", columns="condition", values=measure)[CONDITIONS]
    chi2, p = stats.friedmanchisquare(*[wide[c] for c in CONDITIONS])
    w = chi2 / (len(wide) * (len(CONDITIONS) - 1))
    write(f"### {heading}", "", scale, "")
    summary = pd.DataFrame({"Mean": wide.mean(), "Median": wide.median()}).rename(index=NAMES)
    summary.index.name = "Condition"
    table(summary)
    verdict = ("The conditions differ by more than chance would easily explain."
               if p < 0.05 else "That is not strong enough evidence that the four conditions differ.")
    write(f"A Friedman test across the four conditions gives χ²(3) = {chi2:.2f} and {pvalue(p)}, "
          f"with Kendall's W of {w:.2f}. {verdict}", "")

    pairs = list(itertools.combinations(CONDITIONS, 2))
    raw, effects, kept = [], [], []
    for a, b in pairs:
        diff = (wide[a] - wide[b]).to_numpy()
        nonzero = diff[diff != 0]
        if len(nonzero) == 0:
            raw.append(1.0); effects.append(0.0); kept.append(0)
            continue
        raw.append(stats.wilcoxon(wide[a], wide[b]).pvalue)
        ranks = stats.rankdata(np.abs(nonzero))
        effects.append((ranks[nonzero > 0].sum() - ranks[nonzero < 0].sum()) / ranks.sum())
        kept.append(len(nonzero))
    adjusted = holm(np.array(raw))
    labels = [f"{NAMES[a]} vs {NAMES[b]}" for a, b in pairs]
    rows = pd.DataFrame({
        "Mean difference": [wide[a].mean() - wide[b].mean() for a, b in pairs],
        "Effect size r": effects,
        "People who differ": kept,
        "p": [pvalue(v)[4:] if v >= 0.001 else "< 0.001" for v in raw],
        "p (Holm)": [pvalue(v)[4:] if v >= 0.001 else "< 0.001" for v in adjusted],
    }, index=labels)
    rows.index.name = "Wilcoxon pair"
    write("Each pair of conditions is compared below with a Wilcoxon signed-rank test. A positive effect "
          "size means the first condition in the pair scored higher, and the last column corrects the "
          "p-value for making six comparisons.", "")
    table(rows, digits=3)
    significant = [label for label, q in zip(labels, adjusted) if q < 0.05]
    if significant:
        write("After the correction, these pairs differ: " + "; ".join(significant) + ".", "")
    else:
        write("After the correction, no pair differs.", "")
    return wide


def mean_chart(measure, ylabel, title, filename, ylim, note=None):
    """Mean of a rating by condition, with a 95% confidence interval."""
    wide = data.pivot(index="participant", columns="condition", values=measure)[CONDITIONS]
    fig, ax = plt.subplots(figsize=(7, 3.6))
    for x, condition in enumerate(CONDITIONS):
        values = wide[condition]
        mean, half = values.mean(), stats.t.ppf(0.975, len(values) - 1) * values.std(ddof=1) / np.sqrt(len(values))
        ax.errorbar(x, mean, yerr=half, color=MUTED, capsize=4, linewidth=1, zorder=2)
        ax.scatter(x, mean, s=90, color=COLOR[condition], edgecolor="white", linewidth=2, zorder=3)
        ax.text(x + 0.12, mean, f"{mean:.2f}", va="center", fontsize=9)
    ax.set_xticks(range(len(CONDITIONS)), [NAMES[c] for c in CONDITIONS])
    ax.set_xlim(-0.5, len(CONDITIONS) - 0.5)
    ax.set_ylim(*ylim)
    ax.set_ylabel(ylabel)
    ax.grid(axis="x", visible=False)
    ax.set_title(title, loc="left", fontsize=12)
    if note:
        fig.text(0.01, -0.04, note, fontsize=8, color=MUTED)
    fig.savefig(FIGURES / filename)
    plt.close(fig)


# ---------------------------------------------------------------- write-up

write("# Results", "")

# ---- Q1
write("## Q1. Does each strategy give the right amount of information?", "",
      "The tables below give the share of conversations that participants rated too little (1 or 2), "
      "just right (3), or too much (4 or 5).", "")
counts = (data.groupby(["card", "condition"]).quantity.value_counts().unstack(fill_value=0)
          .reindex(columns=range(1, 6), fill_value=0))
for card in CARDS + ["both"]:
    frame = counts.groupby(level="condition").sum() if card == "both" else counts.loc[card]
    frame = frame.reindex(CONDITIONS)
    share = frame.div(frame.sum(axis=1), axis=0) * 100
    shown = pd.DataFrame({
        "n": frame.sum(axis=1),
        "% too little": share[[1, 2]].sum(axis=1),
        "% just right": share[3],
        "% too much": share[[4, 5]].sum(axis=1),
    }).rename(index=NAMES)
    shown.index.name = f"{card.capitalize()} cards" if card != "both" else "All cards"
    table(shown, digits=0)

compare("distance", "Distance from \"just right\"",
        "This is how far each rating was from 3, whichever way it missed, so it runs from 0 (just right) "
        "to 2 (far too little or far too much). Lower is better.")
compare("quantity", "Quantity rating",
        "This is the rating itself, from 1 (far too little) to 5 (far too much). Here 3 is best, so the "
        "test shows whether the conditions missed in different directions, not which came closest.")

fig, axes = plt.subplots(1, 2, figsize=(11, 3.6), sharey=True)
for ax, card in zip(axes, CARDS):
    frame = counts.loc[card].reindex(CONDITIONS)
    share = frame.div(frame.sum(axis=1), axis=0) * 100
    left = np.zeros(len(CONDITIONS))
    for level in range(1, 6):
        values = share[level].to_numpy()
        ax.barh(range(len(CONDITIONS)), values, left=left, color=QUANTITY_COLORS[level - 1],
                edgecolor="white", linewidth=2, height=0.62, label=QUANTITY_LABELS[level - 1])
        for y, (x0, v) in enumerate(zip(left, values)):
            if v >= 10:
                ax.text(x0 + v / 2, y, f"{v:.0f}%", ha="center", va="center", fontsize=9,
                        color="white" if level in (1, 5) else TEXT)
        left += values
    ax.set_title(f"{card.capitalize()} cards", loc="left", fontsize=12)
    ax.set_xlim(0, 100)
    ax.set_xlabel("% of conversations")
    ax.grid(axis="y", visible=False)
axes[0].set_yticks(range(len(CONDITIONS)), [NAMES[c] for c in CONDITIONS])
axes[0].invert_yaxis()
axes[1].legend(ncol=5, loc="upper center", bbox_to_anchor=(-0.05, -0.22), frameon=False, fontsize=9)
fig.suptitle("Participants' Quantity ratings by condition", x=0.02, y=1.04, ha="left", fontsize=13)
fig.savefig(FIGURES / "q1_quantity.png")
plt.close(fig)

mean_chart("distance", "Mean distance from just right", "How far each condition was from \"just right\"",
           "q1_distance.png", (0, 1.4),
           note="95% confidence intervals")


def share_chart(measures, filename, title):
    """% of conversations rated "some" or "a lot", by condition, for each card, with 95% intervals."""
    fig, axes = plt.subplots(len(measures), 2, figsize=(10, 3.1 * len(measures)), sharey=True, squeeze=False)
    for row, (measure, label) in enumerate(measures):
        for col, card in enumerate(CARDS):
            ax = axes[row][col]
            subset = data[data.card == card]
            for x, condition in enumerate(CONDITIONS):
                values = subset[subset.condition == condition][measure]
                k, n = int((values >= 2).sum()), len(values)
                low, high = wilson(k, n)
                ax.bar(x, 100 * k / n, color=COLOR[condition], width=0.62, edgecolor="white", linewidth=2)
                ax.errorbar(x, 100 * k / n, yerr=[[100 * (k / n - low)], [100 * (high - k / n)]],
                            color=MUTED, capsize=3, linewidth=1)
                ax.text(x, 100 * high + 2, f"{k}/{n}", ha="center", va="bottom", fontsize=8, color=MUTED)
            ax.set_xticks(range(len(CONDITIONS)), [NAMES[c] for c in CONDITIONS])
            ax.set_ylim(0, 110)
            ax.set_yticks(range(0, 101, 20))
            ax.grid(axis="x", visible=False)
            ax.set_title(f"{label}, {card} cards", loc="left", fontsize=11)
            if col == 0:
                ax.set_ylabel("% rated some or a lot")
    fig.suptitle(title, x=0.02, ha="left", fontsize=13)
    fig.tight_layout()
    fig.savefig(FIGURES / filename)
    plt.close(fig)


# ---- Q2
write("## Q2. Is any improvement more than just being shorter?", "",
      "The brief condition was told only to keep its reply to about 40 words. If another condition does "
      "no better than brief, its gains may come from length alone.", "")
lengths = data.groupby("condition")[["first_words", "last_words"]].median().reindex(CONDITIONS)
lengths.columns = ["Median words, first reply", "Median words, last reply"]
lengths = lengths.rename(index=NAMES)
lengths.index.name = "Condition"
table(lengths, digits=0)
compare("missing", "Information that was needed but missing",
        "Participants answered none (1), some (2), or a lot (3). Lower is better.")
compare("unneeded", "Information that wasn't needed",
        "Participants answered none (1), some (2), or a lot (3). Lower is better.")

fig, ax = plt.subplots(figsize=(7, 3.8))
rng = np.random.default_rng(581)
for x, condition in enumerate(CONDITIONS):
    values = data[data.condition == condition].last_words
    ax.scatter(x + rng.uniform(-0.18, 0.18, len(values)), values, s=22, color=COLOR[condition],
               edgecolor="white", linewidth=0.8, zorder=3)
    ax.hlines(values.median(), x - 0.3, x + 0.3, color=TEXT, linewidth=2, zorder=4)
    ax.text(x + 0.33, values.median(), f"{values.median():.0f}", va="center", fontsize=9)
ax.axhline(40, color=MUTED, linestyle="--", linewidth=1)
ax.text(3.45, 40, "40-word\nbrief target", va="center", fontsize=8, color=MUTED)
ax.set_yscale("log")
ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
ax.set_xticks(range(len(CONDITIONS)), [NAMES[c] for c in CONDITIONS])
ax.set_ylabel("Words in the last reply (log scale)")
ax.grid(axis="x", visible=False)
ax.set_title("Length of the reply participants rated", loc="left", fontsize=12)
fig.savefig(FIGURES / "q2_last_reply_length.png")
plt.close(fig)

share_chart([("missing", "Missing information"), ("unneeded", "Unneeded information")],
            "q2_missing_unneeded.png", "Too little and too much: the two halves of the maxim")

# ---- Q3
write("## Q3. Does it ask when it should, and only then?", "")
compare("guessed", "Guessing at things it should have asked",
        "Participants answered none (1), some (2), or a lot (3). Lower is better.")
compare("extra_questions", "Asking questions it didn't need to",
        "Participants answered none (1), some (2), or a lot (3). Lower is better.")
share_chart([("guessed", "Guessed when it should have asked"), ("extra_questions", "Asked unneeded questions")],
            "q3_asking.png", "Guessing too much and asking too much")

reranked_replies = (assistant.merge(conversations[["id", "card", "condition", "session_id"]],
                                    left_on="conversation_id", right_on="id", suffixes=("", "_c"))
                    .query("condition == 'reranked' and session_id in @finished.id"))
reranked_replies["turn"] = reranked_replies.groupby("conversation_id").cumcount() + 1
chosen = candidates[candidates.chosen == 1][["message_id", "kind"]]
picks = reranked_replies.merge(chosen, left_on="id", right_on="message_id")
KINDS = ["question", "short", "medium", "long"]
write("### Which candidate the reranker's judge chose", "",
      "The first table counts only the opening reply of each reranked conversation. The second counts "
      "every reranked reply.", "")
first_picks = None
for label, subset in [("First reply", picks[picks.turn == 1]), ("All replies", picks)]:
    frame = (subset.groupby("card").kind.value_counts().unstack(fill_value=0)
             .reindex(index=CARDS, columns=KINDS, fill_value=0))
    first_picks = frame if first_picks is None else first_picks
    frame.index.name = label
    table(frame)

KIND_COLORS = {"question": "#6a4ce2", "short": "#84b9f3", "medium": "#257de0", "long": "#0f4a96"}
fig, ax = plt.subplots(figsize=(8, 2.4))
for y, card in enumerate(CARDS):
    row = first_picks.loc[card]
    left = 0
    for kind in KINDS:
        v = 100 * row[kind] / row.sum()
        ax.barh(y, v, left=left, color=KIND_COLORS[kind], edgecolor="white", linewidth=2, height=0.6,
                label=kind.capitalize() if y == 0 else None)
        if row[kind]:
            ax.text(left + v / 2, y, str(row[kind]), ha="center", va="center", fontsize=9,
                    color="white" if kind != "short" else TEXT)
        left += v
ax.set_yticks(range(len(CARDS)), [f"{c.capitalize()} cards" for c in CARDS])
ax.invert_yaxis()
ax.set_xlim(0, 100)
ax.set_xlabel("% of first replies in the reranked condition")
ax.grid(axis="y", visible=False)
ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.45), frameon=False, fontsize=9)
ax.set_title("What the reranker's judge chose for its first reply", loc="left", fontsize=12)
fig.savefig(FIGURES / "q3_judge_picks.png")
plt.close(fig)

# ---- Q4
write("## Q4. Does getting the amount right cost helpfulness?", "")
compare("helpful", "Helpfulness",
        "Participants rated the assistant from not at all helpful (1) to extremely helpful (5). Higher is better.")
mean_chart("helpful", "Mean helpfulness (1 to 5)", "How helpful participants found each condition",
           "q4_helpful.png", (1, 5),
           note="95% confidence intervals")

# ---- Q5
write("## Q5. Is it worth the cost?", "",
      "Tokens include every model call behind a reply, so the reranked condition's four candidates and "
      "its judge calls are all counted. Waiting time runs from the participant's message to the reply.", "")
waits = (assistant.merge(conversations[["id", "condition"]], left_on="conversation_id", right_on="id")
         .merge(data[["id"]], left_on="conversation_id", right_on="id"))
cost = pd.DataFrame({
    "Mean tokens per conversation": data.groupby("condition").tokens.mean(),
    "Median tokens per conversation": data.groupby("condition").tokens.median(),
    "Median wait per reply (s)": waits.groupby("condition").wait.median(),
    "Mean turns": data.groupby("condition").turns.mean(),
    "Median minutes to Rate": data.groupby("condition").minutes.median(),
}).reindex(CONDITIONS)
cost["Tokens vs baseline"] = cost["Mean tokens per conversation"] / cost.loc["baseline", "Mean tokens per conversation"]
cost = cost.rename(index=NAMES)
cost.index.name = "Condition"
table(cost, digits=1)

fig, ax = plt.subplots(figsize=(7, 3.4))
means = data.groupby("condition").tokens.mean().reindex(CONDITIONS)
ax.bar(range(4), means, color=[COLOR[c] for c in CONDITIONS], width=0.62, edgecolor="white", linewidth=2)
for x, v in enumerate(means):
    ax.text(x, v, f"{v:,.0f}", ha="center", va="bottom", fontsize=9)
ax.set_xticks(range(4), [NAMES[c] for c in CONDITIONS])
ax.set_ylabel("Mean tokens per conversation")
ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("{x:,.0f}"))
ax.grid(axis="x", visible=False)
ax.set_title("Tokens used per conversation", loc="left", fontsize=12)
fig.savefig(FIGURES / "q5_tokens.png")
plt.close(fig)

votes = judge[judge.message_id.isin(picks.id)].copy()
votes["pick"] = [order.split(",")["ABCD".index(a)] for order, a in zip(votes.shown_order, votes.answer)]
per_reply = votes.groupby("message_id").pick.agg(list)
unanimous = int((per_reply.str[:4].map(lambda p: len(set(p))) == 1).sum())
extended = int((per_reply.str.len() > 4).sum())


def still_tied(p):
    top = pd.Series(p).value_counts()
    return len(p) > 4 and len(top) > 1 and top.iloc[0] == top.iloc[1]


random_breaks = int(per_reply.map(still_tied).sum())
letters = votes.answer.value_counts().reindex(list("ABCD"), fill_value=0)
chi2 = stats.chisquare(letters)
expected = len(votes) / 4
write("### How reliable the reranker's judge was", "",
      f"The reranked condition wrote {len(per_reply)} replies. For each one, the judge was asked once for "
      f"every rotation of the four candidates. It gave the same pick in all four rotations for only "
      f"{unanimous} of them. For {extended} replies the four rotations gave no clear winner, so the judge "
      f"was also asked with the four reversed orders, and {random_breaks} of those were still tied and "
      "settled at random.", "",
      f"The judge also favored some positions. Across {len(votes)} judge calls it answered "
      + ", ".join(f"{k} {v} times" for k, v in list(letters.items())[:-1])
      + f", and D {letters['D']} times. If position made no difference, each letter would come up about "
      f"{expected:.0f} times. A chi-square test against that gives χ²(3) = {chi2.statistic:.1f} and "
      f"{pvalue(chi2.pvalue)}.", "")

fig, ax = plt.subplots(figsize=(6, 3.2))
ax.bar(range(4), letters, color="#257de0", width=0.62, edgecolor="white", linewidth=2)
for x, v in enumerate(letters):
    ax.text(x, v + 2, str(v), ha="center", va="bottom", fontsize=9)
ax.axhline(expected, color=MUTED, linestyle="--", linewidth=1)
fig.text(0.01, -0.04, f"The dashed line is the count expected if position made no difference ({expected:.0f}).", fontsize=8, color=MUTED)
ax.set_ylim(0, letters.max() * 1.15)
ax.set_xticks(range(4), [f"Position {k}" for k in "ABCD"])
ax.set_ylabel("Times the judge chose it")
ax.grid(axis="x", visible=False)
ax.set_title("Which position the reranker's judge picked", loc="left", fontsize=12)
fig.savefig(FIGURES / "q5_judge_position.png")
plt.close(fig)

# ---- Aside
write("## Aside: reading the whole reply and the Quantity rating", "",
      "Participants said whether they read all of the assistant's last reply. The table shows how often "
      "they did at each Quantity rating.", "")
read = data.groupby("quantity").read_all.agg(n="size", read=lambda s: (s == "yes").sum()).reindex(range(1, 6), fill_value=0)
read["% read all"] = 100 * read.read / read.n.replace(0, np.nan)
read.index = [f"{q}: {QUANTITY_LABELS[q - 1]}" for q in read.index]
read.index.name = "Quantity rating"
table(read[["n", "% read all"]], digits=0)
by_condition = data.groupby("condition").read_all.apply(lambda s: 100 * (s == "yes").mean()).reindex(CONDITIONS)
write("By condition, participants read all of the last reply "
      + ", ".join(f"{v:.0f}% of the time with {NAMES[c]}" for c, v in list(by_condition.items())[:-1])
      + f", and {by_condition.iloc[-1]:.0f}% of the time with {NAMES[CONDITIONS[-1]]}.", "")

fig, ax = plt.subplots(figsize=(7, 3.4))
for x, (label, row) in enumerate(read.iterrows()):
    if row.n:
        ax.bar(x, row["% read all"], color=QUANTITY_COLORS[x], width=0.62, edgecolor="white", linewidth=2)
        ax.text(x, row["% read all"] + 2, f"{row.read:.0f}/{row.n:.0f}", ha="center", fontsize=9)
ax.set_xticks(range(5), QUANTITY_LABELS)
ax.set_ylim(0, 110)
ax.set_ylabel("% who read all of the last reply")
ax.grid(axis="x", visible=False)
ax.set_title("Did participants finish reading the reply they rated?", loc="left", fontsize=12)
fig.savefig(FIGURES / "aside_read_all.png")
plt.close(fig)

# ---- Design
write("## Design: balance and dropout", "",
      "The first table counts conversations by condition and card, and the second by condition and scenario.", "")
balance = data.groupby(["condition", "card"]).size().unstack().reindex(CONDITIONS).rename(index=NAMES)
balance.index.name = "Condition"
table(balance)
scenario = data.groupby(["condition", "scenario"]).size().unstack().reindex(CONDITIONS).rename(index=NAMES, columns=SCENARIOS)
scenario.index.name = "Condition"
table(scenario)

unfinished = sessions[sessions.finished_at.isna()]
started = messages.merge(conversations[["id", "session_id"]], left_on="conversation_id", right_on="id").session_id.unique()
rated = ratings.merge(conversations[["id", "session_id", "position", "condition"]], left_on="conversation_id", right_on="id")
stopped_on = []
for sid in unfinished.id[unfinished.id.isin(started)]:
    done_positions = set(rated[rated.session_id == sid].position)
    convs = conversations[(conversations.session_id == sid) & ~conversations.position.isin(done_positions)]
    stopped_on.append(convs.sort_values("position").iloc[0].condition)
quit_with = [f"{stopped_on.count(c)} with {NAMES[c]}" for c in CONDITIONS if stopped_on.count(c)]
pref = finished.preference.value_counts()
use = finished.chatbot_use.value_counts()
write(f"Of the {len(sessions)} sessions that started, {len(finished)} were finished. "
      f"Of the {len(unfinished)} unfinished sessions, {len(unfinished) - len(stopped_on)} never sent a "
      f"message and {len(stopped_on)} stopped partway through a conversation "
      f"({', '.join(quit_with)}).", "",
      f"Asked what they prefer, {pref.get('ask', 0)} participants wanted an assistant that asks questions "
      f"first, {pref.get('answer', 0)} wanted one that answers right away, and {pref.get('none', 0)} had no "
      f"preference. As for how often they use AI chatbots, {use.get('daily', 0)} said daily, {use.get('weekly', 0)} weekly, "
      f"{use.get('monthly', 0)} monthly, and {use.get('rarely', 0)} rarely or never.", "")

(ROOT / "analysis" / "results.md").write_text("\n".join(out), encoding="utf-8")
print(f"Wrote analysis/results.md and {len(list(FIGURES.glob('*.png')))} charts in analysis/figures/")
