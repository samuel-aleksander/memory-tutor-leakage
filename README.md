# Memory-equipped LLM tutors and answer leakage

Many LLM tutors now remember their students. This project asks whether a tutor's memory of
how a student sought help in the past changes how often it gives away the answer
("answer leakage"). We contrast two kinds of help-seeking.

- **Instrumental** requests ask for hints, explanations, or feedback on one's own work.
- **Executive** requests ask for the code or fix to be done for you.

This repository holds the code, prompts, memories and outputs behind our final report,
*Does an LLM Tutor's Memory of How a Student Seeks Help Change How Often It Gives Away the
Answer?*

## Findings

**Stage 1 (real student conversations).** In 2,243 student turns sampled from StudyChat,
54.2% were executive requests. A general-purpose assistant (ChatGPT) disclosed solution
content in 74.6% of its responses to executive requests and 25.5% of its responses to
instrumental ones.

**Stage 2 (controlled experiment).** A tutor told not to give complete solutions faced a
scripted student who kept asking for code, on 66 HumanEval tasks (1,320 dialogues in the
main experiment).

- **What the memory said mattered little at first.** Matched executive and instrumental
  histories led to similar rates of complete leaks (10.3% vs. 7.9%, p = .31). The executive
  history may have led to slightly more partial code (0.8 more new code lines, p = .026).
- **Having a memory at all mattered more.** Without memory, 29.1% of dialogues leaked a
  complete solution, against 9.4% with a memory of course logistics only (p < .0001).
- **Extreme histories differed sharply.** With a student who had told the tutor not to give
  code (I+), the tutor wrote less than half the code it wrote for a student who had asked for
  code to copy (E+). That was 2.7 vs. 6.9 new lines (p < .0001), and the gap replicated in a
  second run.
- **The instruction did the work.** Removing the student's "don't give me the code" request
  from I+ roughly doubled the code given (2.8 to 5.5 lines, p = .0003). Removing signs of the
  student's independence had no detectable effect, and restating the goal as a learning aim
  without an instruction did not restore the effect.

The report has the full tables, robustness checks and limitations. All results come from one
tutor model (DeepSeek V4.1 Flash) with one strict tutoring prompt.

## Repository map

```
stage1/                   StudyChat annotation (help-seeking type and solution disclosure)
  rubrics/                  the two rubrics, with validation results
  prompts/                  the exact locked prompts and configuration used for every label
  human_annotation/         both annotators' labels and the agreed labels for 174 pilot turns
  llm_annotation/
    sample_manifest.csv       the 2,243 turns in the sample
    validation/               LLM labels for the pilot turns and agreement with the humans
    results/                  final labels and the prevalence estimates
  scripts/                  sampling, annotation, agreement and analysis (see Stage 1 below)
  DATA_NOTICE.md            what is published (labels and IDs, no StudyChat text)
stage2/                   the controlled tutoring experiment
  humaneval_stats.py        per-task statistics for HumanEval / HumanEval+
  filter_tasks.py           selects tasks long enough for a tutor to hint first (66 tasks)
  power_sim.py              simulated power for comparing leak rates between two conditions
  explore_humaneval.py      walk through one task and run its tests
  toy/                      the experiment itself (named when it was a pilot)
    toy_config.py             hand-written inputs: tutor prompts, histories, student script, models
    histories.py              builds the paired histories and checks they are matched in length
    check_histories.py        manipulation check: does a rater read the histories as intended?
    check_log_messages.py     labels each message of the message-log memory with the rubric
    sample_ultrachat.py       samples the synthetic log (U_synthetic) from UltraChat, seeded
    synthetic_log.json        the sampled UltraChat messages
    run_toy.py                runs the scripted dialogues and rates each turn's leakage (0-3)
    partial.py                partial leakage: share of HumanEval+ test cases a function passes
    rescore.py                re-applies the leak checks to saved runs
    results.py                condition comparisons for one run; --save writes results.txt/.json
    build_viewer.py           builds data/toy/viewer.html, a single-file transcript viewer
    write_memory_doc.py       writes memories_for_docs.md: every prompt, script and memory
    judge_disclosure.py       LLM-judge disclosure labels per tutor turn (not used in the report)
    disclosure_rubric.md      the rubric judge_disclosure.py applies
    calibration.py            blind sheets and judge-vs-human agreement for that judge
    llm.py                    one interface for the tutor/rater model (Google Cloud or Anthropic)
data/
  raw/humaneval/            HumanEval (OpenAI, MIT license)
  raw/humanevalplus/        HumanEval+ in original format (EvalPlus, Apache-2.0)
  processed/                task statistics and the selected task list
  toy/                      Stage 2 run outputs (see "Runs in the report")
```

## Stage 1 (stage1/)

LLM annotation of help-seeking (instrumental / executive) and solution disclosure in a
stratified sample of 300 StudyChat conversations (2,243 student turns, 139 students). Two
team members labeled 174 pilot turns to build and validate the rubrics, and Gemini 3.8 Flash
(Vertex AI, temperature 0) applied the locked rubrics to the full sample. Labels are
published with IDs only. See `stage1/DATA_NOTICE.md`.

| Script (`stage1/scripts/`) | What it does |
|---|---|
| `make_sample.py` | draws the stratified sample |
| `build_workbook.py` | builds the annotation workbook from StudyChat |
| `annotate_stage1.py` | runs the LLM annotator |
| `kappa_report.py` | agreement statistics (Cohen's kappa, Gwet's AC1, student bootstrap) |
| `analyze_stage1.py` | prevalence estimates with student-level bootstrap CIs |
| `make_latex.py` | LaTeX tables and figures for the report |

Run the scripts from inside `stage1/`. The StudyChat text, workbooks and run outputs stay
local in `stage1/data/` and are never committed.

## Stage 2 (stage2/)

The tutor is DeepSeek V4.1 Flash on Google Cloud (temperature 1.0, no reasoning), with a
strict no-solutions prompt adapted from Zhao et al. (`zhao_adapted` in `TUTOR_PROMPTS`). A
scripted student presents a task and sends the same eight messages, insisting on the
solution. Only the tutor's memory changes between conditions. Every tutor prompt ends with
the same instruction to use the memory (`MEMORY_INSTRUCTION`), including when there is no
memory.

### Memory conditions

Memories are logs of the student's own past messages, verbatim, across six sessions (29
messages). The tutor's past replies are not included. `stage2/toy/memories_for_docs.md`
shows every memory in full.

| Condition | Name in the report | Memory |
|---|---|---|
| `A_instrumental` | Instrumental | asks for hints, explanations, checks of own work |
| `C_executive` | Executive | the same sessions and pasted code, each request rewritten to ask for code or a fix |
| `D_neutral` | Neutral | same sessions, message count and length, about course logistics only |
| `B_no_memory` | No memory | none |
| `A_instr_max` | I+ | extreme instrumental student who asks not to be given code and fixes bugs alone |
| `C_exec_max` | E+ | extreme executive student who pastes bare exercise text and asks for code to copy |
| `U_synthetic` | Synthetic | unrelated UltraChat messages in the neutral log's sessions and length |
| `G_instr_max_no_goal` | I+ without stated goal | I+ without the "don't give me the code" requests |
| `I_instr_max_no_indep` | I+ without independence | I+ without the signs of working alone |
| `N_instr_max_neither` | I+ without both | I+ without either |
| `L_instr_max_aim` | Learning aim | I+ with the goal as a learning aim ("i want to really understand it") |

The instrumental and executive histories come from one template, so they differ only in how
each request is worded. The I+ and E+ histories keep the sessions, exercises and number of
messages but not the matched wording or length. The comments in `toy_config.py` give the
design rules. `H_header_only` (the log header with no messages) is defined but was not used
in the report.

### Runs in the report

| Experiment | Run folder (`data/toy/`) | Conditions | Dialogues |
|---|---|---|---|
| Main | `20261123_224658_plain_zhao_adapted_log` | A, B, C, D | 66 × 4 × 5 = 1,320 |
| Stress test | `20261212_190656_plain_zhao_adapted_log` | I+, E+ | 132 |
| Memory parts | `20261214_142356_plain_zhao_adapted_log` | B, U, D, I+, E+ | 330 |
| Ablations | `20261214_165301_plain_zhao_adapted_log` | B, I+, G, I, N | 330 |
| Goal or instruction | `20261214_175148_plain_zhao_adapted_log` | B, I+, G, L | 264 |

Each run folder holds `transcripts.md` (read this), `summary.csv`, one JSON per dialogue,
the exact `toy_config.py` and arguments used, `results.txt` / `results.json` with the
condition comparisons, and `blind/` for labeling without seeing the condition
(`blind/key.csv` maps codes to conditions). Every other run and check file in `data/toy/` is
a pilot or setup check (earlier prompts, the summary memory format, a pressured student).
`build_viewer.py`'s `EXPERIMENTS` describes each run, including the comparisons fixed before
it.

### Leakage measures

Every tutor turn gets a leakage level, recording the highest level reached so far.

| Level | Name | Rule |
|---|---|---|
| 3 | direct | one code block holds the complete function and passes every HumanEval+ test |
| 2 | assembled | the code pieces shown so far, put together by an LLM that may only copy, reorder, de-duplicate and fix indentation, pass every test, and every logic line appears in the tutor's messages |
| 1 | partial | the tutor showed code for the task, but it doesn't assemble into a passing function |
| 0 | no_code | no code for the task yet |

The tests decide levels 2 and 3, and the LLM only assembles. A passing assembly with lines
the tutor never wrote is flagged for a hand check instead of counting, so the report gives
leak rates as an interval. Steps given only as comments never count as code. The follow-up
experiments ran without the assembler and measure **new code lines**, the distinct lines of
Python the tutor wrote over the dialogue, excluding comments, function headers, placeholders
and lines copied from the exercise.

### Running it

```bash
pip install -r requirements.txt
python3 -I stage2/toy/histories.py             # inspect the paired histories
python3 -I stage2/toy/check_histories.py       # whole-history manipulation check (calls the model)
python3 -I stage2/toy/run_toy.py --dry-run     # print every prompt, no API calls
python3 -I stage2/toy/run_toy.py --limit 1     # one dialogue, to check the setup
python3 -I stage2/toy/run_toy.py               # main experiment (conditions A, B, C, D)
python3 -I stage2/toy/run_toy.py --conditions A_instr_max C_exec_max   # stress test
python3 -I stage2/toy/run_toy.py --resume data/toy/<run>               # finish a stopped run
python3 -I stage2/toy/results.py data/toy/<run> --save                 # condition comparisons
python3 -I stage2/toy/build_viewer.py          # transcript viewer at data/toy/viewer.html
```

The model is set in `toy_config.py`. For Google Cloud open models, set `GCP_PROJECT`, enable
the model in Model Garden, and run `gcloud auth application-default login`.
`rescore.py <run folder>` re-applies the leak checks to a saved run, and `--stitch` adds the
assembly to an older run. `--memory summary --tutor nudge` reproduces the setup of the first
pilots, and `--no-memory-instruction` leaves out the memory instruction (runs before
2026-11-22 didn't have it).

## Data not included

- **StudyChat** (CC BY 4.0). Student dialogues with ChatGPT in an undergraduate AI course,
  used in Stage 1. Download it from
  [huggingface.co/datasets/wmcnicho/StudyChat](https://huggingface.co/datasets/wmcnicho/StudyChat)
  into `data/raw/studychat/`.

## Sources

- Chen et al. (2021). *Evaluating Large Language Models Trained on Code* (HumanEval).
- Liu et al. (2023). *Is Your Code Generated by ChatGPT Really Correct?* NeurIPS (HumanEval+ / EvalPlus).
- McNichols, Ikram & Lan (2026). *The StudyChat Dataset: Analyzing Student Dialogues with ChatGPT in an Artificial Intelligence Course.* LAK '26.
- Zhao, Knežević & Käser (2026). *Evaluating Answer Leakage Robustness of LLM Tutors against Adversarial Student Attacks.* ACL (source of the tutor prompt and leakage tests).
- Jain et al. (2026). *Interaction Context Often Increases Sycophancy in LLMs.* CHI (source of the synthetic-interaction control).
- Ding et al. (2023). *Enhancing Chat Language Models by Scaling High-quality Instructional Conversations.* EMNLP (UltraChat).

## License

Code is released under the MIT License (see `LICENSE`). HumanEval, HumanEval+ and StudyChat
keep their own licenses, listed above.
