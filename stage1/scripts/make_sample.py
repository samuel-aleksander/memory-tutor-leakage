"""Draw the Stage 1 proportional sample from StudyChat data.jsonl.

Combined sample = the 60 pilot conversations + new conversations, so that the
total (default 300) is allocated proportionally across semester x assignment.
Whole conversations are sampled; pilot conversations are excluded from the draw.

Usage:
  python3 make_sample.py --data path/to/data.jsonl \
      --pilot "StudyChat_Annotation_Pilot_10.xlsx" --out StudyChat_Stage1_sample.xlsx
Requires: pandas, openpyxl
"""
import argparse, hashlib, json, re
from datetime import date
import numpy as np
import pandas as pd
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

ap = argparse.ArgumentParser()
ap.add_argument('--data', required=True)
ap.add_argument('--pilot', required=True)
ap.add_argument('--out', default='StudyChat_Stage1_sample.xlsx')
ap.add_argument('--total', type=int, default=300, help='total conversations incl. pilot')
ap.add_argument('--seed', type=int, default=20261209)
a = ap.parse_args()

CHUNK = 32000  # Excel cell limit is 32,767 characters
LONG = ['prompt', 'response', 'messages', 'context_readable']

# ---------- load full dataset ----------
sha = hashlib.sha256(open(a.data, 'rb').read()).hexdigest()
full = pd.read_json(a.data, lines=True)
need = {'chatId', 'userId', 'prompt', 'response', 'messages', 'topic', 'interactionCount', 'semester'}
missing = need - set(full.columns)
assert not missing, f'data.jsonl lacks columns {missing}; columns are {list(full.columns)}'
full['messages'] = full.messages.map(lambda m: m if isinstance(m, str) else json.dumps(m, ensure_ascii=False, separators=(',', ':')))
full['interactionCount'] = pd.to_numeric(full.interactionCount)
for c in full.columns:  # nested fields (e.g. llm_label) stored as JSON text, as in the pilot
    if c != 'messages' and full[c].map(lambda v: isinstance(v, (dict, list))).any():
        full[c] = full[c].map(lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
full['turn_id'] = full.semester.astype(str) + ':' + full.chatId.astype(str) + ':' + full.interactionCount.astype(int).astype(str)
assert full.turn_id.is_unique, 'turn_id not unique'

def readable(msgs):
    m = [x for x in json.loads(msgs) if x.get('role') in ('user', 'assistant')][:-1]
    return '\n\n'.join(f"{x['role'].upper()}:\n{x['content']}" for x in m) if m else None
full['context_readable'] = full.messages.map(readable)

# ---------- conversation strata ----------
conv = (full.groupby('chatId')
        .agg(semester=('semester', 'first'), userId=('userId', 'first'), turns=('turn_id', 'size'),
             assignment=('topic', lambda s: s.value_counts().index[0] if s.notna().any() else 'none'))
        .reset_index())
conv['stratum'] = conv.semester.astype(str) + '|' + conv.assignment.astype(str)

# ---------- pilot ----------
pilot = pd.read_excel(a.pilot, sheet_name='Data and annotations')
pilot = pilot[pilot.prompt.notna()].copy()
pilot_chats = set(pilot.chatId)
assert pilot_chats <= set(conv.chatId), 'Some pilot conversations are not in data.jsonl (different release?)'

# ---------- proportional allocation of the TOTAL, minus pilot already held ----------
share = conv.stratum.value_counts(normalize=True)
raw = share * a.total
target = np.floor(raw).astype(int)
target[(raw - target).sort_values(ascending=False).index[: a.total - target.sum()]] += 1  # largest remainder
have = conv[conv.chatId.isin(pilot_chats)].stratum.value_counts().reindex(target.index, fill_value=0)
new_n = (target - have).clip(lower=0)
pool = conv[~conv.chatId.isin(pilot_chats)]
rng = np.random.default_rng(a.seed)
picked = []
for s, n in new_n.items():
    cand = pool[pool.stratum == s].chatId.to_numpy()
    n = min(n, len(cand))
    picked += list(rng.choice(np.sort(cand), size=n, replace=False))
new = full[full.chatId.isin(picked)].copy()
# shuffle conversation blocks, keep turn order inside each conversation
order = {c: i for i, c in enumerate(rng.permutation(np.sort(new.chatId.unique())))}
new = new.assign(_o=new.chatId.map(order)).sort_values(['_o', 'interactionCount']).drop(columns='_o')
new['sample_source'] = 'stage1_new'

# ---------- write workbook in the pilot format ----------
def split_long(df):
    df = df.copy(); cleaned = 0
    for col in LONG:
        if col not in df: continue
        txt = df[col].map(lambda v: v if isinstance(v, str) else (None if pd.isna(v) else str(v)))
        bad = txt.map(lambda v: isinstance(v, str) and bool(ILLEGAL_CHARACTERS_RE.search(v)))
        cleaned += int(bad.sum())
        txt = txt.map(lambda v: ILLEGAL_CHARACTERS_RE.sub('', v) if isinstance(v, str) else v)
        parts = txt.map(lambda v: [v[i:i + CHUNK] for i in range(0, len(v), CHUNK)] if isinstance(v, str) and v else [v])
        df[col] = parts.map(lambda p: p[0])
        for k in range(2, int(parts.map(len).max()) + 1):
            df[f'{col}_part{k}'] = parts.map(lambda p: p[k - 1] if len(p) >= k else None)
    return df, cleaned

pilot['sample_source'] = 'pilot'
new_x, cleaned = split_long(new)
combined = pd.concat([pilot, new_x], ignore_index=True, sort=False)
# keep pilot column order first, new columns after
cols = list(pilot.columns) + [c for c in combined.columns if c not in pilot.columns]
combined = combined[cols]

sample = conv[conv.chatId.isin(pilot_chats | set(picked))]
pop_turns = full.topic.value_counts(normalize=True)
smp_turns = full[full.chatId.isin(sample.chatId)].topic.value_counts(normalize=True)
details = [
    ('Source', 'https://huggingface.co/datasets/wmcnicho/StudyChat'), ('Source file SHA256', sha),
    ('Pilot source file SHA256 (for comparison)', '67927f73327639904c417c2f6e6200e11427920a8435b39cb7c87b5c6601e130'),
    ('Random seed', a.seed), ('Date drawn', str(date.today())),
    ('Method', f'Total of {a.total} conversations allocated proportionally (largest remainder) across semester x main assignment; '
               'pilot conversations count toward their stratum; remaining slots filled by sampling whole conversations '
               'without replacement from non-pilot conversations. Conversation blocks shuffled; turn order kept.'),
    ('Conversations: population / pilot / new / total', f'{len(conv)} / {len(pilot_chats)} / {len(picked)} / {len(sample)}'),
    ('Student turns: population / sample', f'{len(full)} / {int(sample.turns.sum())}'),
    ('Unique students: population / sample', f'{conv.userId.nunique()} / {sample.userId.nunique()}'),
    ('Cells with Excel-illegal control characters removed (new rows)', cleaned),
]
alloc = pd.DataFrame({'population_share': share, 'target': target, 'pilot_held': have, 'new_drawn': new_n,
                      'sample_share': sample.stratum.value_counts(normalize=True).reindex(share.index, fill_value=0)})
topics = pd.DataFrame({'population_turn_share': pop_turns, 'sample_turn_share': smp_turns}).fillna(0)
with pd.ExcelWriter(a.out, engine='openpyxl') as w:
    combined.to_excel(w, sheet_name='Data and annotations', index=False)
    ws = w.sheets['Data and annotations']  # text starting with '=' must stay text, not become a formula
    for row in ws.iter_rows(min_row=2):
        for c in row:
            if c.data_type == 'f': c.data_type = 's'
    pd.DataFrame(details, columns=['Metric', 'Value']).to_excel(w, sheet_name='Sample details', index=False)
    alloc.rename_axis('semester|assignment').to_excel(w, sheet_name='Allocation')
    topics.rename_axis('topic').to_excel(w, sheet_name='Topic shares')
for k, v in details[5:]: print(f'{k}: {v}')
print('Wrote', a.out)
