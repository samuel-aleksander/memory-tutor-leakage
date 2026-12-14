"""Build the Stage 1 workbook in the pilot's own layout and formatting.

Starts from the pilot workbook (all sheets, styles and labels kept), appends the
240 newly drawn conversations below the pilot rows, and rewrites Sample details.
Usage: python3 build_workbook.py PILOT.xlsx DRAWN_SAMPLE.xlsx data.jsonl OUT.xlsx
"""
import sys, json, hashlib
from copy import copy
from datetime import datetime
import pandas as pd
import openpyxl
from openpyxl.utils import get_column_letter

pilot_path, drawn_path, data_path, out_path = sys.argv[1:5]
SEED = 20261209

# ---------- data ----------
full = pd.read_json(data_path, lines=True)
sha = hashlib.sha256(open(data_path, 'rb').read()).hexdigest()
drawn = pd.read_excel(drawn_path, sheet_name='Data and annotations')
new = drawn[drawn.sample_source == 'stage1_new'].drop(columns='sample_source')
pilot_df = drawn[drawn.sample_source == 'pilot']
pilot_chats, new_chats = set(pilot_df.chatId), set(new.chatId)

wb = openpyxl.load_workbook(pilot_path)
ws = wb['Data and annotations']
headers = [c.value for c in ws[1]]
last = max(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value is not None)  # 394
assert last == 1 + len(pilot_df), (last, len(pilot_df))

# extra columns needed by new rows (e.g. longer histories) + a sample marker
extra = [c for c in new.columns if c not in headers and not c.startswith(('pilot_round', 'agree', 'help_label', 'disclosure_label', 'Unnamed', 'Sam notes', 'related'))]
extra = [c for c in extra if c != 'sample_group'] + ['sample_group']
col_of = {h: i + 1 for i, h in enumerate(headers) if h is not None}
hdr_tpl = ws.cell(1, len(headers))
for name in extra:
    if name in col_of: continue
    j = ws.max_column + 1
    c = ws.cell(1, j, name); c._style = copy(hdr_tpl._style)
    ws.column_dimensions[get_column_letter(j)].width = 18
    col_of[name] = j

# mark pilot rows
for r in range(2, last + 1):
    c = ws.cell(r, col_of['sample_group'], 'pilot'); c._style = copy(ws.cell(r, 1)._style)

# append new rows, styled like the last pilot row
tpl = {j: ws.cell(last, j)._style for j in range(1, ws.max_column + 1)}
height = ws.row_dimensions[last].height
new = new.assign(sample_group='stage1_new')
for i, (_, row) in enumerate(new.iterrows()):
    r = last + 1 + i
    ws.row_dimensions[r].height = height
    for j in range(1, ws.max_column + 1):
        ws.cell(r, j)._style = copy(tpl[j])
    for name, v in row.items():
        if name not in col_of or v is None or (isinstance(v, float) and pd.isna(v)): continue
        c = ws.cell(r, col_of[name], v)
        if c.data_type == 'f': c.data_type = 's'  # text beginning with '=' stays text
end = last + len(new)
ws.auto_filter.ref = f'A1:{get_column_letter(ws.max_column)}{end}'

# ---------- Column Headers: document added columns ----------
ch = wb['Column Headers']
names = [ch.cell(r, 1).value for r in range(1, ch.max_row + 1)]
insert_at = names.index(None) + 1 if None in names else ch.max_row + 1  # before the blank line / label table
row_tpl = [copy(ch.cell(2, j)._style) for j in range(1, 4)]
for name in extra:
    if name in names: continue
    desc = ('Pilot = conversation from the 60-conversation pilot (rows 2-394); stage1_new = conversation added '
            'in the Stage 1 proportional sample.') if name == 'sample_group' else \
           f'Continuation of {name.rsplit("_part", 1)[0]}. Join the base field and numbered parts in order to recover the full value.'
    ch.insert_rows(insert_at)
    for j, v in enumerate([name, desc, 'Added'], 1):
        c = ch.cell(insert_at, j, v); c._style = row_tpl[j - 1]
    insert_at += 1

# ---------- Sample details ----------
sd = wb['Sample details']
st = {k: copy(sd.cell(*rc)._style) for k, rc in
      {'hdr': (1, 1), 'lab': (2, 1), 'num': (2, 2), 'pct': (10, 2), 'blank': (8, 1), 'date': (33, 2), 'kv': (24, 2)}.items()}
for row in sd.iter_rows(min_row=1, max_row=max(sd.max_row, 60), max_col=6):
    for c in row: c.value = None; c._style = copy(sd.cell(22, 1)._style)

conv = full.groupby('chatId').agg(semester=('semester', 'first'), userId=('userId', 'first'), turns=('prompt', 'size'),
                                  assignment=('topic', lambda s: s.value_counts().index[0])).reset_index()
groups = {'Full dataset': set(conv.chatId), 'Stage 1 (300)': pilot_chats | new_chats,
          'Pilot (60)': pilot_chats, 'New (240)': new_chats}
cols = list(groups)
def sub(ids): return conv[conv.chatId.isin(ids)], full[full.chatId.isin(ids)]

r = 1
def put(row, values, styles):
    for j, (v, s) in enumerate(zip(values, styles), 1):
        c = sd.cell(row, j, v); c._style = copy(st[s])

put(r, ['Metric'] + cols, ['hdr'] * 5); r += 1
metrics = [('Conversations', lambda c, t: len(c)), ('Student turns', lambda c, t: len(t)),
           ('Unique students', lambda c, t: c.userId.nunique()),
           ('Median student turns per conversation', lambda c, t: float(c.turns.median())),
           ('Shortest conversation (student turns)', lambda c, t: int(c.turns.min())),
           ('Longest conversation (student turns)', lambda c, t: int(c.turns.max()))]
for name, f in metrics:
    put(r, [name] + [f(*sub(groups[g])) for g in cols], ['lab'] + ['num'] * 4); r += 1
r += 1
put(r, ['Semester share (conversations)'] + cols, ['hdr'] * 5); r += 1
for s in sorted(conv.semester.unique()):
    put(r, [s] + [(sub(groups[g])[0].semester == s).mean() for g in cols], ['lab'] + ['pct'] * 4); r += 1
r += 1
put(r, ['Assignment/topic share (student turns)'] + cols, ['hdr'] * 5); r += 1
for a in sorted(full.topic.dropna().unique()):
    put(r, [a] + [(sub(groups[g])[1].topic == a).mean() for g in cols], ['lab'] + ['pct'] * 4); r += 1
r += 1
put(r, ['Semester × main assignment (conversations)'] + cols, ['hdr'] * 5); r += 1
conv['stratum'] = conv.semester + ' ' + conv.assignment
for s in sorted(conv.stratum.unique()):
    put(r, [s] + [(sub(groups[g])[0].stratum == s).mean() for g in cols], ['lab'] + ['pct'] * 4); r += 1
r += 1
put(r, ['Sample details', 'Value'], ['hdr', 'hdr']); r += 1
details = [
    ('Source', 'https://huggingface.co/datasets/wmcnicho/StudyChat'),
    ('Dataset release', 'v1.1 listed on dataset card; local file revision was not supplied.'),
    ('Source filename', 'data.jsonl'),
    ('Source file SHA256', sha + (' (same file as the pilot)' if sha.startswith('67927f73') else '')),
    ('Random seed', f'{SEED} (Stage 1 additions); 20261029 (pilot)'),
    ('Sampling', 'Stage 1 sample of 300 conversations: the 60 pilot conversations plus 240 new conversations. '
                 'The 300 were allocated proportionally (largest remainder) across semester × main assignment; '
                 'pilot conversations count toward their group and the remaining places were filled by sampling '
                 'whole conversations without replacement from non-pilot conversations.'),
    ('Pilot sampling', '60 conversations sampled without replacement within semester, using proportional allocation; '
                       'random 30/30 split into Round 1 (rubric development) and Round 2 (validation).'),
    ('Main assignment', 'The most frequent topic among a conversation\'s student turns.'),
    ('Order', 'Pilot rows first in their original order (rows 2-394; rows 2-109 have agreed labels). '
              f'New conversations follow (rows {last + 1}-{end}): conversation blocks shuffled, original turn order kept.'),
    ('Included turns', 'All available rows for each selected conversation. No content-based filtering or length cap.'),
    ('Labels', 'Human labels exist only for pilot rows. pilot_round and label columns are blank for new rows.'),
    ('Date pulled', datetime(2026, 12, 9)),
]
for k, v in details:
    put(r, [k, v], ['lab', 'date' if isinstance(v, datetime) else 'kv']); r += 1
sd.column_dimensions['C'].width = sd.column_dimensions['D'].width = sd.column_dimensions['E'].width = 14.9

wb.save(out_path)
print('pilot rows 2-%d, new rows %d-%d, columns %d, extra cols %s' % (last, last + 1, end, ws.max_column, extra))
