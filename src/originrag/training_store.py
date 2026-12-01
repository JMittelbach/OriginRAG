from __future__ import annotations

from contextlib import contextmanager
from collections import Counter
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from .training_data import digest, freeze_dataset, normalized, text, validate_example
from .training_settings import preparation_settings

MAX_SOURCE_BYTES = 128 * 1024**2


class TrainingConflict(ValueError):
    pass


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('Invalid training project or run ID.')
    return value


class TrainingStore:
    def __init__(self, directory):
        self.directory = Path(directory) / 'training'
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / 'workspace.sqlite3'
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sources (project TEXT, id TEXT, state TEXT NOT NULL,
                                                    PRIMARY KEY (project, id));
                CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, project TEXT, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, project TEXT, state TEXT NOT NULL);
            ''')
        os.chmod(self.path, 0o600)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def projects(self):
        with self.connect() as db:
            states = [json.loads(row[0]) for row in db.execute('SELECT state FROM projects')]
        return sorted([{'id': s['id'], 'name': s['name'], 'updated': s['updated'],
                        'examples': len(s['examples'])} for s in states], key=lambda s: -s['updated'])

    def _project(self, db, project_id):
        row = db.execute('SELECT state FROM projects WHERE id=?', (key(project_id),)).fetchone()
        if not row:
            raise ValueError('Training project not found.')
        return json.loads(row[0])

    def _sources(self, db, project_id, *, with_pages=False):
        column = 'state' if with_pages else "json_remove(state, '$.pages')"
        return {row[0]: json.loads(row[1]) for row in db.execute(
            f'SELECT id,{column} FROM sources WHERE project=?', (project_id,))}

    def _load_evidence_pages(self, db, project_id, sources, examples):
        ids = {item['paper_id'] for example in examples
               if isinstance(example, dict) and isinstance(example.get('evidence'), list)
               for item in example['evidence']
               if isinstance(item, dict) and isinstance(item.get('paper_id'), str)}
        for paper_id in ids & sources.keys():
            row = db.execute('SELECT state FROM sources WHERE project=? AND id=?', (project_id, paper_id)).fetchone()
            sources[paper_id] = json.loads(row[0])

    def get(self, project_id):
        with self.connect() as db:
            project = self._project(db, project_id)
            project['settings'] = preparation_settings(project.get('settings', {}))
            project['sources'] = [json.loads(row[0]) for row in db.execute(
                "SELECT json_remove(state, '$.pages') FROM sources WHERE project=?", (project_id,))]
            project['snapshots'] = [{'id': row[0], 'manifest': json.loads(row[1])}
                                    for row in db.execute("SELECT id,json_extract(state, '$.manifest') FROM snapshots WHERE project=?", (project_id,))]
            project['runs'] = [json.loads(row[0]) for row in db.execute(
                'SELECT state FROM runs WHERE project=?', (project_id,))]
        for run in project['runs']:
            folder = self.directory / 'runs' / key(run['id'])
            status = folder / 'status.json'
            try:
                run['progress'] = json.loads(status.read_text())
                if run['progress']['state'] in ('running', 'loading', 'queued', 'evaluating'):
                    run['progress']['heartbeat_stale'] = time.time() - run['progress'].get('updated', 0) > 120
            except (OSError, ValueError, KeyError):
                run['progress'] = {'state': 'unknown', 'message': 'No worker status yet.'}
        return project

    def prepare(self, project_id, revision):
        with self.connect() as db:
            db.execute('BEGIN')
            project = self._project(db, project_id)
            if type(revision) is not int or revision != project['revision']:
                raise TrainingConflict('This project changed in another tab. Refresh before checking it.')
            sources = self._sources(db, project_id)
            examples = project['examples']
            used = {e['paper_id'] for example in examples for e in example['evidence']}
            settings = preparation_settings(project.get('settings', {}))
            blockers = []
            def block(message, tab):
                blockers.append({'message': message, 'tab': tab})
            if not sources:
                block('Choose papers from your library.', 'sources')
            if not examples:
                block('Add source-grounded questions and checked answers.', 'examples')
            pending_sources = [p for p in used if not sources.get(p, {}).get('reviewed_by') or not sources[p].get('group')]
            pending_examples = [e for e in examples if not e.get('reviewed_by')]
            if pending_sources:
                block(f'Review the PDF identity and study/cohort group for {len(pending_sources)} used sources.', 'sources')
            if pending_examples:
                block(f'Review the answers and citations for {len(pending_examples)} examples.', 'examples')
            result = {'revision': revision, 'ready_to_freeze': False, 'blockers': blockers, 'warnings': [],
                      'counts': {'sources': len(sources), 'used_sources': len(used), 'examples': len(examples),
                                 'reviewed_sources': sum(bool(s.get('reviewed_by')) for s in sources.values()),
                                 'reviewed_examples': len(examples) - len(pending_examples)},
                      'split': None, 'training_started': False, 'tokenization_checked': False}
            if sources.keys() - used:
                result['warnings'].append(f'{len(sources.keys() - used)} sources have no examples yet and will not enter this dataset.')
            if not blockers:
                self._load_evidence_pages(db, project_id, sources, examples)
                previous = [json.loads(row[0]) for row in db.execute(
                    "SELECT json_extract(state, '$.manifest') FROM snapshots WHERE project=?", (project_id,))]
                try:
                    snapshot = freeze_dataset(project, sources, previous=previous,
                        **{k: settings[k] for k in ('seed', 'validation', 'test')})
                except ValueError as exc:
                    block(str(exc), 'examples' if 'passage' in str(exc) else 'sources')
                else:
                    manifest = snapshot['manifest']
                    group_splits = {v['group']: v['split'] for v in manifest['groups'].values()}
                    result.update(ready_to_freeze=True, split={
                        'counts': manifest['counts'], 'group_counts': dict(Counter(group_splits.values())),
                        'sources': [{'paper_id': p, 'title': sources[p]['title'], 'group': sources[p]['group'],
                                     'split': info['split']} for p, info in manifest['groups'].items()]})
                    result['warnings'].extend(manifest['warnings'])
            if project.get('purpose') == 'technical_preflight':
                result['warnings'].append('Technical fixture only: training and model evaluation remain blocked.')
            return result

    def source(self, project_id, paper_id):
        with self.connect() as db:
            self._project(db, project_id)
            row = db.execute('SELECT state FROM sources WHERE project=? AND id=?', (project_id, paper_id)).fetchone()
            if not row:
                raise ValueError('Source not found in this project.')
            return json.loads(row[0])

    def snapshot(self, project_id, snapshot_id):
        with self.connect() as db:
            self._project(db, project_id)
            row = db.execute('SELECT state FROM snapshots WHERE project=? AND id=?',
                             (project_id, key(snapshot_id))).fetchone()
            if not row:
                raise ValueError('Dataset version not found.')
            return json.loads(row[0])

    def change(self, payload, *, reviewer, catalogue=(), extraction_dir=None, pdf_loader=None):
        action = payload.get('action')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if action == 'create':
                if db.execute('SELECT count(*) FROM projects').fetchone()[0] >= 100:
                    raise ValueError('This workspace already has 100 training projects.')
                purpose = payload.get('purpose', 'training')
                if purpose not in ('training', 'technical_preflight'):
                    raise ValueError('Invalid project purpose.')
                project = {'id': uuid.uuid4().hex, 'name': text(payload.get('name'), 'Name', 120), 'purpose': purpose,
                           'revision': 0, 'examples': [], 'updated': time.time()}
                db.execute('INSERT INTO projects VALUES (?,?)', (project['id'], json.dumps(project)))
                return project['id']
            project_id = key(payload.get('project_id'))
            project = self._project(db, project_id)
            if type(payload.get('revision')) is not int or payload['revision'] != project['revision']:
                raise TrainingConflict('This project changed in another tab. Refresh before saving.')
            sources = self._sources(db, project_id)
            if action == 'save_settings':
                project['settings'] = preparation_settings(payload.get('settings'))
            elif action == 'remove_source':
                paper_id = payload.get('paper_id')
                if paper_id not in sources:
                    raise ValueError('Source not found in this project.')
                if any(e['paper_id'] == paper_id for example in project['examples'] for e in example['evidence']):
                    raise ValueError('This source is cited by examples. Remove or update those examples first.')
                db.execute('DELETE FROM sources WHERE project=? AND id=?', (project_id, paper_id))
            elif action == 'add_sources':
                requested = payload.get('paper_ids')
                if not isinstance(requested, list) or not 1 <= len(requested) <= 100 or not all(isinstance(p, str) for p in requested):
                    raise ValueError('Select 1–100 papers per import.')
                if len(set(sources) | set(requested)) > 2000:
                    raise ValueError('A training project supports up to 2,000 papers.')
                source_bytes = db.execute('SELECT coalesce(sum(length(cast(state AS BLOB))),0) FROM sources WHERE project=?', (project_id,)).fetchone()[0]
                catalog = {p['paper_id']: p for p in catalogue}
                if any(p not in catalog or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', p) for p in requested):
                    raise ValueError('Choose papers from the local library.')
                missing = [p for p in requested if p not in sources and not (Path(extraction_dir) / (p + '.json')).is_file()]
                if pdf_loader and len(missing) > 10:
                    raise ValueError('Import at most 10 unindexed PDFs at a time; existing page-text imports support 100.')
                for paper_id in dict.fromkeys(requested):
                    if paper_id in sources:
                        continue
                    if paper_id not in catalog or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', paper_id):
                        raise ValueError('Choose papers from the local library.')
                    base = Path(extraction_dir).resolve()
                    path = (base / (paper_id + '.json')).resolve()
                    if not path.is_relative_to(base):
                        raise ValueError('Source extraction path is outside the library.')
                    if not path.exists() and pdf_loader:
                        doc = pdf_loader(paper_id)
                    elif not path.is_file() or path.stat().st_size > 4_000_000:
                        raise ValueError(f'{paper_id}: indexed page text is missing or too large. Prepare the PDF first.')
                    else:
                        doc = json.loads(path.read_text(encoding='utf-8'))
                    if not isinstance(doc, dict) or doc.get('paper_id') != paper_id or not isinstance(doc.get('pages'), list):
                        raise ValueError(f'{paper_id}: extraction identity could not be verified.')
                    pages = [{'page': p['page'], 'text': p['text']} for p in doc['pages']
                             if isinstance(p, dict) and type(p.get('page')) is int and p['page'] > 0
                             and isinstance(p.get('text'), str) and p['text'].strip()]
                    if not pages or len({p['page'] for p in pages}) != len(pages):
                        raise ValueError(f'{paper_id}: missing or ambiguous PDF pages.')
                    source = {k: catalog[paper_id].get(k, '') for k in ('paper_id', 'title', 'doi', 'author', 'year')}
                    source.update(pages=pages, group='', reviewed_by=None,
                                  content_hash=digest(normalized('\n'.join(p['text'] for p in pages))))
                    encoded_source = json.dumps(source, ensure_ascii=False)
                    source_bytes += len(encoded_source.encode())
                    if source_bytes > MAX_SOURCE_BYTES:
                        raise ValueError('This pilot project exceeds 128 MiB of source text. Use a smaller, focused paper selection.')
                    db.execute('INSERT INTO sources VALUES (?,?,?)', (project_id, paper_id, encoded_source))
            elif action == 'review_source':
                paper_id = payload.get('paper_id')
                if paper_id not in sources or payload.get('confirmed') is not True:
                    raise ValueError('Confirm the PDF identity and source grouping.')
                source = json.loads(db.execute('SELECT state FROM sources WHERE project=? AND id=?',
                                               (project_id, paper_id)).fetchone()[0])
                source.update(group=text(payload.get('group'), 'Study/cohort group', 160), reviewed_by=reviewer)
                db.execute('UPDATE sources SET state=? WHERE project=? AND id=?', (json.dumps(source, ensure_ascii=False), project_id, paper_id))
            elif action in ('save_example', 'import_examples'):
                incoming = payload.get('examples') if action == 'import_examples' else [payload.get('example')]
                if not isinstance(incoming, list) or not 1 <= len(incoming) <= 100:
                    raise ValueError('Import 1–100 examples at a time.')
                self._load_evidence_pages(db, project_id, sources, incoming)
                for raw in incoming:
                    example = validate_example(raw, sources)
                    example_id = raw.get('id')
                    existing = next((e for e in project['examples'] if e['id'] == example_id), None)
                    if example_id and not existing:
                        raise ValueError('Example not found.')
                    example.update(id=existing['id'] if existing else uuid.uuid4().hex, reviewed_by=None)
                    if existing:
                        project['examples'].remove(existing)
                    project['examples'].append(example)
                if len(project['examples']) > 2000:
                    raise ValueError('A pilot dataset supports up to 2,000 examples.')
            elif action in ('review_example', 'remove_example'):
                example = next((e for e in project['examples'] if e['id'] == payload.get('example_id')), None)
                if not example:
                    raise ValueError('Example not found.')
                if action == 'remove_example':
                    project['examples'].remove(example)
                elif payload.get('confirmed') is True:
                    self._load_evidence_pages(db, project_id, sources, [example])
                    validate_example(example, sources)
                    example['reviewed_by'] = reviewer
                else:
                    raise ValueError('Confirm factual accuracy and that the cited passages support the answer.')
            elif action == 'freeze':
                if payload.get('confirmed') is not True:
                    raise ValueError('Confirm the source grouping and permitted use of the training data.')
                previous = [json.loads(row[0]) for row in db.execute(
                    "SELECT json_extract(state, '$.manifest') FROM snapshots WHERE project=?", (project_id,))]
                if len(previous) >= 30:
                    raise ValueError('This pilot project already has 30 frozen versions.')
                self._load_evidence_pages(db, project_id, sources, project['examples'])
                settings = preparation_settings(project.get('settings', {}))
                snapshot = freeze_dataset(project, sources, seed=payload.get('seed', settings['seed']),
                                          validation=payload.get('validation', settings['validation']),
                                          test=payload.get('test', settings['test']),
                                          previous=previous)
                snapshot['manifest'].update(created=time.time(), frozen_by=reviewer,
                    training_permitted=project.get('purpose') != 'technical_preflight')
                snapshot['manifest'].pop('hash')
                snapshot['manifest']['hash'] = digest(snapshot)
                snapshot_id = uuid.uuid4().hex
                db.execute('INSERT INTO snapshots VALUES (?,?,?)', (snapshot_id, project_id, json.dumps(snapshot)))
            else:
                raise ValueError('Unknown training action.')
            project['revision'] += 1
            project['updated'] = time.time()
            encoded = json.dumps(project, ensure_ascii=False, allow_nan=False)
            if len(encoded.encode()) > 24_000_000:
                raise ValueError('Dataset is too large for a pilot project.')
            db.execute('UPDATE projects SET state=? WHERE id=?', (encoded, project_id))
        return project_id

    def add_run(self, project_id, run):
        with self.connect() as db:
            self._project(db, project_id)
            if db.execute('SELECT count(*) FROM runs WHERE project=?', (project_id,)).fetchone()[0] >= 50:
                raise ValueError('This project already has 50 runs. Export results before creating another project.')
            db.execute('INSERT INTO runs VALUES (?,?,?)', (key(run['id']), project_id, json.dumps(run)))

    def run(self, project_id, run_id):
        with self.connect() as db:
            row = db.execute('SELECT state FROM runs WHERE project=? AND id=?',
                             (key(project_id), key(run_id))).fetchone()
        if not row:
            raise ValueError('Run not found in this project.')
        return json.loads(row[0])
