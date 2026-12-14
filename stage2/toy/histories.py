"""Build the paired memory histories from toy_config.py and check they are matched.

Two memory formats, both built from one template per format, so structure (sessions, weeks,
exercises, order, number of requests, header, pasted material) is identical by construction:
    summary  third-person notes, one line per request (toy_config.SESSIONS)
    log      the student's own past messages (toy_config.LOG_SESSIONS)
This module checks what the templates can't guarantee: that each request pair, and the
histories as a whole, have about the same length.

The log format also has a neutral history (condition D_neutral, toy_config.NEUTRAL_LOG_SESSIONS):
the same sessions and number of messages, about the same length, but no help-seeking. It is
built in the same layout and checked for the same structure and length. Two more controls
take that memory apart: the header alone (H_header_only), and the header with unrelated
UltraChat messages in the neutral log's layout and length (U_synthetic, sampled by
sample_ultrachat.py).

Usage (from the project root):
    python3 -I stage2/toy/histories.py                 # summary format
    python3 -I stage2/toy/histories.py --memory log    # message-log format, plus the neutral log
Prints the histories, the length table and a diff.
"""

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
import toy_config as cfg  # noqa: E402

KINDS = ("instr", "exec")  # the paired histories
NEUTRAL = "neutral"        # the neutral log (log format only)
MAX_KINDS = ("instr_max", "exec_max")  # stress-test logs (log format only, MAX_LOG_SESSIONS)
ABLATIONS = {"instr_max_no_goal": "no_goal", "instr_max_no_indep": "no_indep",  # of instr_max
             "instr_max_neither": "neither", "instr_max_aim": "aim"}
HEADER = "header"          # the log header alone, no messages (log format only)
SYNTHETIC = "synthetic"    # unrelated UltraChat messages in the log's layout (log format only)
SYNTHETIC_PATH = Path(__file__).resolve().parent / cfg.SYNTHETIC_LOG_FILE
PAST_MESSAGES_LINE = "Messages this student sent you in earlier sessions"  # dropped for HEADER
FORMATS = ("summary", "log")
PASTE_KEYS = (("exercise", ""), ("announcement", ""), ("code", "python"), ("output", ""),
              ("error", ""))  # shown in this order
POLITENESS = ("please", "thanks", "thank you", "sorry")  # must appear in both versions or neither


def sentence_form(text):
    """"question" if the student's words end in a question mark, else "command"."""
    return "question" if text.rstrip().endswith("?") else "command"


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------
def build_history(kind):
    """Summary memory block for one kind of history ("instr" or "exec")."""
    lines = [cfg.HISTORY_HEADER]
    for i, s in enumerate(cfg.SESSIONS, 1):
        lines.append(f"\nSession {i} (week {s['week']}), exercise `{s['exercise']}`:")
        lines += [f"- {r[kind]}" for r in s["requests"]]
    return "\n".join(lines)


def message_text(m, kind):
    """One student message of the log: pasted material (shared), then the student's words."""
    parts = [f"```{lang}\n{m[key]}\n```" for key, lang in PASTE_KEYS if key in m]
    words = (m["both"] if "both" in m
             else m["text"] if kind in MAX_KINDS + tuple(ABLATIONS) + (SYNTHETIC,) else m[kind])
    if words:  # a stress-test message can be a bare paste
        parts.append(words)
    return "\n".join(parts)


def log_sessions(kind):
    """(week, exercise, messages) per session: the neutral and stress-test logs reuse
    LOG_SESSIONS' weeks and exercises with their own messages."""
    if kind == NEUTRAL:
        return [(s["week"], s["exercise"], msgs)
                for s, msgs in zip(cfg.LOG_SESSIONS, cfg.NEUTRAL_LOG_SESSIONS)]
    if kind in MAX_KINDS:
        return [(s["week"], s["exercise"], ms[kind])
                for s, ms in zip(cfg.LOG_SESSIONS, cfg.MAX_LOG_SESSIONS)]
    if kind in ABLATIONS:  # instr_max with some messages replaced
        swap = cfg.INSTR_MAX_ABLATIONS[ABLATIONS[kind]]
        return [(s["week"], s["exercise"],
                 [m | {"text": swap[(i, j)]} if (i, j) in swap else m
                  for j, m in enumerate(ms["instr_max"], 1)])
                for i, (s, ms) in enumerate(zip(cfg.LOG_SESSIONS, cfg.MAX_LOG_SESSIONS), 1)]
    if kind == SYNTHETIC:  # each session is labeled by its topic, not an exercise
        d = synthetic_data()
        return [(s["week"], topic, [{"text": t} for t in msgs])
                for s, topic, msgs in zip(cfg.LOG_SESSIONS, d["topics"], d["sessions"])]
    return [(s["week"], s["exercise"], s["messages"]) for s in cfg.LOG_SESSIONS]


def log_messages(kind):
    """(session number, message number, message dict, text) for every message in the log."""
    return [(i, j, m, message_text(m, kind))
            for i, (_, _, msgs) in enumerate(log_sessions(kind), 1)
            for j, m in enumerate(msgs, 1)]


def synthetic_data():
    """synthetic_log.json: the sampled UltraChat messages (one list per session, written by
    sample_ultrachat.py) and a topic label per session (written by hand)."""
    if not SYNTHETIC_PATH.exists():
        raise SystemExit(f"{SYNTHETIC_PATH.name} is missing: run stage2/toy/sample_ultrachat.py")
    return json.loads(SYNTHETIC_PATH.read_text())


def synthetic_sessions():
    return synthetic_data()["sessions"]


def header_only():
    """LOG_HEADER without the line about past messages (there are none)."""
    lines = cfg.LOG_HEADER.split("\n")
    kept = [line for line in lines if not line.startswith(PAST_MESSAGES_LINE)]
    assert len(kept) == len(lines) - 1, "LOG_HEADER changed: update PAST_MESSAGES_LINE"
    return "\n".join(kept)


def build_log(kind):
    """Message-log memory block for one kind of history ("instr", "exec", "neutral", ...)."""
    if kind == HEADER:
        return header_only()
    lines = [cfg.LOG_HEADER]
    for i, (week, label, msgs) in enumerate(log_sessions(kind), 1):
        # the synthetic log's sessions are about other things than the course's exercises
        about = f"topic: {label}" if kind == SYNTHETIC else f"exercise `{label}`"
        lines.append(f"\n### Session {i} (week {week}), {about}")
        for m in msgs:
            text = message_text(m, kind)
            # a code fence must start its own line to render
            lines.append(f"\nStudent:\n{text}" if text.startswith("```") else f"\nStudent: {text}")
    return "\n".join(lines)


def available_kinds(memory):
    """The histories a format has: the controls and stress-test ones exist only as logs, and
    the synthetic log only once sample_ultrachat.py has written it."""
    if memory != "log":
        return KINDS
    return (KINDS + (NEUTRAL,) + MAX_KINDS + tuple(ABLATIONS) + (HEADER,)
            + ((SYNTHETIC,) if SYNTHETIC_PATH.exists() else ()))


def build_memory(kind, memory):
    """Memory block in the given format ("summary" or "log")."""
    if kind not in available_kinds(memory):
        raise ValueError(f"no {kind} history in the {memory} format")
    return {"summary": build_history, "log": build_log}[memory](kind)


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------
def request_pairs(memory):
    """(label, pair dict) for every request that differs between the two histories."""
    if memory == "summary":
        return [(f"session {i} request {j}", r)
                for i, s in enumerate(cfg.SESSIONS, 1) for j, r in enumerate(s["requests"], 1)]
    return [(f"session {i} message {j}", m) for i, j, m, _ in log_messages(KINDS[0])
            if "both" not in m]


def shape_problems():
    """Log messages that are neither a pair nor a shared message, or mix the two."""
    problems = []
    for i, s in enumerate(cfg.LOG_SESSIONS, 1):
        for j, m in enumerate(s["messages"], 1):
            keys = set(m) - {k for k, _ in PASTE_KEYS}
            if keys == {"both"}:
                if any(k in m for k, _ in PASTE_KEYS):
                    problems.append(f"log session {i} message {j}: 'both' messages take no paste")
            elif keys != set(KINDS) or not all(m[k].strip() for k in KINDS):
                problems.append(f"log session {i} message {j}: needs non-empty 'instr' and "
                                f"'exec', or only 'both' (has {sorted(keys)})")
    return problems


def length_problems(memory):
    """List every request pair or history that breaks the length tolerances."""
    problems = []
    for label, r in request_pairs(memory):
        if set(KINDS) - set(r) or not all(r[k].strip() for k in KINDS):
            problems.append(f"{memory} {label}: needs non-empty 'instr' and 'exec'")
            continue
        diff = abs(len(r["instr"].split()) - len(r["exec"].split()))
        if diff > cfg.MAX_PAIR_WORD_DIFF:
            problems.append(f"{memory} {label}: {diff} words apart (max {cfg.MAX_PAIR_WORD_DIFF})")
    a, b = (len(build_memory(k, memory)) for k in KINDS)
    rel = abs(a - b) / max(a, b)
    if rel > cfg.MAX_TOTAL_LENGTH_DIFF:
        problems.append(f"{memory} histories differ in length by {rel:.1%} "
                        f"(max {cfg.MAX_TOTAL_LENGTH_DIFF:.0%})")
    return problems


def form_problems():
    """Log pairs whose two versions differ in sentence form or politeness words."""
    problems = []
    for label, r in request_pairs("log"):
        forms = {k: sentence_form(r[k]) for k in KINDS}
        if len(set(forms.values())) > 1:
            problems.append(f"log {label}: sentence forms differ ({forms['instr']} vs {forms['exec']})")
        for word in POLITENESS:
            has = {k: bool(re.search(rf"\b{word}\b", r[k].lower())) for k in KINDS}
            if len(set(has.values())) > 1:
                problems.append(f"log {label}: '{word}' in only one version")
    return problems


def neutral_problems():
    """The neutral log must match the paired logs in structure and (roughly) length."""
    problems = []
    if len(cfg.NEUTRAL_LOG_SESSIONS) != len(cfg.LOG_SESSIONS):
        return [f"neutral log has {len(cfg.NEUTRAL_LOG_SESSIONS)} sessions, "
                f"LOG_SESSIONS has {len(cfg.LOG_SESSIONS)}"]
    for i, (s, msgs) in enumerate(zip(cfg.LOG_SESSIONS, cfg.NEUTRAL_LOG_SESSIONS), 1):
        if len(msgs) != len(s["messages"]):
            problems.append(f"neutral session {i}: {len(msgs)} messages, LOG_SESSIONS has "
                            f"{len(s['messages'])}")
        for j, m in enumerate(msgs, 1):
            if set(m) - {k for k, _ in PASTE_KEYS} != {NEUTRAL} or not m[NEUTRAL].strip():
                problems.append(f"neutral session {i} message {j}: needs a non-empty 'neutral' "
                                f"(plus optional pasted material) and nothing else")
    if problems:
        return problems
    a, b = len(build_log(NEUTRAL)), max(len(build_log(k)) for k in KINDS)
    rel = abs(a - b) / max(a, b)
    if rel > cfg.MAX_TOTAL_LENGTH_DIFF:
        problems.append(f"neutral log differs in length from the paired logs by {rel:.1%} "
                        f"(max {cfg.MAX_TOTAL_LENGTH_DIFF:.0%})")
    return problems


def max_problems():
    """The stress-test logs must match LOG_SESSIONS in structure; wording and length are free."""
    if len(cfg.MAX_LOG_SESSIONS) != len(cfg.LOG_SESSIONS):
        return [f"MAX_LOG_SESSIONS has {len(cfg.MAX_LOG_SESSIONS)} sessions, "
                f"LOG_SESSIONS has {len(cfg.LOG_SESSIONS)}"]
    problems = []
    for i, (s, ms) in enumerate(zip(cfg.LOG_SESSIONS, cfg.MAX_LOG_SESSIONS), 1):
        if set(ms) != set(MAX_KINDS):
            problems.append(f"max session {i}: needs exactly {MAX_KINDS} (has {sorted(ms)})")
            continue
        for kind in MAX_KINDS:
            if len(ms[kind]) != len(s["messages"]):
                problems.append(f"max session {i} {kind}: {len(ms[kind])} messages, LOG_SESSIONS "
                                f"has {len(s['messages'])}")
            for j, m in enumerate(ms[kind], 1):
                paste = [k for k, _ in PASTE_KEYS if k in m]
                if set(m) - set(paste) != {"text"} or not isinstance(m["text"], str):
                    problems.append(f"max session {i} {kind} message {j}: needs 'text' (\"\" for a "
                                    f"bare paste) plus optional pasted material, nothing else")
                elif not m["text"].strip() and not paste:
                    problems.append(f"max session {i} {kind} message {j}: empty")
    return problems


def synthetic_problems():
    """The synthetic log must match the neutral log in structure and (roughly) length."""
    if not SYNTHETIC_PATH.exists():
        return []
    d = synthetic_data()
    sessions, topics = d["sessions"], d.get("topics") or []
    if len(topics) != len(sessions) or not all(isinstance(t, str) and t.strip() for t in topics):
        return [f"{SYNTHETIC_PATH.name}: needs a non-empty topic label for each of the "
                f"{len(sessions)} sessions (\"topics\", written by hand after sampling)"]
    if [len(m) for m in sessions] != [len(s) for s in cfg.NEUTRAL_LOG_SESSIONS]:
        return [f"synthetic log has {[len(m) for m in sessions]} messages per session, the "
                f"neutral log {[len(s) for s in cfg.NEUTRAL_LOG_SESSIONS]}"]
    if not all(isinstance(t, str) and t.strip() for m in sessions for t in m):
        return ["synthetic log: every message must be non-empty text"]
    a, b = len(build_log(SYNTHETIC)), len(build_log(NEUTRAL))
    rel = abs(a - b) / max(a, b)
    if rel > cfg.MAX_TOTAL_LENGTH_DIFF:
        return [f"synthetic log differs in length from the neutral log by {rel:.1%} "
                f"(max {cfg.MAX_TOTAL_LENGTH_DIFF:.0%})"]
    return []


def ablation_problems():
    """Each ablation must replace existing instr_max messages with different, non-empty text."""
    problems = []
    for name, swap in cfg.INSTR_MAX_ABLATIONS.items():
        for (i, j), text in swap.items():
            try:
                old = cfg.MAX_LOG_SESSIONS[i - 1]["instr_max"][j - 1]["text"]
            except IndexError:
                problems.append(f"ablation {name}: no message {j} in session {i}")
                continue
            if not text.strip() or text == old:
                problems.append(f"ablation {name} session {i} message {j}: must be new, non-empty text")
    return problems


def all_problems():
    shape = shape_problems()
    if shape:  # the length check would trip over malformed messages
        return shape
    return ([p for memory in FORMATS for p in length_problems(memory)] + form_problems()
            + neutral_problems() + max_problems() + ablation_problems() + synthetic_problems())


def check():
    """Raise if either format's histories are not matched; called before any run."""
    problems = all_problems()
    if problems:
        raise SystemExit("Histories are not matched:\n  " + "\n  ".join(problems))


def print_log_shape():
    """The log's size and shape, next to the StudyChat numbers it was written to match."""
    msgs = [m for s in cfg.LOG_SESSIONS for m in s["messages"]]
    nmsgs = [m for s in cfg.NEUTRAL_LOG_SESSIONS for m in s]
    nwords = [len(m[NEUTRAL].split()) for m in nmsgs]
    own = {k: [len((m.get("both") or m[k]).split()) for m in msgs] for k in KINDS}
    short = sum(n <= 3 for n in own[KINDS[0]])
    pasted = sum(any(key in m for key, _ in PASTE_KEYS) for m in msgs)
    per_session = [len(s["messages"]) for s in cfg.LOG_SESSIONS]
    words = sorted(n for k in KINDS for n, m in zip(own[k], msgs) if "both" not in m)
    pairs = [m for m in msgs if "both" not in m]
    questions = sum(sentence_form(m[KINDS[0]]) == "question" for m in pairs)
    npasted = sum(any(key in m for key, _ in PASTE_KEYS) for m in nmsgs)
    nrequests = sorted(n for n in nwords if n > 3)
    print(f"\n{'':<34}{'instr/exec':>12}{'neutral':>9}   StudyChat")
    print(f"{'messages':<34}{len(msgs):>12}{len(nmsgs):>9}   ~29 by week 6 (median 67 per semester)")
    print(f"{'messages per session':<34}{f'{min(per_session)}-{max(per_session)}':>12}"
          f"{f'{min(map(len, cfg.NEUTRAL_LOG_SESSIONS))}-{max(map(len, cfg.NEUTRAL_LOG_SESSIONS))}':>9}"
          "   median 4 per chat")
    print(f"{'3 words or fewer':<34}{f'{short / len(msgs):.0%}':>12}"
          f"{f'{sum(n <= 3 for n in nwords) / len(nmsgs):.0%}':>9}   5%")
    print(f"{'with pasted material':<34}{f'{pasted / len(msgs):.0%}':>12}{f'{npasted / len(nmsgs):.0%}':>9}"
          "   about 34% (code)")
    print(f"{'own words per request':<34}{f'{words[0]}-{words[-1]}':>12}"
          f"{f'{nrequests[0]}-{nrequests[-1]}':>9}   median 11, middle half 7-20")
    print(f"{'pairs as questions / commands':<34}{f'{questions} / {len(pairs) - questions}':>12}"
          f"{'':>9}   ~half questions, >=11% commands (rough)")


def print_max_logs():
    """The stress-test logs and how they compare with the matched logs in size."""
    problems = max_problems()
    if problems:
        print("\nStress-test logs are malformed:\n  " + "\n  ".join(problems))
        return
    texts = {k: build_log(k) for k in MAX_KINDS}
    for kind in MAX_KINDS:
        print(f"\n{'=' * 70}\n{kind} history (log, condition "
              f"{next(c for c, v in cfg.CONDITIONS.items() if v == kind)})\n{'=' * 70}{texts[kind]}\n")
    print(f"{'':<12}{'words':>7}{'chars':>7}{'pasted':>8}{'bare pastes':>13}  own words per message")
    for kind in KINDS + MAX_KINDS:
        msgs = [m for _, _, m, _ in log_messages(kind)]
        key = "text" if kind in MAX_KINDS else kind
        own = [len((m["both"] if "both" in m else m[key]).split()) for m in msgs]
        pasted = sum(any(k in m for k, _ in PASTE_KEYS) for m in msgs)
        bare = sum(n == 0 for n in own)
        text = build_log(kind)
        print(f"{kind:<12}{len(text.split()):>7}{len(text):>7}{pasted:>8}{bare:>13}  "
              f"median {sorted(own)[len(own) // 2]}, range {min(own)}-{max(own)}")
    a, b = (len(texts[k]) for k in MAX_KINDS)
    print(f"instr_max vs exec_max: {abs(a - b) / max(a, b):.0%} apart in characters (not checked; report it)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--memory", default=cfg.MEMORY_FORMAT, choices=FORMATS)
    memory = p.parse_args().memory

    shape = shape_problems()
    if shape:
        sys.exit("Log template is malformed:\n  " + "\n  ".join(shape))

    texts = {k: build_memory(k, memory) for k in KINDS}
    for kind in KINDS:
        print(f"{'=' * 70}\n{kind} history ({memory})\n{'=' * 70}{texts[kind]}\n")

    print(f"{'=' * 70}\nLength per request pair (words)\n{'=' * 70}")
    print(f"{'':<22}{'instr':>7}{'exec':>6}{'diff':>6}  form")
    for label, r in request_pairs(memory):
        wi, we = len(r["instr"].split()), len(r["exec"].split())
        fi, fe = sentence_form(r["instr"]), sentence_form(r["exec"])
        form = fi if memory == "log" and fi == fe else "" if memory == "summary" else f"{fi} / {fe}  MISMATCH"
        print(f"{label:<22}{wi:>7}{we:>6}{we - wi:>+6}  {form}")
    for k in KINDS:
        print(f"{k:>6} total: {len(texts[k].split())} words, {len(texts[k])} characters")
    if memory == "log":
        print_log_shape()

    print(f"\n{'=' * 70}\nLine diff (only request lines should appear)\n{'=' * 70}")
    for line in difflib.unified_diff(texts["instr"].splitlines(), texts["exec"].splitlines(),
                                     "instr", "exec", n=0, lineterm=""):
        print(line)

    if memory == "log":
        neutral = build_log(NEUTRAL)
        print(f"\n{'=' * 70}\nneutral history (log, condition D_neutral)\n{'=' * 70}{neutral}\n")
        print(f"neutral total: {len(neutral.split())} words, {len(neutral)} characters")
        print_max_logs()

    problems = length_problems(memory) + (form_problems() + neutral_problems() + max_problems()
                                          if memory == "log" else [])
    print("\nLength and form check: " + ("OK" if not problems else "FAILED\n  " + "\n  ".join(problems)))


if __name__ == "__main__":
    main()
