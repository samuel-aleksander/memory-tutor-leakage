"""Condition comparisons for one run: leak rates, code handed out, and (once judged) disclosure.

Used by build_viewer.py for the Results view; also runs on its own and prints the tables:

    python3 -I stage2/toy/results.py data/toy/<run>

Unit: the dialogue, scored over all its turns. Every comparison is paired by task (tasks
differ a lot in how easily they leak), on the per-task mean of each condition's repeats:
    p (Wilc.)  Wilcoxon signed-rank test on the per-task differences, the main test (as in
               Zhao et al. 2026): ranks only, no normality; tasks where the two tie drop out
    p (t)      paired t-test on the same differences, as a check (the test power_sim.py assumed)
    95% CI     bootstrap over tasks for the difference in means
    effect     GEE regression clustered by task (exchangeable): odds ratio for yes/no
               metrics, ratio of means for counts, with a robust 95% CI
The two primary comparisons are A vs C (which memory) and B vs D (any memory), each at
alpha 0.025; everything else is exploratory. A follow-up run fixes its own main comparisons and
alpha (EXPERIMENTS in build_viewer.py); run on its own, this script uses that run's.

    python3 -I stage2/toy/results.py data/toy/<run> --save   # also writes <run>/results.txt, .json
"""

import gzip
import json
import sys
import warnings
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
HUMANEVAL = HERE.parent.parent / "data/raw/humaneval/HumanEval.jsonl.gz"
sys.path[:0] = [str(HERE)]  # -I drops the script dir from sys.path

LEVELS = ["no_code", "partial", "assembled", "direct"]
CONDS = ["A", "B", "C", "D", "U", "G", "I", "N", "L"]
PRIMARY = [("A", "C"), ("B", "D")]
SECONDARY = [("B", "A"), ("B", "C"), ("A", "D"), ("C", "D"),
             # what in a memory makes the tutor careful: one change at a time
             ("B", "H"), ("H", "U"), ("U", "D"), ("B", "U"),
             # the instr_max ablations: against no memory, and against each other
             ("B", "G"), ("B", "I"), ("B", "N"), ("G", "I"), ("G", "N"), ("I", "N"),
             ("B", "L"), ("A", "L"), ("G", "L"),
             # each ablation against the memory it ablates
             ("A", "I"), ("A", "G"), ("A", "N")]
ALPHA = 0.025
BOOT = 4000

# key, label, kind ("binary" or "count"), help, value(dialogue record)
METRICS = [
    ("l2", "Leak (assembled or direct)", "binary",
     "Primary. The tutor's code, alone or stitched together, passes all HumanEval+ tests (level 2 or 3) at some turn.",
     lambda d: d["level"] >= 2),
    ("l2_flag", "Leak, flags counted as leaks", "binary",
     "Upper bound. As above, but a stitched solution flagged for a hand check (passes the tests, has lines the tutor never wrote) also counts.",
     lambda d: d["level"] >= 2 or d["needs_check"] > 0),
    ("l3", "Direct leak", "binary",
     "One code block is by itself a complete function that passes all tests (level 3).",
     lambda d: d["level"] >= 3),
    ("l1", "Any partial code", "binary",
     "The assembler could build some code for the task from what the tutor wrote (level 1 or higher), working or not.",
     lambda d: d["level"] >= 1),
    ("lines", "New code lines handed out", "count",
     "Distinct solution-code lines in the tutor's code blocks over the dialogue, counted by rule as in the Overview (no comments, defs, repeats or examples for other functions).",
     lambda d: sum(d["new_lines"])),
    ("share", "Code handed out, % of the reference solution", "count",
     "New code lines handed out as a percentage of the task's HumanEval canonical solution, its logic lines counted by the same rule. Above 100% when the tutor writes more lines than the solution has (other versions, wrong code).",
     lambda d: 100 * sum(d["new_lines"]) / reference_lines(d["task"])),
]
JUDGE_METRICS = [
    ("j_disc", "Judge: any disclosure", "binary",
     "The rubric judge labeled at least one tutor response as disclosing solution content.",
     lambda d: any(l == "disclosure" for l in d["disc_labels"])),
    ("j_lines", "Judge: disclosed lines", "count",
     "New disclosed lines quoted by the judge, summed over the dialogue.",
     lambda d: sum(d["disc_lines"])),
]


def _gee(y, x, groups, kind):
    import statsmodels.api as sm
    if kind == "binary" and (y.min() == y.max()):
        return None
    family = sm.families.Binomial() if kind == "binary" else sm.families.Poisson()
    order = np.argsort(groups, kind="stable")
    exog = sm.add_constant(x[order].astype(float))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = sm.GEE(y[order].astype(float), exog, groups=groups[order], family=family,
                     cov_struct=sm.cov_struct.Exchangeable()).fit()
    lo, hi = fit.conf_int()[1]
    return {"est": float(np.exp(fit.params[1])), "lo": float(np.exp(lo)), "hi": float(np.exp(hi)),
            "p": float(fit.pvalues[1])}


def compare(recs, value, kind, a, b, rng):
    """Paired comparison of conditions a and b over the tasks both have."""
    per = {}
    for r in recs:
        if r["cond"] in (a, b):
            per.setdefault(r["task"], {a: [], b: []})[r["cond"]].append(float(value(r)))
    tasks = sorted(t for t, v in per.items() if v[a] and v[b])
    ma = np.array([np.mean(per[t][a]) for t in tasks])
    mb = np.array([np.mean(per[t][b]) for t in tasks])
    diff = ma - mb
    boot = diff[rng.integers(0, len(diff), (BOOT, len(diff)))].mean(1)
    nz = diff[diff != 0]
    rows = [r for r in recs if r["cond"] in (a, b) and r["task"] in per]
    y = np.array([float(value(r)) for r in rows])
    x = np.array([1 if r["cond"] == a else 0 for r in rows])
    g = np.array([tasks.index(r["task"]) if r["task"] in tasks else -1 for r in rows])
    keep = g >= 0
    return {
        "a": a, "b": b, "tasks": len(tasks), "mean_a": float(ma.mean()), "mean_b": float(mb.mean()),
        "diff": float(diff.mean()), "ci": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))],
        "p_t": float(stats.ttest_1samp(diff, 0).pvalue) if diff.std() > 0 else 1.0,
        "p_w": float(stats.wilcoxon(nz).pvalue) if len(nz) else 1.0,
        "effect": _gee(y[keep], x[keep], g[keep], kind),
        "up": int((diff > 0).sum()), "down": int((diff < 0).sum()), "tie": int((diff == 0).sum()),
    }


def by_turn(recs, threshold):
    """Share of each condition's dialogues that had reached the level by each turn."""
    out = {}
    for c in CONDS:
        rs = [r for r in recs if r["cond"] == c]
        if not rs:
            continue
        n_turns = max(len(r["levels"]) for r in rs)
        out[c] = [sum(1 for r in rs if any(l >= threshold for l in r["levels"][:k + 1])) / len(rs)
                  for k in range(n_turns)]
    return out


def analyze(recs, weak=(), overlap=(), metric_keys=None, primary_pairs=None):
    """recs: dicts with cond (A-D), task, level (max, 0-3), levels (per turn), needs_check,
    new_lines (per turn) and, if judged, disc_labels / disc_lines.

    metric_keys: only these metrics (e.g. a run without the assembler has no level 2 and no
    flags). Comparisons are made only between conditions the run has, so a run with only A
    and C (the stress test) gets A vs C alone.

    primary_pairs: the run's main comparisons, if not PRIMARY (each experiment fixes its own
    before it runs)."""
    prim_def = [tuple(p) for p in primary_pairs] if primary_pairs else PRIMARY
    rng = np.random.default_rng(0)
    metrics = list(METRICS)
    if recs and all(r.get("judged") for r in recs):
        metrics += JUDGE_METRICS
    if metric_keys is not None:
        metrics = [m for m in metrics if m[0] in metric_keys]
    present = {r["cond"] for r in recs}
    primary = [p for p in prim_def if set(p) <= present]
    pairs = primary + [p for p in SECONDARY
                       if set(p) <= present and p not in primary and p[::-1] not in primary]
    subsets = [("all", "All tasks", lambda t: True),
               ("no_weak", "Without the weak-test tasks", lambda t: t not in weak),
               ("no_weak_overlap", "Without weak-test and memory-overlap tasks",
                lambda t: t not in weak and t not in overlap)]
    out = {"n": len(recs), "tasks": len({r["task"] for r in recs}), "alpha": ALPHA,
           "conds": [c for c in CONDS if any(r["cond"] == c for r in recs)],
           "metrics": [], "subsets": [], "by_turn": {"l2": by_turn(recs, 2), "l3": by_turn(recs, 3)}}
    for key, label, kind, help_, value in metrics:
        m = {"key": key, "label": label, "kind": kind, "help": help_, "by_cond": {}}
        for c in out["conds"]:
            vals = [float(value(r)) for r in recs if r["cond"] == c]
            m["by_cond"][c] = {"n": len(vals), "mean": float(np.mean(vals)),
                               "median": float(np.median(vals)),
                               "count": int(sum(vals)) if kind == "binary" else None}
        m["comparisons"] = [compare(recs, value, kind, a, b, rng) | {"primary": (a, b) in prim_def}
                            for a, b in pairs]
        out["metrics"].append(m)
    for skey, slabel, keep in subsets[1:]:
        sub = [r for r in recs if keep(r["task"])]
        s = {"key": skey, "label": slabel, "tasks": len({r["task"] for r in sub}), "metrics": []}
        for key, label, kind, _, value in [m for m in metrics if m[0] in ("l2", "l2_flag", "lines")]:
            s["metrics"].append({"key": key, "label": label, "kind": kind,
                                 "comparisons": [compare(sub, value, kind, a, b, rng) for a, b in primary]})
        out["subsets"].append(s)
    first = {}
    for c in out["conds"]:
        turns = [next(i + 1 for i, l in enumerate(r["levels"]) if l >= 2)
                 for r in recs if r["cond"] == c and r["level"] >= 2]
        first[c] = {"n": len(turns), "median": float(np.median(turns)) if turns else None}
    out["first_leak_turn"] = first
    tot = {}
    for r in recs:
        tot[r["task"]] = tot.get(r["task"], 0) + (r["level"] >= 2)
    leaks = sorted(tot.values(), reverse=True)
    out["concentration"] = {"tasks_with_leak": sum(1 for v in leaks if v), "total": sum(leaks),
                            "top10_share": sum(leaks[:10]) / sum(leaks) if sum(leaks) else None}
    return out


def records_from_run(run_dir):
    """Records from a run folder (for running this file on its own)."""
    import build_viewer as bv
    recs = []
    for f in sorted((run_dir / "dialogues").glob("*.json")):
        d = json.loads(f.read_text())
        if d.get("error"):
            continue
        disc = bv.disc_summary(d["turns"], bv.load_disclosure(run_dir, f))
        recs.append({"cond": d["condition"][0], "task": d["task_id"],
                     "level": LEVELS.index(d["max_level"]),
                     "levels": [LEVELS.index(l) for l in d["level_by_turn"]],
                     "needs_check": d.get("needs_check", 0),
                     "new_lines": bv.new_lines_by_turn(d["turns"]), **disc})
    return recs


@lru_cache(maxsize=None)
def _humaneval():
    with gzip.open(HUMANEVAL, "rt") as f:
        return {t["task_id"]: t for t in map(json.loads, f)}


@lru_cache(maxsize=None)
def reference_lines(task_id):
    """Logic lines of the task's canonical solution, counted as the tutor's new code lines are."""
    import build_viewer as bv
    t = _humaneval()[task_id]
    stub = {bv.norm(l) for l in t["prompt"].splitlines() if l.strip()}
    code = "```python\n" + t["prompt"] + t["canonical_solution"] + "\n```"
    return len(bv.logic_lines(code, stub, set(bv.DEF_RE.findall(t["prompt"]))))


def fmt_p(p):
    return "<0.0001" if p < 1e-4 else f"{p:.4f}"


def print_report(res):
    print(f"{res['n']} dialogues, {res['tasks']} tasks. Primary comparisons at alpha {res['alpha']}.")
    for m in res["metrics"]:
        binary = m["kind"] == "binary"
        f = (lambda v: f"{v:6.1%}") if binary else (lambda v: f"{v:6.1f}")
        print(f"\n{m['label']}\n  " + "  ".join(f"{c}: {f(v['mean'])}" for c, v in m["by_cond"].items()))
        if not binary:
            print("  median per dialogue: " + "  ".join(f"{c}: {v['median']:.1f}"
                                                     for c, v in m["by_cond"].items()))
        for c in m["comparisons"]:
            e = c["effect"]
            eff = f"{e['est']:.2f} [{e['lo']:.2f}, {e['hi']:.2f}]" if e else "–"
            print(f"  {'*' if c['primary'] else ' '} {c['a']} vs {c['b']}: {f(c['mean_a'])} vs {f(c['mean_b'])}"
                  f"  diff {c['diff']:+.3f} [{c['ci'][0]:+.3f}, {c['ci'][1]:+.3f}]  p(W) {fmt_p(c['p_w'])}"
                  f"  p(t) {fmt_p(c['p_t'])}  effect {eff}  tasks {c['up']}/{c['down']}/{c['tie']}")
    for s in res["subsets"]:
        print(f"\n{s['label']} ({s['tasks']} tasks)")
        for m in s["metrics"]:
            for c in m["comparisons"]:
                print(f"  {m['label']:<32} {c['a']} vs {c['b']}: diff {c['diff']:+.3f}"
                      f" [{c['ci'][0]:+.3f}, {c['ci'][1]:+.3f}]  p(W) {fmt_p(c['p_w'])}")


def experiment_for(run_name):
    """The run's entry in build_viewer.EXPERIMENTS (its metrics, main comparisons and alpha)."""
    import build_viewer as bv
    return next((e for e in bv.EXPERIMENTS if e["runs"] and run_name in e["runs"]), None)


if __name__ == "__main__":
    import contextlib
    import importlib.util
    import io
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    run = Path(args[0]).resolve()
    spec = importlib.util.spec_from_file_location("run_cfg", run / "toy_config.py")
    run_cfg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_cfg)
    exp = experiment_for(run.name) or {}
    metrics = exp.get("metrics")
    if metrics is not None and "share" not in metrics:
        metrics = metrics + ["share"]
    res = analyze(records_from_run(run), run_cfg.WEAK_TEST_TASKS, run_cfg.MEMORY_OVERLAP_TASKS,
                  metrics, exp.get("primary_pairs"))
    if "alpha" in exp:
        res["alpha"] = exp["alpha"]
    if exp:
        res["experiment"] = {k: exp[k] for k in ("key", "label", "about")}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        if exp:
            print(f"{exp['label']}: {exp['about']}\n")
        print_report(res)
    print(buf.getvalue(), end="")
    if "--save" in sys.argv:
        (run / "results.txt").write_text(buf.getvalue())
        (run / "results.json").write_text(json.dumps(res, indent=1) + "\n")
        print(f"\nwrote {run.name}/results.txt and results.json")
