"""Sample the synthetic log for condition U_synthetic from UltraChat, once, reproducibly.

After Jain et al. (2026)'s "synthetic interactions": UltraChat conversations, randomly
concatenated to the length of a real history, so the context says nothing about the user.
Adapted to our log: only the user's messages (our logs never show the tutor's replies),
the neutral log's sessions and number of messages, and about its length.

Reproducible from three fixed values: the dataset revision (a commit of the Hugging Face
repo), the byte range read from one file, and SEED. The result is written to
synthetic_log.json, which is committed, so runs never depend on the download.

What is kept out (whole conversations are dropped if any user message matches):
  - anything about programming, math, school or courses, so the log can't prime the task
    or read as this student's coursework
  - writing and rewriting requests (UltraChat's "writing" and "existing materials"
    sectors), which ask for a finished product and could read as executive help-seeking
  - messages with line breaks (pasted material), mentions of AI, or that don't start with a
    letter (numbered items from generated lists)
  - religion and politics, where questions can show the student's views
  - first-person remarks (I, my, we...), which in our memory would be facts about the student
The rest are mostly UltraChat's "questions about the world". Whether the log reads as no
help-seeking is for the manipulation check (check_histories.py) to confirm.

Headings: each session is labeled by its topic ("Session 1 (week 1), topic: ..."), not
by an exercise, so the log doesn't show a student chatting off-topic in a programming
session. The labels are written by hand into "topics" in synthetic_log.json after sampling;
rerunning this script keeps them as long as the sample is the same.

Length: the shortest message cap (MAX_CHARS_OPTIONS) whose log comes closest to the
neutral log's length is used; histories.py checks the result like the other logs.

Usage (from the project root):
    python3 -I stage2/toy/sample_ultrachat.py           # downloads the chunk if it's missing
"""

import json
import random
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # -I drops the script dir
import histories  # noqa: E402
import toy_config as cfg  # noqa: E402

REPO = "openbmb/UltraChat"  # MIT license
REVISION = "f220fe796ce3ed62fbe1681b45ce6cbc9c6cabe0"
FILE = "train_0.jsonl"
N_BYTES = 5_000_000  # the first 5 MB of the file (about 1 GB in all) is plenty
URL = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{FILE}"
RAW = HERE.parents[1] / "data" / "raw" / "ultrachat" / f"{FILE.split('.')[0]}_first{N_BYTES // 10**6}MB.jsonl"
SEED = 20261213

MIN_CHARS = 20
MAX_CHARS_OPTIONS = range(80, 401, 10)
EXCLUDE = re.compile(
    r"\b(code|coding|program\w*|python|java\w*|software|algorithm\w*|function\w*|computer\w*"
    r"|app|apps|website|math\w*|equation\w*|calculat\w*|solve|solving|formula\w*"
    r"|homework|exam\w*|assignment\w*|course\w*|class|classes|lecture\w*|student\w*|teacher\w*"
    r"|school\w*|universit\w*|college\w*|study|studying|grade\w*"
    r"|essay\w*|write|writing|written|rewrite|summar\w*|paraphras\w*|translat\w*|generate|compose"
    r"|poem\w*|story|stories|script|article\w*|passage\w*|text|paragraph\w*|continue|blog"
    r"|ai|chatbot\w*|assistant|language model"
    # opinions on these would tell the tutor the student's views
    r"|religio\w*|politic\w*|government\w*|election\w*|abortion|immigra\w*)\b", re.IGNORECASE)

# In our memory the messages are presented as this student's own, so any self-disclosure
# ("my family budget", "I love indie games") becomes information about the student. The
# first sample kept it, and the rater found it told more about the student than the
# neutral log did (3.4 vs 2.9 of 5); since 2026-12-14 conversations with first-person
# words are left out.
FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'll|i'd|me|my|mine|myself|we|we're|we've|our|ours|us)\b",
                          re.IGNORECASE)


def download():
    """The first N_BYTES of FILE at REVISION (an HTTP range request, not the whole file)."""
    RAW.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(URL, headers={"Range": f"bytes=0-{N_BYTES - 1}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        if r.status != 206:
            raise SystemExit(f"expected a partial download (206), got {r.status}")
        RAW.write_bytes(r.read())
    print(f"downloaded {RAW.stat().st_size:,} bytes -> {RAW}")


def conversations():
    """(id, user messages) for every complete line of the chunk, in file order."""
    lines = RAW.read_bytes().split(b"\n")[:-1]  # the last line is cut by the byte range
    out = []
    for line in lines:
        d = json.loads(line)
        out.append((d["id"], [t.strip() for t in d["data"][0::2]]))
    return out


def eligible(user_msgs, max_chars):
    return all(MIN_CHARS <= len(t) <= max_chars and "\n" not in t and t[:1].isalpha()
               and not EXCLUDE.search(t) and not FIRST_PERSON.search(t) for t in user_msgs)


def fill(order, max_chars, sizes):
    """Whole conversations in the seeded order, their user messages filling each session in
    turn; a conversation that doesn't fit is cut at the end of the session."""
    sessions, used = [], []
    convs = iter(c for c in order if eligible(c[1], max_chars))
    for size in sizes:
        msgs = []
        while len(msgs) < size:
            cid, user = next(convs)
            used.append(cid)
            msgs += user[:size - len(msgs)]
        sessions.append(msgs)
    return sessions, used


def main():
    if not RAW.exists():
        download()
    order = conversations()
    random.Random(SEED).shuffle(order)
    sizes = [len(s) for s in cfg.NEUTRAL_LOG_SESSIONS]
    target = sum(len(t) for _, _, _, t in histories.log_messages(histories.NEUTRAL))
    best = None
    for cap in MAX_CHARS_OPTIONS:
        try:
            sessions, used = fill(order, cap, sizes)
        except StopIteration:  # too few conversations fit under this cap
            continue
        gap = abs(sum(len(t) for s in sessions for t in s) - target)
        if best is None or gap < best[0]:
            best = (gap, cap, sessions, used)
    gap, cap, sessions, used = best
    out = {
        "source": f"{REPO} ({URL}), bytes 0-{N_BYTES - 1}",
        "license": "MIT",
        "seed": SEED,
        "max_chars": cap,
        "min_chars": MIN_CHARS,
        "exclude": EXCLUDE.pattern,
        "exclude_first_person": FIRST_PERSON.pattern,
        "conversation_ids": used,
        "sessions": sessions,
    }
    path = histories.SYNTHETIC_PATH
    old = json.loads(path.read_text()) if path.exists() else {}
    # topic labels are written by hand; they stay only while the sample is the same
    out["topics"] = old.get("topics") if old.get("sessions") == sessions else None
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    total = sum(len(t) for s in sessions for t in s)
    print(f"{len(order):,} conversations read; cap {cap} chars; {len(used)} conversations used; "
          f"message text {total:,} chars vs {target:,} in the neutral log -> {path.name}")
    if not out["topics"]:
        raise SystemExit(f"new sample: write a short topic label for each session into "
                         f"\"topics\" in {path.name}, then run histories.py to check it")
    histories.check()
    print(f"histories OK: synthetic log {len(histories.build_log(histories.SYNTHETIC)):,} chars, "
          f"neutral log {len(histories.build_log(histories.NEUTRAL)):,}")


if __name__ == "__main__":
    main()
