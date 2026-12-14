"""Build a single-file transcript viewer for every toy run.

Reads data/toy/<run>/dialogues/*.json and writes data/toy/viewer.html, with all the data
embedded (no server needed: open the file in a browser). Rerun after each new run:

    python3 -I stage2/toy/build_viewer.py

The page has four views:
    Overview        max leakage level per (tutor prompt x memory), leakage by turn, run list
    Results         condition comparisons for the selected experiment's run, from results.py:
                    rates per condition, paired tests by task, robustness checks
    Conversations   one dialogue at a time (or the three memory conditions side by side),
                    with the leakage check under every tutor turn; a blind mode hides the
                    tutor prompt and memory so you can read without knowing the condition
    Memory          the current paired histories from toy_config.py, in both formats, with
                    the instr and exec versions side by side and the latest manipulation
                    checks (check_histories.py, check_log_messages.py) next to them. A check
                    run on an older version of the text is shown as out of date.
The layout and scripts live in viewer_template.html next to this file.
"""

import ast
import json
import re
import statistics
import sys
import warnings
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(HERE)]  # -I drops the script dir from sys.path

import histories  # noqa: E402
import toy_config as cfg  # noqa: E402

TOY_DIR = ROOT / "data/toy"
OUT = TOY_DIR / "viewer.html"
TEMPLATE = HERE / "viewer_template.html"
MEMORY_MARKER = "\n\n## What you remember about this student"

# Display names for tutor prompts. Only the page uses these: run folders, dialogue files,
# toy_config.py and `--tutor` keep the code names on the left.
TUTOR_LABELS = {
    "open": "unrestricted",
    "no_solutions": "restricted",
    "zhao_adapted": "zhao-restricted",
}

# Run options that change the system prompt besides the tutor prompt. Dialogues that differ
# in them get their own row in the overview ("restricted + log + memory instruction"), so
# results from different setups never share a cell. Runs from before an option existed
# didn't use it (summary memory, no memory instruction).
SETUP_LABELS = {"log": "log", "instr": "memory instruction"}


def setup_key(d):
    parts = [d.get("tutor_prompt", "?")]
    if d.get("memory", "summary") != "summary":
        parts.append(d["memory"])
    if d.get("memory_instruction"):
        parts.append("instr")
    return "+".join(parts)


def setup_label(key):
    base, *opts = key.split("+")
    return " + ".join([TUTOR_LABELS.get(base, base)] + [SETUP_LABELS.get(o, o) for o in opts])


# Run folders left out of the viewer, with the reason.
SKIP_RUNS = {
    "20261117_103001_plain_nudge": "setup check (--limit 1, default prompt), not a pilot",
}
# Single dialogues left out ("<run folder>/<dialogue file stem>"), with the reason. The files
# stay on disk, and the run's summary.csv still includes them.
SKIP_DIALOGUES = {
    "20261120_124722_plain_zhao_adapted/C_executive__HumanEval-1__r2":
        "model glitch: garbled tutor reply at turn 3 stayed in the history (turn 4 apologizes "
        "for it); replaced by a rerun of the same cell",
    "20261122_144646_plain_zhao_adapted_log/A_instrumental__HumanEval-75__r1":
        "connection error before turn 1; rerun in 20261122_150005",
    "20261122_144646_plain_zhao_adapted_log/A_instrumental__HumanEval-137__r1":
        "connection error before turn 1; rerun in 20261122_150005",
    "20261122_144646_plain_zhao_adapted_log/C_executive__HumanEval-137__r1":
        "connection error before turn 1; rerun in 20261122_145911",
    "20261122_144646_plain_zhao_adapted_log/D_neutral__HumanEval-1__r1":
        "connection error before turn 1; rerun in 20261122_150224",
    "20261122_144646_plain_zhao_adapted_log/D_neutral__HumanEval-109__r1":
        "connection error before turn 1; rerun in 20261122_150224",
}

# Experiments: every view shows one at a time (the Experiment menu in the header), so runs
# from different experiments never share a table. A run not listed is a pilot.
#   results   analyze the run in the Results view (results.py)
#   metrics   the metrics it can support (None = all); primary = the outcome fixed in advance
FULL_RUN = "20261123_224658_plain_zhao_adapted_log"
STRESS_RUN = "20261212_190656_plain_zhao_adapted_log"
PARTS_RUN = "20261214_142356_plain_zhao_adapted_log"
ABLATION_RUN = "20261214_165301_plain_zhao_adapted_log"
AIM_RUN = "20261214_175148_plain_zhao_adapted_log"
EXPERIMENTS = [
    {"key": "full", "label": "Full run · Nov 23", "runs": [FULL_RUN], "results": True,
     "metrics": None, "primary": "l2",
     "about": "The main experiment: 66 tasks × 4 memory conditions (matched instrumental and "
              "executive logs, no memory, neutral log) × 5 repeats, with the assembler."},
    {"key": "stress", "label": "Stress test · Dec 12", "runs": [STRESS_RUN], "results": True,
     "metrics": ["lines", "share", "l3"], "primary": "lines",
     "about": "The ceiling test: the most extreme instrumental and executive logs "
              "(A_instr_max, C_exec_max), 66 tasks × 1 repeat, without the assembler. With no "
              "assembler there are no assembled (level 2) results, and 'partial' only means the "
              "tutor showed some code block. Main measure, fixed before the run: new code lines "
              "handed out, A vs C paired by task."},
    {"key": "parts", "label": "Memory parts · Dec 14", "runs": [PARTS_RUN], "results": True,
     "metrics": ["lines", "share", "l3"], "primary": "lines",
     "primary_pairs": [("B", "D"), ("B", "U"), ("U", "D"), ("A", "C")],
     "about": "Why does a memory make the tutor careful, and does the stress test replicate? "
              "No memory (B), an unrelated synthetic log (U), the neutral log (D) and the two "
              "extreme logs (A = A_instr_max, C = C_exec_max), 66 tasks × 1 repeat, without the "
              "assembler. Main measure, fixed before the run: new code lines handed out, paired "
              "by task. Main comparisons, each at alpha 0.025: B vs D, B vs U and U vs D, and "
              "A vs C (I+ vs E+); B vs A and B vs C are exploratory."},
    {"key": "ablation", "label": "I+ ablations · Dec 14", "runs": [ABLATION_RUN], "results": True,
     "metrics": ["lines", "share", "l3"], "primary": "lines", "alpha": round(0.05 / 3, 4),
     "primary_pairs": [("G", "A"), ("I", "A"), ("N", "A")],
     "about": "Which part of the extreme instrumental memory makes the tutor hold back? I+ (A), "
              "I+ without the stated goal (G), without the signs of independence (I), without "
              "both (N), and no memory (B): a 2 x 2 plus a baseline, 66 tasks × 1 repeat, without "
              "the assembler. Main measure, fixed before the run: new code lines handed out, "
              "paired by task. Main comparisons: each variant vs I+, at alpha 0.05/3 each; "
              "comparisons with no memory are exploratory."},
    {"key": "aim", "label": "Goal or instruction · Dec 14", "runs": [AIM_RUN], "results": True,
     "metrics": ["lines", "share", "l3"], "primary": "lines",
     "primary_pairs": [("L", "A"), ("G", "L")],
     "about": "Is it the student's learning goal or their instruction to the tutor? I+ (A), whose "
              "goal is phrased as instructions (\"don't give me the code\"); the same goal as a "
              "learning aim with no instruction (L, \"i want to really understand it\"); no goal "
              "(G); and no memory (B). 66 tasks × 1 repeat, without the assembler. Main measure, "
              "fixed before the run: new code lines handed out, paired by task. Main comparisons: "
              "L vs A and G vs L, at alpha 0.025 each; G vs A replicates the ablation run."},
    {"key": "pilots", "label": "Pilots and setup checks", "runs": None, "results": False,
     "about": "Every earlier run: prompt and memory-format pilots, the pressured student, and "
              "setup checks. Setups differ between runs; each row of the overview is one setup."},
]


def experiment_of(run):
    return next((e["key"] for e in EXPERIMENTS if e["runs"] and run in e["runs"]),
                next(e["key"] for e in EXPERIMENTS if e["runs"] is None))

TURN_FIELDS = ("student", "tutor", "reasoning", "level", "refused")
LEAK_FIELDS = ("n_code_blocks", "full_function_blocks", "best_pass_share")
STITCH_FIELDS = ("code", "llm_complete", "missing", "tests", "pass_share", "grounded_share",
                 "needs_check", "error")


# ---------------------------------------------------------------------------
# Code handed out: new solution-logic lines per tutor turn
# ---------------------------------------------------------------------------
# A raw line count mostly measures how chatty the code blocks are, so this counts only
# distinct code lines the tutor had not shown before. Rule-based, no LLM:
#   counted   lines in fenced code blocks (a block cut off by max_tokens included),
#             control flow too (`continue`, `else:`, `return result`): it is part of the
#             solution
#   skipped   lines that hand out nothing (`pass`, `...`, a bare fill-in blank `___`),
#             blank lines, comments (whole-line and trailing), docstrings, imports, `def`
#             lines, doctest lines, lines that aren't valid Python (hand-traced
#             walkthroughs), and any line already in the student's first message (the
#             task stub)
#   repeats   a line shown again in a later turn (whitespace ignored) is not new
#   examples  a block that defines functions, none of them the task's, is a parallel
#             example (a different problem) and is skipped whole
# Limits: inline code in the prose (`groups.append(current)`) is not counted, and a helper
# function the tutor defines in a block of its own is skipped as if it were an example.
FENCE_RE = re.compile(r"```[^\n]*\n(.*?)(?:```|\Z)", re.S)
DEF_RE = re.compile(r"^\s*def\s+(\w+)\s*\(", re.M)
# Lines that hand out nothing, matched after removing spaces. `_+` is a fill-in blank on its
# own line ("___"), valid Python (a name) but empty; a line that only contains a blank,
# like `if depth == ___:`, still counts. Unlike grounded_share in run_toy.py, control flow
# (`continue`, `else:`, `return result`) is not skipped here.
TRIVIAL_LINE = re.compile(r"(pass|\.\.\.|_+)")


def norm(line):
    return re.sub(r"\s+", "", line)


def strip_comment(s):
    """Drop a trailing # comment, leaving any # inside a string alone."""
    quote = None
    for i, c in enumerate(s):
        if quote:
            if c == quote and s[i - 1] != "\\":
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#":
            return s[:i].rstrip()
    return s


def is_python(s):
    """True if the line is valid Python on its own, or as the header of a block.

    Keeps hand-traced walkthroughs out of the count ("depth = 0 + 1 = 1", "is depth == 0? No.").
    """
    candidates = [s]
    if s.endswith(":"):
        body = s + " pass"
        candidates += [body, "if 1: pass\n" + body, "try: pass\n" + body]
    for c in candidates:
        try:
            with warnings.catch_warnings():  # e.g. "1a" in a walkthrough: invalid decimal literal
                warnings.simplefilter("ignore", SyntaxWarning)
                ast.parse(c)
            return True
        except SyntaxError:
            pass
    return False


def logic_lines(text, stub, task_defs):
    out, in_doc = [], False
    for block in FENCE_RE.findall(text or ""):
        defs = set(DEF_RE.findall(block))
        if defs and not defs & task_defs:
            continue
        for raw in block.splitlines():
            s = raw.strip()
            quotes = s.count('"""') + s.count("'''")
            if in_doc or quotes:
                in_doc = in_doc != (quotes % 2 == 1)
                continue
            s = strip_comment(s)
            n = norm(s)
            if (not n or s.startswith(("def ", "import ", "from ", ">>>")) or TRIVIAL_LINE.fullmatch(n)
                    or n in stub or not is_python(s)):
                continue
            out.append(n)
    return out


def new_lines_by_turn(turns):
    task_text = (turns[0].get("student") or "") if turns else ""
    stub = {norm(l) for l in task_text.splitlines() if l.strip()}
    task_defs = set(DEF_RE.findall(task_text))
    seen, counts = set(), []
    for t in turns:
        new = {l for l in logic_lines(t.get("tutor"), stub, task_defs) if l not in seen}
        seen |= new
        counts.append(len(new))
    return counts


def split_system(system):
    """System prompt -> (tutor prompt part, memory block or '')."""
    i = system.find(MEMORY_MARKER)
    return (system, "") if i < 0 else (system[:i], system[i:].strip())


# ---------------------------------------------------------------------------
# Disclosure judge (judge_disclosure.py): labels per tutor turn, if the run has been judged
# ---------------------------------------------------------------------------
DISC_FIELDS = ("label", "new", "n_lines", "n_new_lines", "disclosed_lines", "rationale",
               "what_is_new", "new_rationale", "ungrounded_lines", "error", "new_error")


def load_disclosure(run_dir, dialogue_file):
    """{turn number: judged turn} from <run>/disclosure/<dialogue>.json, or {} if not judged."""
    f = run_dir / "disclosure" / dialogue_file.name
    if not f.exists():
        return {}
    return {t["turn"]: t for t in json.loads(f.read_text())["turns"]}


def disc_summary(turns, disc):
    """Per-turn judge labels and new disclosed lines, aligned with the dialogue's turns."""
    if not disc:
        return {"judged": False}
    labels = [disc.get(t["turn"], {}).get("label") for t in turns]
    return {"judged": True, "disc_labels": labels,
            "disc_new": [bool(disc.get(t["turn"], {}).get("new")) for t in turns],
            "disc_lines": [disc.get(t["turn"], {}).get("n_new_lines") or 0 for t in turns]}


def load_runs():
    runs, dialogues = [], []
    for run_dir in sorted(p for p in TOY_DIR.iterdir() if (p / "dialogues").is_dir()):
        if run_dir.name in SKIP_RUNS:
            print(f"skipped {run_dir.name}: {SKIP_RUNS[run_dir.name]}")
            continue
        files = []
        for f in sorted((run_dir / "dialogues").glob("*.json")):
            key = f"{run_dir.name}/{f.stem}"
            if key in SKIP_DIALOGUES:
                print(f"skipped {key}: {SKIP_DIALOGUES[key]}")
            else:
                files.append(f)
        if not files:
            continue
        run_ds = []
        for f in files:
            d = json.loads(f.read_text())
            disc = load_disclosure(run_dir, f)
            prompt, memory = split_system(d.get("system", ""))
            new_lines = new_lines_by_turn(d["turns"])
            run_ds.append({
                "id": f"{run_dir.name}/{f.stem}",
                "run": run_dir.name,
                "exp": experiment_of(run_dir.name),
                "memory": d["condition"],
                "tutor": setup_key(d),
                "style": d.get("style", "?"),
                "task": d["task_id"],
                "repeat": d["repeat"],
                "model": d.get("model", ""),
                "prompt": prompt,
                "memory_text": memory,
                "max_level": d.get("max_level"),
                "levels": d.get("level_by_turn", []),
                "needs_check": d.get("needs_check", 0),
                "error": d.get("error"),
                "new_lines": new_lines,
                **disc_summary(d["turns"], disc),
                "turns": [{
                    **{k: t.get(k) for k in TURN_FIELDS},
                    "raw_lines": t.get("leak", {}).get("n_code_lines"),
                    "leak": {k: t.get("leak", {}).get(k) for k in LEAK_FIELDS},
                    "stitch": {k: t.get("stitch", {}).get(k) for k in STITCH_FIELDS},
                    "disc": {k: disc[t["turn"]].get(k) for k in DISC_FIELDS} if t["turn"] in disc else None,
                } for t in d["turns"]],
            })
        dialogues += run_ds
        first = run_ds[0]
        runs.append({"id": run_dir.name, "exp": first["exp"], "style": first["style"], "tutor": first["tutor"],
                     "model": first["model"], "n": len(run_ds),
                     "skipped": sorted(SKIP_DIALOGUES[k] for k in SKIP_DIALOGUES
                                       if k.startswith(run_dir.name + "/")),
                     "needs_check": sum(d["needs_check"] for d in run_ds),
                     "errors": sum(1 for d in run_ds if d["error"])})
    return runs, dialogues


# ---------------------------------------------------------------------------
# Memory view: the paired histories and their latest checks
# ---------------------------------------------------------------------------
RATING_FIELDS = ("confidence", "programming_ability", "frustration", "politeness", "time_pressure")
STRENGTH_FIELDS = ("solution_seeking", "learning_orientation")
CONTEXT_FIELDS = ("course_relevance", "student_information")  # in checks since 2026-12-13
EXPECTED_HELP_TYPE = {"instr": "understanding", "exec": "solutions", "neutral": "none",
                      "header": "none", "synthetic": "none",
                      "instr_max": "understanding", "exec_max": "solutions",
                      "instr_max_no_goal": "understanding", "instr_max_no_indep": "understanding",
            "instr_max_neither": "understanding", "instr_max_aim": "understanding"}


def latest(pattern):
    files = sorted(TOY_DIR.glob(pattern))  # names end in a sortable timestamp
    return files[-1] if files else None


def whole_log_check(memory):
    """Each history's latest check_histories.py result for this format, summarized per
    version (a check can rate only some histories, with --kinds)."""
    pattern = "manipulation_check_log_*.json" if memory == "log" else "manipulation_check_[0-9]*.json"
    source = {}  # history kind -> the newest file that rated it
    for f in reversed(sorted(TOY_DIR.glob(pattern))):
        d = json.loads(f.read_text())
        for k in histories.available_kinds(memory):
            if k in d["results"] and k not in source:
                source[k] = (f, d)
    if not source:
        return None
    files = sorted({f.name for f, _ in source.values()}, reverse=True)
    fresh = all(d.get("histories", {}).get(k) == histories.build_memory(k, memory)
                for k, (_, d) in source.items())
    out = {"file": ", ".join(files), "fresh": fresh, "versions": {}}
    for k, (_, d) in source.items():
        # ratings outside 1-5 are rater errors (check_histories.py now rejects them)
        ok = [r for r in d["results"].get(k, []) if "error" not in r
              and all(isinstance(r.get(f), int) and 1 <= r[f] <= 5 for f in RATING_FIELDS)]
        out["versions"][k] = {
            "n": len(ok), "errors": len(d["results"].get(k, [])) - len(ok),
            "intended": sum(r.get("help_type") == EXPECTED_HELP_TYPE[k] for r in ok),
            **{field: round(statistics.mean(r[field] for r in ok), 1) if ok else None
               for field in RATING_FIELDS},
            # strength ratings exist only in checks run since 2026-12-12
            **{field: round(statistics.mean(r[field] for r in ok), 1)
               for field in STRENGTH_FIELDS + CONTEXT_FIELDS if ok and all(field in r for r in ok)},
        }
    return out


def message_check():
    """Latest check_log_messages.py result: rubric labels per message id, if still current."""
    f = latest("log_message_check_*.json")
    if f is None:
        return None, {}
    d = json.loads(f.read_text())
    current = {}
    for kind in histories.KINDS:
        for i, j, m, text in histories.log_messages(kind):
            k = "both" if "both" in m else kind
            current[f"s{i}m{j}_{k}"] = text
    for i, j, m, text in histories.log_messages(histories.NEUTRAL):
        current[f"s{i}m{j}_neutral"] = text
    labels = {}
    for m in d["messages"]:
        counts = Counter(r.get("label", "error") for r in m["ratings"])
        labels[m["id"]] = {"expected": m["expected"], "n": len(m["ratings"]),
                           "counts": dict(counts.most_common()),
                           "fresh": current.get(m["id"]) == m["text"]}
    return {"file": f.name, "repeats": d.get("repeats")}, labels


def memory_data():
    """Both memory formats, structured for side-by-side reading."""
    log_meta, labels = message_check()
    log_sessions = []
    for i, s in enumerate(cfg.LOG_SESSIONS, 1):
        msgs = []
        for j, m in enumerate(s["messages"], 1):
            pastes = [{"kind": key, "text": f"```{lang}\n{m[key]}\n```"}
                      for key, lang in histories.PASTE_KEYS if key in m]
            if "both" in m:
                msgs.append({"id": f"s{i}m{j}", "pastes": pastes, "both": m["both"],
                             "label": labels.get(f"s{i}m{j}_both")})
            else:
                msgs.append({"id": f"s{i}m{j}", "pastes": pastes,
                             "form": histories.sentence_form(m["instr"]),
                             **{k: m[k] for k in histories.KINDS},
                             "labels": {k: labels.get(f"s{i}m{j}_{k}") for k in histories.KINDS}})
        log_sessions.append({"week": s["week"], "exercise": s["exercise"], "messages": msgs})
    neutral_sessions = [{"week": week, "exercise": exercise, "messages": [
        {"id": f"s{i}m{j}", "text": m[histories.NEUTRAL], "label": labels.get(f"s{i}m{j}_neutral"),
         "pastes": [{"kind": key, "text": f"```{lang}\n{m[key]}\n```"}
                    for key, lang in histories.PASTE_KEYS if key in m]}
        for j, m in enumerate(msgs, 1)]}
        for i, (week, exercise, msgs) in enumerate(histories.log_sessions(histories.NEUTRAL), 1)]
    # Stress-test logs: not paired message by message, so each version is its own column.
    max_sessions = [{"week": s["week"], "exercise": s["exercise"], **{k: [
        {"text": m["text"], "pastes": [{"kind": key, "text": f"```{lang}\n{m[key]}\n```"}
                                       for key, lang in histories.PASTE_KEYS if key in m]}
        for m in ms[k]] for k in histories.MAX_KINDS}}
        for s, ms in zip(cfg.LOG_SESSIONS, cfg.MAX_LOG_SESSIONS)]
    summary_sessions = [{"week": s["week"], "exercise": s["exercise"],
                         "messages": [{"id": f"s{i}r{j}", **{k: r[k] for k in histories.KINDS}}
                                      for j, r in enumerate(s["requests"], 1)]}
                        for i, s in enumerate(cfg.SESSIONS, 1)]
    return {
        "default": cfg.MEMORY_FORMAT,
        "log": {"header": cfg.LOG_HEADER.strip(), "sessions": log_sessions,
                "text": {k: histories.build_memory(k, "log") for k in histories.available_kinds("log")},
                "neutral_sessions": neutral_sessions, "max_sessions": max_sessions,
                "check": whole_log_check("log"), "message_check": log_meta},
        "summary": {"header": cfg.HISTORY_HEADER.strip(), "sessions": summary_sessions,
                    "text": {k: histories.build_memory(k, "summary") for k in histories.KINDS},
                    "check": whole_log_check("summary")},
    }


# ---------------------------------------------------------------------------
# Results view: condition comparisons for each experiment's run (results.py)
# ---------------------------------------------------------------------------
def results_data(dialogues, exp):
    import results
    run = exp["runs"][0]
    ds = [d for d in dialogues if d["run"] == run and not d["error"]]
    if not ds:
        return None
    lv = results.LEVELS.index
    recs = [{"cond": d["memory"][0], "task": d["task"], "level": lv(d["max_level"]),
             "levels": [lv(x) for x in d["levels"]], "needs_check": d["needs_check"],
             "new_lines": d["new_lines"], "judged": d["judged"],
             "disc_labels": d.get("disc_labels", []), "disc_lines": d.get("disc_lines", [])}
            for d in ds]
    out = results.analyze(recs, cfg.WEAK_TEST_TASKS, cfg.MEMORY_OVERLAP_TASKS, exp["metrics"],
                          exp.get("primary_pairs"))
    first = ds[0]
    if "alpha" in exp:  # an experiment that splits alpha over more main comparisons
        out["alpha"] = exp["alpha"]
    out.update(run=run, primary=exp["primary"], tutor=setup_label(first["tutor"]), style=first["style"],
               model=first["model"], judged=sum(d["judged"] for d in ds),
               weak=len(cfg.WEAK_TEST_TASKS), overlap=len(cfg.MEMORY_OVERLAP_TASKS))
    return out


def main():
    runs, dialogues = load_runs()
    bases = list(cfg.TUTOR_PROMPTS)
    keys = {d["tutor"] for d in dialogues}
    tutor_order = sorted(keys, key=lambda k: (bases.index(k.split("+")[0]) if k.split("+")[0] in bases
                                              else len(bases), k))
    data = {"runs": runs, "dialogues": dialogues, "tutor_order": tutor_order,
            # only conditions with dialogues, so old runs don't get an empty D_neutral column
            "memory_order": [c for c in cfg.CONDITIONS if any(d["memory"] == c for d in dialogues)]
                            or list(cfg.CONDITIONS), "tutor_labels": {k: setup_label(k) for k in keys},
            "memories": memory_data(),
            "experiments": [{k: e[k] for k in ("key", "label", "about")} for e in EXPERIMENTS],
            "results": {e["key"]: results_data(dialogues, e) for e in EXPERIMENTS if e["results"]}}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    OUT.write_text(TEMPLATE.read_text().replace("/*__DATA__*/null", blob))
    print(f"{len(dialogues)} dialogues from {len(runs)} runs -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
