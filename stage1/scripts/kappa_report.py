"""Validation of the locked rubrics against the pilot human labels.

Inputs (in the repository, IDs and labels only):
  human_annotation/human_labels.csv           both annotators' labels and agreed labels, rounds 1-3
                                   (rounds 1-2: both dimensions; round 3: disclosure only)
  llm_annotation/validation/llm_labels.csv  LLM labels for the same turns

Reports, per set: agreement between annotators, and between the LLM and the agreed labels
and each annotator: percent agreement, Cohen's kappa, Gwet's AC1 (q = number of rubric
categories). 95% CIs for kappa: percentile bootstrap resampling students (2,000 replicates).
Round 3 was not used to develop the prompts, so it is a held-out check for disclosure.

Usage (repository root): python3 scripts/kappa_report.py
"""
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score

OUT = Path('llm_annotation/validation')
h = pd.read_csv('human_annotation/human_labels.csv')
llm = pd.read_csv(OUT / 'llm_labels.csv')
CATS = {'help': ['instrumental', 'executive', 'mixed', 'unclear', 'not a request'],
        'disclosure': ['disclosure', 'no disclosure', 'unclear', 'not applicable']}

def ac1(a, b, cats):
    pa = (a == b).mean(); pi = [((a == c).mean() + (b == c).mean()) / 2 for c in cats]
    pe = sum(p * (1 - p) for p in pi) / (len(cats) - 1)
    return (pa - pe) / (1 - pe)

rng = np.random.default_rng(0)
rows = []
for task in CATS:
    t = h[h[f'{task}_round'].notna()][['turn_id', 'userId']].copy()
    t['round'] = h[f'{task}_round']
    t['a1'], t['a2'], t['gold'] = h[f'{task}_annotator_1'], h[f'{task}_annotator_2'], h[f'{task}_agreed']
    t['llm'] = t.turn_id.map(llm[llm.task == task].set_index('turn_id').label.str.lower())
    sets = {'rounds 1-2': t[t['round'].isin([1, 2])], 'round 1': t[t['round'] == 1], 'round 2': t[t['round'] == 2]}
    if task == 'disclosure':
        sets['round 3 (held out)'] = t[t['round'] == 3]
    for set_name, s in sets.items():
        for x, y, name in [('a1', 'a2', 'Annotator 1 vs 2'), ('llm', 'gold', 'LLM vs agreed'),
                           ('llm', 'a1', 'LLM vs annotator 1'), ('llm', 'a2', 'LLM vs annotator 2')]:
            m = s[x].notna() & s[y].notna()
            if not m.any(): continue
            sm = s[m]; users = sm.userId.unique(); groups = {u: g for u, g in sm.groupby('userId')}
            boots = []
            for _ in range(2000):
                bs = pd.concat([groups[u] for u in rng.choice(users, len(users))])
                if bs[x].nunique() > 1 or bs[y].nunique() > 1:
                    boots.append(cohen_kappa_score(bs[x], bs[y]))
            boots = np.array([v for v in boots if not np.isnan(v)])
            rows.append({'task': task, 'set': set_name, 'comparison': name, 'n': int(m.sum()), 'students': len(users),
                         'agreement': (sm[x] == sm[y]).mean(), 'kappa': cohen_kappa_score(sm[x], sm[y]),
                         'kappa_ci_low': np.percentile(boots, 2.5), 'kappa_ci_high': np.percentile(boots, 97.5),
                         'gwet_ac1': ac1(sm[x], sm[y], CATS[task])})
    s = t[t['gold'].notna()]
    pd.crosstab(s.gold, s.llm, rownames=['agreed (rows) vs LLM (columns)'], colnames=['llm']).to_csv(OUT / f'{task}_llm_vs_agreed.csv')

r = pd.DataFrame(rows).round(3)
r.to_csv(OUT / 'kappa_report.csv', index=False)
print(r.to_string(index=False))
