from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import time

from .training_validation import grouped_cv_plan, verify_snapshot
from .training_worker import acquire_gpu, atomic, attach_lora, encode_example, load_model, probe


def check_tokenization(snapshot, tokenizer, context):
    verify_snapshot(snapshot)
    rows = snapshot['splits']['train'] + snapshot['splits']['validation']
    encoded = [encode_example(tokenizer, row, context) for row in rows]
    lengths = sorted(len(r['input_ids']) for r in encoded)
    return encoded, {'examples': len(rows), 'splits_checked': ['train', 'validation'],
        'test_tokenized': False, 'min_tokens': lengths[0], 'max_tokens': lengths[-1],
        'total_tokens': sum(lengths), 'answer_tokens': sum(r['answer_tokens'] for r in encoded),
        'truncated_examples': 0, 'context_limit': context}


def adapter_digest(model):
    import torch
    result = hashlib.sha256()
    for name, parameter in model.named_parameters():
        if parameter.requires_grad:
            result.update(name.encode())
            result.update(parameter.detach().contiguous().view(-1).view(torch.uint8).cpu().numpy().tobytes())
    return result.hexdigest()


def forward_check(checkpoint, encoded, lock_path, *, examples=2, rank=16):
    lease = acquire_gpu(lock_path)
    try:
        readiness = probe()
        if not readiness['ready']:
            raise ValueError(readiness['message'])
        import torch
        torch.set_num_threads(4)
        torch.manual_seed(42)
        started = time.monotonic()
        model = attach_lora(load_model(str(checkpoint)), {'rank': rank})
        model.eval()
        trainable = [(name, p) for name, p in model.named_parameters() if p.requires_grad]
        if not trainable or any('lora_' not in name for name, _ in trainable):
            raise ValueError('Unexpected trainable parameters; refusing the preflight.')
        before = adapter_digest(model)
        versions = {name: p._version for name, p in model.named_parameters()}
        results = []
        chosen = sorted(encoded, key=lambda r: (-len(r['input_ids']), r['id']))[:examples]
        with torch.inference_mode():
            for row in chosen:
                tokens = torch.tensor([row['input_ids']], device='cuda')
                labels = torch.tensor([row['labels']], device='cuda')
                kwargs = dict(input_ids=tokens, attention_mask=torch.ones_like(tokens), labels=labels)
                with model.disable_adapter():
                    baseline = float(model(**kwargs).loss)
                candidate = float(model(**kwargs).loss)
                if not math.isfinite(candidate) or not math.isfinite(baseline) or abs(candidate - baseline) > 1e-5:
                    raise ValueError('Initial adapter and base losses are not finite/equivalent.')
                results.append({'id': row['id'], 'tokens': len(row['input_ids']),
                                'baseline_loss': baseline, 'initial_adapter_loss': candidate})
        if before != adapter_digest(model) or any(p._version != versions[name] or p.grad is not None
                                               for name, p in model.named_parameters()):
            raise ValueError('A parameter changed or acquired a gradient during the read-only preflight.')
        return {'passed': True, 'mode': 'forward_only_no_training', 'optimizer_steps': 0, 'backward_calls': 0,
            'adapter_saved': False, 'adapter_unchanged': True, 'environment': readiness,
            'trainable_parameters': sum(p.numel() for _, p in trainable),
            'parameters': sum(p.numel() for p in model.parameters()), 'examples': results,
            'seconds': round(time.monotonic() - started, 2),
            'peak_allocated_gib': torch.cuda.max_memory_allocated() / 1024**3,
            'limitation': 'Forward-only memory does not establish that backward/optimizer training will fit.'}
    finally:
        lease.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Check a frozen training workflow without training or downloading models.')
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--checkpoint', type=Path)
    parser.add_argument('--context', type=int, default=4096)
    parser.add_argument('--folds', type=int, default=5)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--forward-only', action='store_true')
    parser.add_argument('--lock-path', type=Path)
    args = parser.parse_args(argv)
    if not 512 <= args.context <= 8192:
        parser.error('Context must be 512–8192 tokens.')
    if args.forward_only and (not args.checkpoint or not args.lock_path):
        parser.error('Forward-only checking needs a local checkpoint and the host GPU lock path.')
    os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
                      TOKENIZERS_PARALLELISM='false', WANDB_DISABLED='true')
    args.output.mkdir(parents=True, exist_ok=True)
    report = {'mode': 'preflight_no_training', 'optimizer_steps': 0, 'backward_calls': 0, 'passed': False}
    try:
        if args.snapshot.stat().st_size > 100_000_000:
            raise ValueError('Snapshot exceeds the pilot size limit.')
        snapshot = json.loads(args.snapshot.read_text())
        report['dataset'] = verify_snapshot(snapshot)
        report['training_permitted'] = snapshot['manifest'].get('training_permitted', True)
        plan = grouped_cv_plan(snapshot, folds=args.folds, seed=args.seed)
        atomic(args.output / 'cv-plan.json', plan)
        if args.checkpoint:
            from transformers import AutoTokenizer
            tokenizer = AutoTokenizer.from_pretrained(str(args.checkpoint), local_files_only=True, trust_remote_code=False)
            encoded, report['tokenization'] = check_tokenization(snapshot, tokenizer, args.context)
            if args.forward_only:
                report['forward'] = forward_check(args.checkpoint, encoded, args.lock_path)
        report['passed'] = True
    except Exception as exc:
        report['error'] = str(exc)
        atomic(args.output / 'preflight.json', report)
        raise
    atomic(args.output / 'preflight.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
