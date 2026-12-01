from __future__ import annotations

from collections import Counter, defaultdict

from .training_data import digest


def verify_snapshot(snapshot):
    if not isinstance(snapshot, dict) or set(snapshot) != {'manifest', 'splits'}:
        raise ValueError('Expected a frozen OriginRAG dataset export.')
    manifest, splits = snapshot['manifest'], snapshot['splits']
    if digest({'manifest': {k: v for k, v in manifest.items() if k != 'hash'}, 'splits': splits}) != manifest.get('hash'):
        raise ValueError('Frozen dataset integrity check failed.')
    if set(splits) != {'train', 'validation', 'test'} or any(not rows for rows in splits.values()):
        raise ValueError('The dataset needs nonempty train, validation and test splits.')
    seen, groups, papers = set(), {}, {}
    for split, rows in splits.items():
        for row in rows:
            if row['id'] in seen:
                raise ValueError('Duplicate example ID in the frozen dataset.')
            seen.add(row['id'])
            group = row['group']
            if groups.setdefault(group, split) != split:
                raise ValueError('A source group crosses dataset splits.')
            if [m.get('role') for m in row['messages']] != ['system', 'user', 'assistant']:
                raise ValueError('Expected one source-grounded question and checked answer per example.')
            if not all(isinstance(m.get('content'), str) and m['content'].strip() for m in row['messages']):
                raise ValueError('Empty or invalid training message.')
            if not row.get('evidence'):
                raise ValueError('A frozen example has no evidence.')
            for evidence in row['evidence']:
                paper_id = evidence['paper_id']
                if papers.setdefault(paper_id, split) != split:
                    raise ValueError('A paper crosses dataset splits.')
                if manifest['groups'][paper_id] != {'group': group, 'split': split}:
                    raise ValueError('Example source assignment differs from the frozen manifest.')
    if manifest['counts'] != {s: len(rows) for s, rows in splits.items()}:
        raise ValueError('Dataset counts differ from the frozen manifest.')
    return {'dataset_hash': manifest['hash'], 'examples': len(seen), 'source_groups': len(groups),
            'counts': manifest['counts'], 'groups_per_split': dict(Counter(groups.values()))}


def grouped_cv_plan(snapshot, *, folds=5, seed=42):
    audit = verify_snapshot(snapshot)
    if type(folds) is not int or not 2 <= folds <= 10 or type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError('Use 2–10 folds and a non-negative 32-bit seed.')
    development = snapshot['splits']['train'] + snapshot['splits']['validation']
    groups = defaultdict(list)
    for row in development:
        groups[row['group']].append(row['id'])
    if len(groups) < max(folds, 4):
        raise ValueError('Too few development groups for grouped CV and separate early-stopping validation.')
    buckets, sizes = [set() for _ in range(folds)], [0] * folds
    for group in sorted(groups, key=lambda g: (-len(groups[g]), digest([seed, g]))):
        i = min(range(folds), key=lambda i: (sizes[i], len(buckets[i]), i))
        buckets[i].add(group)
        sizes[i] += len(groups[group])
    rows_by_id = {r['id']: r for r in development}
    assignments = []
    warnings = ['Folds are balanced by example count, not guaranteed stratified by biological task or outcome.',
                'CV results guide development; they are not an independent final quality estimate.',
                'Start each fold from the same base checkpoint and fresh adapter. Never carry weights between folds.']
    for i, assessment in enumerate(buckets):
        remaining = sorted(set(groups) - assessment, key=lambda g: digest([seed, i, 'early-stop', g]))
        if len(remaining) < 2:
            raise ValueError('Each CV fold needs separate training and early-stopping groups.')
        n_stop = min(len(remaining) - 1, max(1, round(.15 * len(remaining))))
        subsets = {'train': set(remaining[n_stop:]), 'validation': set(remaining[:n_stop]), 'assessment': assessment}
        ids = {name: sorted(e for g in subset for e in groups[g]) for name, subset in subsets.items()}
        labels = {name: dict(Counter(str(rows_by_id[e]['label']) for e in values)) for name, values in ids.items()}
        if not {'0', '1'} <= set(labels['assessment']):
            warnings.append(f'Fold {i + 1}: ROC-AUC is unavailable unless assessment examples contain both binary classes.')
        assignments.append({'fold': i + 1, 'example_ids': ids,
                            'groups': {name: sorted(values) for name, values in subsets.items()},
                            'counts': {name: len(values) for name, values in ids.items()}, 'labels': labels})
    plan = {'schema': 1, 'purpose': 'preparation_only_no_training', **audit, 'seed': seed, 'folds': assignments,
            'final_test_ids': sorted(r['id'] for r in snapshot['splits']['test']),
            'final_test_groups': sorted({r['group'] for r in snapshot['splits']['test']}),
            'final_test_evaluated': False, 'warnings': warnings}
    plan['hash'] = digest(plan)
    return plan


def cv_training_payload(snapshot, plan, fold):
    verify_snapshot(snapshot)
    if plan.get('dataset_hash') != snapshot['manifest']['hash'] or digest({k: v for k, v in plan.items() if k != 'hash'}) != plan.get('hash'):
        raise ValueError('CV plan does not match this frozen dataset.')
    expected = grouped_cv_plan(snapshot, folds=len(plan['folds']), seed=plan['seed'])
    if expected != plan:
        raise ValueError('The CV plan was modified. Regenerate it from the frozen dataset.')
    if type(fold) is not int or not 1 <= fold <= len(plan['folds']):
        raise ValueError('Invalid CV fold number.')
    selected = plan['folds'][fold - 1]['example_ids']
    rows = {r['id']: r for s in ('train', 'validation') for r in snapshot['splits'][s]}
    return {'plan_hash': plan['hash'], 'dataset_hash': plan['dataset_hash'], 'fold': fold,
            'splits': {s: [rows[i] for i in selected[s]] for s in ('train', 'validation')}}
