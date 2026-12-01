from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs

from .training_runtime import evaluation_results, import_scores, review_output, runtime_for
from .training_store import TrainingConflict, TrainingStore
from .web_appearance import with_appearance
from .web_navigation import with_navigation
from .training_sources import registered_pdf_pages
from .training_validation import grouped_cv_plan


HTML = with_navigation(with_appearance('''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fine-tuning · Origin</title><link rel="stylesheet" href="/assets/workspace/workspace.css">
<link rel="stylesheet" href="/assets/workspace/training.css"><style></style></head><body>
<main class="training"><div class="training-heading"><div><h1>Fine-tuning</h1><p>Your papers. Reviewed examples. A separate model adapter.</p></div><a href="/chat">Back to chat</a></div>
<p id="trainingNotice" role="status" aria-live="polite"></p>
<div class="training-layout"><aside><div class="training-row"><h2>Projects</h2><button id="newTraining" type="button">New</button></div><div id="trainingProjects"></div></aside>
<section id="trainingMain"><p>Choose a project or create one. Your library and chat model stay unchanged.</p></section></div></main>
<dialog id="trainingDialog"><button class="dialog-close" id="closeTrainingDialog" type="button" aria-label="Close">×</button><div id="trainingDialogContent"></div></dialog>
<script type="module" src="/assets/workspace/training.mjs"></script></body></html>'''))


def handle_training(handler, query, directory, root, *, reviewer, can_train, token='',
                    payload=None, catalogue=None, extraction_dir=None):
    try:
        store = TrainingStore(directory)
        runtime = runtime_for(root)
        params = parse_qs(query, keep_blank_values=True)
        if payload is None:
            if 'source' in params:
                result = store.source(params.get('project', [''])[0], params['source'][0])
            elif 'export' in params:
                result = store.snapshot(params.get('project', [''])[0], params['export'][0])
            elif 'results' in params:
                _, result = evaluation_results(store, params.get('project', [''])[0], params['results'][0])
            elif 'catalogue' in params:
                search = params['catalogue'][0].casefold().strip()
                if len(search) > 300:
                    raise ValueError('Search is too long.')
                offset = int(params.get('offset', ['0'])[0])
                if not 0 <= offset <= 100000:
                    raise ValueError('Invalid catalogue offset.')
                topic = params.get('topic', [''])[0]
                rows = catalogue()
                matches = [p for p in rows if (not topic or p.get('topic_label') == topic)
                           and all(term in ' '.join(str(p.get(k, '')) for k in
                           ('title', 'author', 'year', 'doi', 'topic_label')).casefold() for term in search.split())]
                result = {'items': [{k: p.get(k, '') for k in ('paper_id', 'title', 'author', 'year')}
                                    for p in matches[offset:offset + 60]], 'total': len(matches),
                          'offset': offset, 'limit': 60,
                          'topics': sorted({str(p['topic_label']) for p in rows if p.get('topic_label')})}
            else:
                result = {'projects': store.projects(), 'runtime': runtime.status(), 'can_train': can_train,
                          'local_token': token,
                          'project': store.get(params['project'][0]) if params.get('project') else None}
        else:
            action = payload.get('action')
            if action in ('probe', 'start', 'evaluate', 'cancel') and not can_train:
                handler.respond_json({'error': 'Training jobs require a host-authorised account.'}, status=403)
                return
            if action == 'prepare':
                result = store.prepare(payload.get('project_id'), payload.get('revision'))
            elif action == 'plan_cv':
                result = grouped_cv_plan(store.snapshot(payload.get('project_id'), payload.get('snapshot_id')),
                                         folds=payload.get('folds', 5), seed=payload.get('seed', 42))
            elif action == 'probe':
                result = runtime.status(probe=True)
            elif action in ('start', 'evaluate'):
                result = runtime.start(store, payload.get('project_id'), payload)
            elif action == 'cancel':
                runtime.cancel(store, payload.get('project_id'), payload.get('run_id'))
                result = {'accepted': True}
            elif action == 'classification':
                result = import_scores(store, payload.get('project_id'), payload.get('run_id'), payload.get('rows'))
            elif action == 'review_output':
                result = review_output(store, payload.get('project_id'), payload, reviewer)
            else:
                from .paths import get_bib_dir, OriginRAGConfigError
                try:
                    bib = get_bib_dir()
                except OriginRAGConfigError:
                    bib = Path(root) / 'bib'
                def load_pdf(paper_id):
                    return registered_pdf_pages(paper_id, metadata_files=[Path(root) / 'data/metadata/papers.tsv',
                        Path(root) / 'data/metadata/paper_registry.tsv'], bib_roots=[bib, Path(root) / 'bib'])
                project_id = store.change(payload, reviewer=reviewer,
                    catalogue=catalogue() if action == 'add_sources' else (), extraction_dir=Path(extraction_dir), pdf_loader=load_pdf)
                result = {'project_id': project_id}
        handler.respond_json(result, extra_headers=[('Cache-Control', 'no-store')])
    except TrainingConflict as exc:
        handler.respond_json({'error': str(exc)}, status=409)
    except (ValueError, TypeError, KeyError) as exc:
        handler.respond_json({'error': str(exc) if isinstance(exc, ValueError) else 'Invalid training request.'}, status=400)
    except OSError:
        handler.respond_json({'error': 'Training files are unavailable. Check host storage and permissions.'}, status=503)
