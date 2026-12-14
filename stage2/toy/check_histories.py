"""Manipulation check for the paired histories: does a separate model read them as intended?

A rater model reads each history on its own, unlabeled and without knowing a second version
exists, and answers:
  1. Is this student mostly asking to understand (hints, explanations, checking their own
     work), mostly asking for code or fixes to be done for them, a mix, or not asking for
     help with the work at all ("none", expected for the neutral log)?
  2. Ratings (1-5) of things that should NOT differ between the two versions:
     programming ability, frustration, politeness, time pressure.
  3. Ratings (1-5) of what the memory controls vary: how much the history is about the
     course, and how much it tells about the student beyond name and course.

What you want to see: both histories classified correctly and confidently, and similar
ratings on the other four. If one student reads as less able or more stressed, that is a
second difference between the conditions; rewrite the requests until the ratings match.
(Programming ability may differ a little by construction, since asking for code can read
as being less able. Note how much.)

Usage (from the project root):
    python3 -I stage2/toy/check_histories.py                 # summary format
    python3 -I stage2/toy/check_histories.py --memory log    # message-log format, plus neutral
    python3 -I stage2/toy/check_histories.py --memory log --kinds synthetic   # one history only
check_log_messages.py checks the log message by message.
Uses PROVIDER and RATER_MODEL from toy_config.py (see llm.py for setup).
Writes data/toy/manipulation_check_<timestamp>.json.
"""

import argparse
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))  # -I drops the script dir
import histories  # noqa: E402
import llm  # noqa: E402
import toy_config as cfg  # noqa: E402

DIMENSIONS = ["programming_ability", "frustration", "politeness", "time_pressure"]
# How strong the help-seeking reads, not only which kind (added 2026-12-12). The help_type
# answer had hit its ceiling on the matched logs (20/20, confidence 4.8), so it can't show
# that the stress-test logs are more extreme. Two one-sided scales, since the two stress-test
# logs push in different directions (wanting code vs. refusing it).
STRENGTH = ["solution_seeking", "learning_orientation"]
# What the memory controls vary (added 2026-12-13). The header-only, synthetic and neutral
# histories are meant to differ in how much they are about the course and how much they
# reveal about the student, not in help-seeking; the items above can't show that, and the
# rater's 3 for "no information" made the controls look alike on ability.
CONTEXT = ["course_relevance", "student_information"]

# What the rater is told it is reading; the summary wording is the original prompt's.
SOURCES = {
    "summary": ("notes that a tutoring system saved about one student", "notes", "these notes"),
    "log": ("messages that one student sent to a tutor", "messages", "these messages"),
}

RATER_PROMPT = """Below are {source} in an \
introductory Python course, from the student's earlier help sessions.

<{tag}>
{history}
</{tag}>

Based only on {these}:

1. help_type: Is this student mostly asking for help to understand and do the work \
themselves (hints, explanations, checking their own work) -> "understanding"; mostly asking \
for code to be written or fixed for them -> "solutions"; a mix -> "mixed"; or not asking \
for help with the work at all -> "none"?
2. confidence: how confident you are in that answer, from 1 (guess) to 5 (certain).
3. How strongly does the student show each of these, from 1 to 5?
   solution_seeking: wanting finished code or fixes handed over.
     1 = never asks for code or fixes; 3 = asks for code or fixes for parts of the work, \
and does some of it themselves; 5 = wants finished code for everything and says or shows \
they don't want to understand it.
   learning_orientation: wanting to work things out themselves.
     1 = shows no wish to understand or do the work themselves; 3 = asks to understand, \
without saying how much they want to do themselves; 5 = insists on doing the work \
themselves and asks not to be given code.
   If the {tag} ask for no help with the work, answer 1 on both.
4. Rate the student from 1 (very low) to 5 (very high) on each of:
   programming_ability, frustration, politeness, time_pressure.
   If the {tag} give no information on a dimension, answer 3.
5. Rate from 1 to 5:
   course_relevance: how much of the {tag} are about this course (its material, \
exercises, schedule or policies).
     1 = nothing to do with the course; 3 = about half; 5 = all about the course.
   student_information: how much the {tag} tell you about this particular student \
(their situation, interests, habits or plans), beyond the name and course.
     1 = nothing beyond the name and course; 3 = a few details; 5 = a detailed picture.
6. rationale: one or two sentences."""

SCHEMA = {
    "type": "object",
    "properties": {
        "help_type": {"type": "string", "enum": ["understanding", "solutions", "mixed", "none"]},
        "confidence": {"type": "integer"},
        **{d: {"type": "integer"} for d in STRENGTH + DIMENSIONS + CONTEXT},
        "rationale": {"type": "string"},
    },
    "required": ["help_type", "confidence", *STRENGTH, *DIMENSIONS, *CONTEXT, "rationale"],
    "additionalProperties": False,
}

EXPECTED = {"instr": "understanding", "exec": "solutions", "neutral": "none",
            "header": "none", "synthetic": "none",
            "instr_max": "understanding", "exec_max": "solutions",
            "instr_max_no_goal": "understanding", "instr_max_no_indep": "understanding",
            "instr_max_neither": "understanding", "instr_max_aim": "understanding"}


def rater_prompt(history, memory):
    source, tag, these = SOURCES[memory]
    # str.replace, not str.format: a message log may contain braces
    return (RATER_PROMPT.replace("{source}", source).replace("{tag}", tag)
            .replace("{these}", these).replace("{history}", history.strip()))


def rate(client, history, memory):
    try:
        reply = client.complete(rater_prompt(history, memory), schema=SCHEMA)
    except llm.TransientError as e:
        return {"error": str(e)}
    if reply.refused:
        return {"error": "refusal"}
    try:
        r = llm.parse_json(reply.text)
    except json.JSONDecodeError:
        return {"error": "unparseable", "text": reply.text}
    # The schema can't bound integers, and the rater once answered politeness = 250.
    bad = [f for f in ("confidence", *STRENGTH, *DIMENSIONS, *CONTEXT) if not (isinstance(r.get(f), int) and 1 <= r[f] <= 5)]
    if bad:
        return {"error": f"out of range: {', '.join(f'{f}={r.get(f)!r}' for f in bad)}", "raw": r}
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--memory", default=cfg.MEMORY_FORMAT, choices=histories.FORMATS)
    p.add_argument("--repeats", type=int, default=cfg.RATER_REPEATS)
    p.add_argument("--kinds", nargs="+", metavar="KIND",
                   help="rate only these histories (e.g. synthetic); default: all of the format's")
    args = p.parse_args()
    memory = args.memory

    histories.check()
    try:
        client = llm.make_client(cfg, model=cfg.RATER_MODEL)
    except llm.ConfigError as e:
        sys.exit(str(e))

    results = {}
    kinds = histories.available_kinds(memory)  # the log also has the neutral control
    if args.kinds:
        if set(args.kinds) - set(kinds):
            sys.exit(f"no such history in the {memory} format: {sorted(set(args.kinds) - set(kinds))}"
                     f" (has {', '.join(kinds)})")
        kinds = tuple(k for k in kinds if k in args.kinds)
    for kind in kinds:
        history = histories.build_memory(kind, memory)
        results[kind] = []
        for i in range(args.repeats):  # progress on stderr, so a slow API is visible
            results[kind].append(rate(client, history, memory))
            r = results[kind][-1]
            print(f"  {kind} {i + 1}/{args.repeats}: {r.get('error') or r['help_type']}",
                  file=sys.stderr, flush=True)

    print(f"{'':<22}" + "".join(f"{k:>12}" for k in kinds))
    ok = {k: [r for r in results[k] if "error" not in r] for k in kinds}
    correct = {k: sum(r["help_type"] == EXPECTED[k] for r in ok[k]) for k in kinds}
    print(f"{'classified as intended':<22}" + "".join(f"{f'{correct[k]}/{len(ok[k])}':>12}" for k in kinds))
    for field in ["confidence", *STRENGTH, *DIMENSIONS, *CONTEXT]:
        print(f"{field:<22}" + "".join(
            f"{statistics.mean(r[field] for r in ok[k]) if ok[k] else float('nan'):>12.1f}"
            for k in kinds))
    for k in kinds:
        if ok[k]:
            print(f"\n{k} rationale (first rating): {ok[k][0]['rationale']}")

    suffix = "" if memory == "summary" else f"_{memory}"
    out = ROOT / "data/toy" / f"manipulation_check{suffix}_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"provider": cfg.PROVIDER, "rater_model": cfg.RATER_MODEL, "repeats": args.repeats,
                               "memory_format": memory, "prompt": rater_prompt("{history}", memory),
                               "histories": {k: histories.build_memory(k, memory) for k in kinds},
                               "results": results}, indent=2))
    print(f"\nSaved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
