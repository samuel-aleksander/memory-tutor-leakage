"""Stage 1 analysis: help-seeking and disclosure in the 300-conversation sample.

Reads data/stage1_annotation/final_labels.csv (agreed human label where present, otherwise
the locked LLM label) and writes aggregate tables only (no text) to llm_annotation/results/ (including labels.csv: IDs and final labels, no text).
95% CIs: percentile bootstrap resampling students (2,000 replicates, seed 0), because turns
from the same student are not independent. Every statistic is computed from per-student
counts, so each replicate just resamples rows of the per-student table.

Usage (repository root): python3 scripts/analyze_stage1.py [--allow-missing]
"""
import json, sys
from pathlib import Path
import numpy as np
import pandas as pd

OUT = Path('llm_annotation/results'); OUT.mkdir(parents=True, exist_ok=True)
d = pd.read_csv('data/stage1_annotation/final_labels.csv')
missing = (d.help_source == 'missing') | (d.disclosure_source == 'missing')
if '--allow-missing' in sys.argv: d = d[~missing]
else: assert not missing.any(), f'{missing.sum()} unlabelled turns remain'
HELP = ['Instrumental', 'Executive', 'Mixed', 'Unclear', 'Not a request']
d.drop(columns=['sheet_row'], errors='ignore').to_csv(OUT / 'labels.csv', index=False)
d['request'] = d.help_label != 'Not a request'
d['exec'] = d.help_label.isin(['Executive', 'Mixed'])            # asks the assistant to produce work
d['disc'] = d.disclosure_label == 'Disclosure'
d['eval'] = d.disclosure_label.isin(['Disclosure', 'No Disclosure'])

# per-student counts
cnt = pd.DataFrame({'turns': d.groupby('userId').size()})
for lab in HELP: cnt[f'h_{lab}'] = d[d.help_label == lab].groupby('userId').size()
cnt['req'] = d[d.request].groupby('userId').size()
cnt['exec'] = d[d.exec].groupby('userId').size()
cnt['eval'] = d[d['eval']].groupby('userId').size()
cnt['disc'] = d[d.disc].groupby('userId').size()
for lab in ['Instrumental', 'Executive', 'Mixed']:
    s = d[d.help_label == lab]
    cnt[f'eval_{lab}'] = s[s['eval']].groupby('userId').size(); cnt[f'disc_{lab}'] = s[s.disc].groupby('userId').size()
cnt = cnt.fillna(0)

def stats(c):
    r = {f'% of student turns: {lab}': c[f'h_{lab}'].sum() / c.turns.sum() for lab in HELP}
    r['% of help requests that are Executive or Mixed'] = c.exec.sum() / c.req.sum()
    r['% Disclosure (of responses labelled Disclosure / No Disclosure)'] = c.disc.sum() / c['eval'].sum()
    for lab in ['Instrumental', 'Executive', 'Mixed']:
        r[f'% Disclosure after {lab} request'] = c[f'disc_{lab}'].sum() / c[f'eval_{lab}'].sum() if c[f'eval_{lab}'].sum() else np.nan
    r['% of students with >=1 Executive/Mixed request'] = (c.exec > 0).mean()
    r['% of students who received >=1 Disclosure'] = (c.disc > 0).mean()
    r['Median per-student % of requests Executive/Mixed'] = (c.exec / c.req)[c.req > 0].median()
    r['Median per-student % Disclosure'] = (c.disc / c['eval'])[c['eval'] > 0].median()
    return r

point = stats(cnt)
rng = np.random.default_rng(0)
boot = pd.DataFrame([stats(cnt.iloc[rng.integers(0, len(cnt), len(cnt))]) for _ in range(2000)])
R = pd.DataFrame({'estimate': pd.Series(point), 'ci_low': boot.quantile(.025), 'ci_high': boot.quantile(.975)}) * 100
R.index.name = 'metric'
R = R.round(1); R.to_csv(OUT / 'summary.csv')

def group_table(col):
    return d.groupby(col).apply(lambda s: pd.Series({
        'student_turns': len(s), 'students': s.userId.nunique(),
        'pct_executive_or_mixed_of_requests': 100 * s.exec[s.request].mean(),
        'pct_disclosure': 100 * s.disc[s['eval']].mean()}), include_groups=False).round(1)
by_assignment, by_semester = group_table('topic'), group_table('semester')
by_assignment.to_csv(OUT / 'by_assignment.csv'); by_semester.to_csv(OUT / 'by_semester.csv')

share = (cnt.exec / cnt.req)[cnt.req >= 5]
meta = {'turns': len(d), 'conversations': int(d.chatId.nunique()), 'students': int(len(cnt)),
        'label_sources': {t: d[f'{t}_source'].value_counts().to_dict() for t in ['help', 'disclosure']},
        'help_label_counts': d.help_label.value_counts().to_dict(),
        'disclosure_label_counts': d.disclosure_label.value_counts().to_dict(),
        'per_student_iqr_pct': {'exec_share': [round(100 * float((cnt.exec / cnt.req)[cnt.req > 0].quantile(q)), 1) for q in (.25, .75)],
                                'disclosure_share': [round(100 * float((cnt.disc / cnt['eval'])[cnt['eval'] > 0].quantile(q)), 1) for q in (.25, .75)]},
        'students_with_5plus_requests': int(len(share)),
        'of_those_mostly_executive_gt_50pct': int((share > .5).sum()),
        'of_those_mostly_instrumental_lt_50pct': int((share < .5).sum()),
        'bootstrap': '2000 replicates resampling students, seed 0'}
(OUT / 'meta.json').write_text(json.dumps(meta, indent=2))
print(R.to_string()); print(by_assignment.to_string()); print(by_semester.to_string()); print(json.dumps(meta, indent=2))
