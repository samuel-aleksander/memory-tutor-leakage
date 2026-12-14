"""Label the Stage 1 sample with the locked LLM annotator (no Colab needed).

Uses the LOCKED Version 1 rubrics (rubrics/*_rubric.md; exact text in prompts/*.txt)
and configuration (prompts/locked_config.json): model, settings, label sets, input
construction and output checks. The model is the large one for both tasks. Runs
several requests at once, retries temporary errors, and resumes if interrupted.

One-time setup (on your computer):
  pip install "google-genai==2.12.1" pandas openpyxl
  gcloud auth application-default login   # Google account with Vertex access to the project

Run from the repository root:
  python3 scripts/annotate_stage1.py --check              # no API calls; verifies inputs and config
  python3 scripts/annotate_stage1.py --limit 10           # small trial
  python3 scripts/annotate_stage1.py                      # full run

Inputs:  data/StudyChat_Annotation_Stage1_300.xlsx
Outputs (data/stage1_annotation/; they contain model reasons that can quote student text, so they are kept out of git):
  predictions.jsonl  one line per call, appended as it runs (the resume journal)
  predictions.csv    all predictions
  final_labels.csv   one row per turn: agreed human label where present, otherwise model label, with its source
  run_summary.json   configuration hash, counts, tokens, errors
"""
import argparse, hashlib, json, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument('--workbook', default=ROOT / 'data/StudyChat_Annotation_Stage1_300.xlsx')
ap.add_argument('--out', default=ROOT / 'data/stage1_annotation')
ap.add_argument('--model', default='large', choices=['large', 'small'])
ap.add_argument('--workers', type=int, default=8, help='requests in flight at once')
ap.add_argument('--limit', type=int, default=None, help='only the first N turns (trial run)')
ap.add_argument('--include-labelled', action='store_true',
                help='also label rows that already have agreed human labels (rows 2-109)')
ap.add_argument('--check', action='store_true', help='verify inputs and configuration; make no API calls')
ap.add_argument('--project', default=None, help='override the Google Cloud project in the config')
a = ap.parse_args()

FROZEN = json.loads((ROOT / 'prompts/locked_config.json').read_text())
CFG = FROZEN['configuration']
PROMPT_DIR = ROOT / 'prompts'
MANIFEST = json.loads((ROOT / 'human_annotation/input_manifest.json').read_text())
LABELS, PROMPTS, SETTINGS = CFG['labels'], CFG['prompts'], CFG['settings']
MODEL = CFG['models'][a.model]
TASKS = ['help', 'disclosure']
GOLD = {'help': 'agreed label', 'disclosure': 'agreed_label'}
for t in TASKS:  # the prompt files in the repo must match what was tested
    assert (PROMPT_DIR / f'{t}_prompt.txt').read_text().strip() == PROMPTS[t], f'{t} prompt file differs from the locked config'
    assert hashlib.sha256(PROMPTS[t].encode()).hexdigest() == FROZEN['prompt_sha256'][t], f'{t} locked prompt hash mismatch'

def digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

# ---------- input construction: identical to the notebook (section 3) ----------
def text(value):
    return '' if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)

def joined(row, base):
    extras = sorted([c for c in row.index if re.fullmatch(re.escape(base) + r'_part\d+', c)],
                    key=lambda c: int(c.rsplit('part', 1)[1]))
    return ''.join(text(row.get(c)) for c in [base] + extras)

def prior_history(row):
    messages = json.loads(joined(row, 'messages'))
    assert isinstance(messages, list) and all(isinstance(m, dict) for m in messages), f'Invalid history: {row.turn_id}'
    assert all(m.get('role') in ['system', 'user', 'assistant'] for m in messages), 'Unexpected role'
    messages = [m for m in messages if m['role'] in ['user', 'assistant']]
    assert messages and messages[-1]['role'] == 'user', f'Wrong history endpoint: {row.turn_id}'
    assert all(isinstance(m.get('content'), str) for m in messages), 'Unsupported content format'
    history_prompt = messages[-1]['content']
    prompt = joined(row, 'prompt')
    if history_prompt.strip() != prompt.strip():
        assert history_prompt.replace('\t', ' ' * 8).strip() == prompt.strip(), f'History mismatch: {row.turn_id}'
        prompt = history_prompt
    return [{'role': m['role'], 'content': m['content']} for m in messages[:-1]], prompt

def make_input(row, task):
    prior, prompt = prior_history(row)
    if task == 'help':
        return {'preceding_assistant_turn': prior[-1]['content'] if prior and prior[-1]['role'] == 'assistant' else '',
                'student_message': prompt}
    return {'prior_conversation': prior, 'student_request': prompt, 'assistant_response': joined(row, 'response')}

def normalize(value, task):
    key = re.sub(r'[_-]+', ' ', text(value).strip().casefold())
    if not key: return None
    label = {'not help seeking': 'Not a request'}.get(key) or next((x for x in LABELS[task] if x.casefold() == key), None)
    if label is None: raise ValueError(f'Unrecognized {task} label: {value!r}')
    return label

def schema(task):
    return {'type': 'object', 'properties': {'label': {'type': 'string', 'enum': LABELS[task]}, 'reason': {'type': 'string'}},
            'required': ['label', 'reason'], 'additionalProperties': False}

# ---------- load and check ----------
data = pd.read_excel(a.workbook, sheet_name='Data and annotations', engine='openpyxl')
data.columns = data.columns.str.strip()
data['sheet_row'] = data.index + 2
data = data.loc[data.prompt.notna()].copy()
assert data.turn_id.is_unique, 'duplicate turn_id'
inputs = {r.turn_id: {t: make_input(r, t) for t in TASKS} for _, r in data.iterrows()}
checked = [i for i in inputs if i in MANIFEST['inputs']]
for i in checked:  # pilot rows must produce byte-identical inputs to the tested pipeline
    for t in TASKS:
        assert digest(inputs[i][t]) == MANIFEST['inputs'][i][t], f'Input for {i} ({t}) differs from the tested pipeline'
has_gold = {t: data[GOLD[t]].map(lambda v: normalize(v, t)) for t in TASKS}
labelled = has_gold['help'].notna() & has_gold['disclosure'].notna()
todo = data if a.include_labelled else data.loc[~labelled]
if a.limit: todo = todo.head(a.limit)
jobs = [(r.turn_id, t) for _, r in todo.iterrows() for t in TASKS]
print(f'Workbook: {len(data)} turns; {int(labelled.sum())} with agreed labels for both tasks, '
      f'{int((has_gold["disclosure"].notna() & ~labelled).sum())} more for disclosure only; {len(todo)} to label '
      f'({len(jobs)} calls) with {MODEL}.')
print(f'Inputs rebuilt and matched the tested pipeline for all {len(checked)} pilot test/dev turns. Prompts match the locked Version 1 rubrics.')
long = sorted(((len(json.dumps(inputs[i][t], ensure_ascii=False)), i, t) for i, t in jobs), reverse=True)[:1]
if long: print(f'Longest input: {long[0][0]:,} characters')
if a.check: sys.exit(0)

# ---------- API ----------
from google import genai
from google.genai import types
client = genai.Client(vertexai=True, project=a.project or CFG['project'], location=CFG['location'],
                      http_options=types.HttpOptions(timeout=180_000))
RETRYABLE = ('429', '500', '502', '503', '504', 'RESOURCE_EXHAUSTED', 'UNAVAILABLE', 'DEADLINE', 'Timeout', 'ReadError',
             'RemoteProtocolError', 'ConnectError', 'INCOMPLETE')

def classify(turn_id, task):
    payload = inputs[turn_id][task]
    user_text = json.dumps(payload, ensure_ascii=False)
    if len(user_text) > 200_000:  # only very long inputs need an exact token count
        counted = client.models.count_tokens(model=MODEL, contents='\n'.join(
            [PROMPTS[task], user_text, json.dumps(schema(task))])).total_tokens
        if counted + 1024 > CFG['max_input_tokens']:
            raise ValueError(f'INPUT_TOO_LONG: {counted + 1024} tokens; input preserved, not truncated')
    config = types.GenerateContentConfig(**SETTINGS, system_instruction=PROMPTS[task],
                                         response_mime_type='application/json', response_json_schema=schema(task))
    started = time.perf_counter()
    response = client.models.generate_content(model=MODEL, contents=user_text, config=config)
    if not response.candidates or response.candidates[0].finish_reason != types.FinishReason.STOP:
        raise ValueError('INCOMPLETE_OR_BLOCKED_OUTPUT')
    answer = json.loads(response.text or '')
    if not (isinstance(answer, dict) and set(answer) == {'label', 'reason'} and answer['label'] in LABELS[task]
            and isinstance(answer['reason'], str) and answer['reason'].strip()):
        raise ValueError('INVALID_LABEL_RESPONSE')
    u = response.usage_metadata
    return {**answer, 'error': '', 'seconds': time.perf_counter() - started,
            'prompt_tokens': getattr(u, 'prompt_token_count', None),
            'completion_tokens': getattr(u, 'candidates_token_count', None),
            'thinking_tokens': getattr(u, 'thoughts_token_count', None),
            'returned_model': response.model_version, 'response_id': response.response_id}

def safe_error(e):
    if isinstance(e, ValueError) and str(e).startswith(('INPUT_TOO_LONG', 'INCOMPLETE_', 'INVALID_')):
        return str(e)
    return f"{type(e).__name__}; code={getattr(e, 'code', 'unknown')}"  # never store URLs, headers or keys

def run_one(turn_id, task):
    for attempt in range(6):
        try:
            return classify(turn_id, task), attempt
        except Exception as e:
            err = safe_error(e)
            if isinstance(e, ValueError) and 'INCOMPLETE' not in err or not any(k in err or k in type(e).__name__ for k in RETRYABLE) \
                    or attempt == 5:
                if getattr(e, 'code', None) in (401, 403):
                    raise SystemExit(f'Authentication/permission error ({err}). Run: gcloud auth application-default login')
                return {'label': 'ERROR', 'reason': '', 'error': err}, attempt
            time.sleep(min(60, 2 ** attempt * 3))

# ---------- run with resume ----------
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
journal = out / 'predictions.jsonl'
config_hash = digest({'model': MODEL, 'settings': SETTINGS, 'prompts': PROMPTS, 'labels': LABELS})
records = [json.loads(s) for s in journal.read_text().splitlines()] if journal.exists() else []
assert all(r['config_hash'] == config_hash for r in records), 'Journal was made with a different configuration'
done = {(r['turn_id'], r['task']) for r in records if r['label'] != 'ERROR'}
records = [r for r in records if r['label'] != 'ERROR']  # failed calls are retried
pending = [j for j in jobs if j not in done]
print(f'{len(jobs) - len(pending)} already done; {len(pending)} to run with {a.workers} workers.')
lock = threading.Lock(); t0 = time.time(); n = 0
with ThreadPoolExecutor(a.workers) as pool, journal.open('a') as fh:
    futures = {pool.submit(run_one, i, t): (i, t) for i, t in pending}
    for f in as_completed(futures):
        i, t = futures[f]
        answer, retries = f.result()
        rec = {'turn_id': i, 'task': t, 'model': MODEL, 'config_hash': config_hash,
               'input_hash': digest(inputs[i][t]), 'retries': retries, **answer}
        with lock:
            fh.write(json.dumps(rec, ensure_ascii=False) + '\n'); fh.flush()
            records.append(rec); n += 1
            if n % 50 == 0 or n == len(pending):
                rate = n / (time.time() - t0)
                print(f'{n}/{len(pending)} done, {sum(r["label"] == "ERROR" for r in records)} errors, '
                      f'~{(len(pending) - n) / rate / 60:.0f} min left', flush=True)

# ---------- outputs ----------
pred = pd.DataFrame(records).drop_duplicates(['turn_id', 'task'], keep='last')
pred.to_csv(out / 'predictions.csv', index=False)
final = data[['turn_id', 'chatId', 'userId', 'semester', 'topic', 'sample_group', 'sheet_row']].copy()
for t in TASKS:
    model_label = pred[pred.task == t].set_index('turn_id').label
    final[f'{t}_label'] = has_gold[t].where(has_gold[t].notna(), final.turn_id.map(model_label))
    final[f'{t}_source'] = has_gold[t].notna().map({True: 'agreed_human', False: 'model'})
    final.loc[final[f'{t}_label'].isna(), f'{t}_source'] = 'missing'
final.to_csv(out / 'final_labels.csv', index=False)
errors = int((pred.label == 'ERROR').sum())
price = {'gemini-3.8-flash': (0.75, 3.75), 'gemini-3.5-flash-lite': (0.30, 2.50)}.get(MODEL)
tok_in, tok_out = pred.prompt_tokens.fillna(0).sum(), (pred.completion_tokens.fillna(0) + pred.thinking_tokens.fillna(0)).sum()
summary = {'rubric_version': FROZEN['version'], 'model': MODEL, 'config_hash': config_hash, 'frozen_settings': SETTINGS, 'calls': len(pred), 'errors': errors,
           'input_tokens': int(tok_in), 'output_tokens': int(tok_out),
           'approx_cost_usd': round((tok_in * price[0] + tok_out * price[1]) / 1e6, 2) if price else None,
           'label_sources': {t: final[f'{t}_source'].value_counts().to_dict() for t in TASKS}}
(out / 'run_summary.json').write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
print(f'Outputs in {out}' + ('' if not errors else f'\n{errors} calls failed: run the same command again to retry them.'))
