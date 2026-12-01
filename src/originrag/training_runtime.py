from __future__ import annotations

import atexit
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from .model_runtime import atomic_json
from .training_data import classification_metrics, digest
from .training_store import key
from .training_settings import options


def training_allowed(user):
    names = os.environ.get('ORIGINRAG_TRAINING_USERS')
    if names is not None:
        return bool(user and user.username.casefold() in {n.strip().casefold() for n in names.split(',')})
    return bool(user and user.role == 'admin')


def configured_models():
    try:
        models = json.loads(os.environ.get('ORIGINRAG_TRAINING_MODELS', '{}'))
        if not isinstance(models, dict) or len(models) > 20:
            raise ValueError
        for name, path in models.items():
            if not isinstance(name, str) or not 1 <= len(name) <= 120 or not isinstance(path, str) or not Path(path).is_absolute():
                raise ValueError
        return models
    except (TypeError, ValueError):
        raise ValueError('The host training-model configuration is invalid.') from None


def checkpoint_fingerprint(path):
    path = Path(path)
    files = sorted(path.glob('*.safetensors'))
    if not files:
        raise ValueError('The training checkpoint needs local safetensors weights, not an Ollama GGUF.')
    return digest({'config': json.loads((path / 'config.json').read_text()),
                   'weights': [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files],
                   'tokenizer_and_config': [(p.name, p.stat().st_size, p.stat().st_mtime_ns)
                       for p in sorted(path.iterdir()) if p.is_file() and p.suffix in {'.json', '.jinja', '.model', '.txt'}]})


class TrainingRuntime:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.process = None
        self.probe_cache = None
        self.probe_at = 0
        atexit.register(self.close)

    def close(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()

    def command(self):
        python = os.environ.get('ORIGINRAG_TRAINING_PYTHON', sys.executable)
        return [python, str(Path(__file__).with_name('training_worker.py'))]

    def environment(self):
        env = os.environ.copy()
        env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
                   WANDB_DISABLED='true', TOKENIZERS_PARALLELISM='false', PYTHONUNBUFFERED='1')
        return env

    def status(self, *, probe=False):
        models = configured_models()
        enabled = os.environ.get('ORIGINRAG_TRAINING_ENABLED') == '1'
        result = {'enabled': enabled, 'models': [{'name': name, 'present': (Path(path) / 'config.json').is_file()
                                                 and any(Path(path).glob('*.safetensors'))}
                                                for name, path in models.items()],
                  'backend': self.probe_cache,
                  'note': 'Training uses a separate, local CUDA worker. No downloads or changes to the chat model.'}
        if probe:
            with self.lock:
                if time.monotonic() - self.probe_at > 30:
                    try:
                        check = subprocess.run(self.command() + ['--probe'], capture_output=True, text=True,
                                               timeout=35, env=self.environment())
                        self.probe_cache = json.loads(check.stdout) if check.returncode == 0 else {
                            'ready': False, 'message': 'Training environment check failed. Check the host Python environment.'}
                    except (OSError, ValueError, subprocess.SubprocessError):
                        self.probe_cache = {'ready': False, 'message': 'Training Python is unavailable or did not respond.'}
                    self.probe_at = time.monotonic()
                result['backend'] = self.probe_cache
        return result

    def start(self, store, project_id, payload):
        if payload.get('confirmed') is not True:
            raise ValueError('Confirm starting this GPU job. It does not replace your chat model.')
        if os.environ.get('ORIGINRAG_TRAINING_ENABLED') != '1':
            raise ValueError('Training is not enabled on this host. Dataset preparation and export are available.')
        config = options(payload.get('options', {}))
        model_name = payload.get('model')
        models = configured_models()
        if model_name not in models or not (Path(models[model_name]) / 'config.json').is_file():
            raise ValueError('Choose an installed training checkpoint configured by the host. Ollama GGUFs are not training checkpoints.')
        snapshot_id = key(payload.get('snapshot_id'))
        snapshot = store.snapshot(project_id, snapshot_id)
        manifest = snapshot['manifest']
        if manifest.get('training_permitted') is False:
            raise ValueError('This dataset is a technical preflight fixture, not approved for training or model evaluation.')
        if digest({'manifest': {k: v for k, v in manifest.items() if k != 'hash'},
                   'splits': snapshot['splits']}) != manifest['hash']:
            raise ValueError('The frozen dataset integrity check failed. Do not train this version.')
        fingerprint = checkpoint_fingerprint(models[model_name])
        mode = 'evaluate' if payload.get('action') == 'evaluate' else 'train'
        parent = None
        if mode == 'evaluate':
            parent = store.run(project_id, payload.get('run_id'))
            if parent['mode'] != 'train' or parent['snapshot_id'] != snapshot_id or parent['model'] != model_name:
                raise ValueError('Compare a completed training run against its exact original dataset and model.')
            if parent['checkpoint_fingerprint'] != fingerprint:
                raise ValueError('The base checkpoint changed since training. Restore it before comparing answers.')
            parent_folder = store.directory / 'runs' / parent['id']
            try:
                state = json.loads((parent_folder / 'status.json').read_text())
            except (OSError, ValueError):
                state = {}
            if state.get('state') != 'completed' or not (parent_folder / 'adapter' / 'adapter_config.json').is_file():
                raise ValueError('The adapter is not ready for evaluation.')
            config = parent['options']
        if not self.status(probe=True)['backend'].get('ready'):
            raise ValueError('The training backend is not ready. Run the host check for details.')
        reserve = float(os.environ.get('ORIGINRAG_TRAINING_MIN_DISK_GB', '20'))
        if not math.isfinite(reserve) or reserve < 1 or shutil.disk_usage(store.directory).free < reserve * 1e9:
            raise ValueError('Insufficient free space for training output and checkpoints.')
        with self.lock:
            if self.process and self.process.poll() is None:
                raise ValueError('A training or evaluation job is already running on this host.')
            run = {'id': uuid.uuid4().hex, 'project_id': project_id, 'snapshot_id': snapshot_id,
                   'dataset_hash': snapshot['manifest']['hash'], 'model': model_name,
                   'checkpoint_fingerprint': fingerprint,
                   'mode': mode, 'parent_run': parent['id'] if parent else None,
                   'options': config, 'created': time.time()}
            folder = store.directory / 'runs' / run['id']
            folder.mkdir(parents=True, mode=0o700)
            host = self.root / 'runtime' / 'training'
            host.mkdir(parents=True, exist_ok=True, mode=0o700)
            specification = {**run, 'model_path': str(Path(models[model_name]).resolve()),
                             'lock_path': str(host / 'gpu.lock'),
                             'adapter_path': str(parent_folder / 'adapter') if parent else None,
                             'dataset': {'manifest': snapshot['manifest'], 'splits': {
                                 k: v for k, v in snapshot['splits'].items()
                                 if k in (('test',) if mode == 'evaluate' else ('train', 'validation'))}}}
            atomic_json(folder / 'spec.json', specification)
            atomic_json(folder / 'status.json', {'state': 'queued', 'updated': time.time(), 'metrics': []})
            store.add_run(project_id, run)
            try:
                with (folder / 'worker.log').open('wb') as log:
                    os.chmod(folder / 'worker.log', 0o600)
                    self.process = subprocess.Popen(self.command() + [str(folder)], stdout=log, stderr=log,
                                                    env=self.environment(), start_new_session=True)
            except OSError:
                atomic_json(folder / 'status.json', {'state': 'failed', 'updated': time.time(),
                            'message': 'The training worker could not be started.', 'metrics': []})
                raise ValueError('The training worker could not be started.') from None
            threading.Thread(target=self._watch, args=(self.process, folder), daemon=True).start()
            return run

    def _watch(self, process, folder):
        code = process.wait()
        try:
            status = json.loads((folder / 'status.json').read_text())
            if status.get('state') not in {'completed', 'failed', 'cancelled'}:
                atomic_json(folder / 'status.json', {**status, 'state': 'failed', 'updated': time.time(),
                            'message': f'Worker exited unexpectedly (code {code}). See its local log.'})
        except (OSError, ValueError):
            pass

    def cancel(self, store, project_id, run_id):
        store.run(project_id, run_id)
        folder = store.directory / 'runs' / key(run_id)
        status = json.loads((folder / 'status.json').read_text())
        if status.get('state') in {'completed', 'failed', 'cancelled'}:
            return
        atomic_json(folder / 'cancel.json', {'requested': time.time()})


def evaluation_results(store, project_id, run_id):
    run = store.run(project_id, run_id)
    folder = store.directory / 'runs' / key(run_id)
    path = folder / 'evaluation.json'
    if not path.is_file():
        raise ValueError('No completed evaluation is available for this run yet.')
    result = json.loads(path.read_text())
    result['reviews'] = run.get('reviews', {})
    result['reviews_revision'] = run.get('reviews_revision', 0)
    result['review_summary'] = {variant: {
        rating: sum(values.get(variant, {}).get('rating') == rating for values in result['reviews'].values())
        for rating in ('correct', 'partly_correct', 'incorrect')}
        for variant in ('baseline', 'candidate')}
    return run, result


def review_output(store, project_id, payload, reviewer):
    run_id = payload.get('run_id')
    _, result = evaluation_results(store, project_id, run_id)
    example_id, variant = payload.get('example_id'), payload.get('variant')
    if example_id not in {r['id'] for r in result['rows']} or variant not in ('baseline', 'candidate'):
        raise ValueError('Choose an answer from this held-out comparison.')
    if payload.get('rating') not in ('correct', 'partly_correct', 'incorrect'):
        raise ValueError('Choose a scientific accuracy rating.')
    note = payload.get('note', '')
    if not isinstance(note, str) or len(note) > 2000:
        raise ValueError('Review notes must be at most 2,000 characters.')
    from .training_store import TrainingConflict
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT state FROM runs WHERE project=? AND id=?', (project_id, run_id)).fetchone()
        current = json.loads(row[0])
        if type(payload.get('reviews_revision')) is not int or payload['reviews_revision'] != current.get('reviews_revision', 0):
            raise TrainingConflict('The answer reviews changed in another tab. Reopen this comparison.')
        current.setdefault('reviews', {}).setdefault(example_id, {})[variant] = {
            'rating': payload['rating'], 'note': note, 'reviewer': reviewer, 'updated': time.time()}
        current['reviews_revision'] = current.get('reviews_revision', 0) + 1
        db.execute('UPDATE runs SET state=? WHERE project=? AND id=?', (json.dumps(current), project_id, run_id))
    return evaluation_results(store, project_id, run_id)[1]


def import_scores(store, project_id, run_id, rows):
    run = store.run(project_id, run_id)
    snapshot = store.snapshot(project_id, run['snapshot_id'])
    reference = {r['id']: r['label'] for r in snapshot['splits']['test']}
    if (not isinstance(rows, list) or len(rows) != len(reference) or
            any(not isinstance(r, dict) for r in rows) or
            len({r.get('id') for r in rows}) != len(rows) or {r.get('id') for r in rows} != set(reference)):
        raise ValueError('Provide exactly one prediction per test example, using the frozen example IDs.')
    labels = [reference[r['id']] for r in rows]
    report = {'dataset_hash': run['dataset_hash'], 'origin': 'externally supplied probabilities; not verified model outputs',
              'baseline': classification_metrics(labels, [r.get('baseline_score') for r in rows]),
              'candidate': classification_metrics(labels, [r.get('candidate_score') for r in rows])}
    atomic_json(store.directory / 'runs' / key(run_id) / 'classification.json', report)
    return report


_RUNTIMES = {}
_LOCK = threading.Lock()


def runtime_for(root):
    with _LOCK:
        if str(root) not in _RUNTIMES:
            _RUNTIMES[str(root)] = TrainingRuntime(root)
        return _RUNTIMES[str(root)]
