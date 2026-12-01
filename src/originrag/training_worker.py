from __future__ import annotations

import importlib.metadata
import json
import math
import os
from pathlib import Path
import random
import re
import signal
import subprocess
import sys
import threading
import time


def atomic(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        os.chmod(temporary, 0o600)
        json.dump(data, handle, ensure_ascii=False, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def probe():
    versions = {}
    for package in ('torch', 'transformers', 'peft', 'accelerate', 'safetensors'):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            return {'ready': False, 'message': f'Missing training dependency: {package}.', 'versions': versions}
    if int(versions['transformers'].split('.')[0]) < 5:
        return {'ready': False, 'message': 'This worker requires Transformers 5 or newer.', 'versions': versions}
    import torch
    ready = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    return {'ready': ready, 'message': 'CUDA / BF16 available.' if ready else 'A CUDA GPU with BF16 support is required.',
            'versions': versions, 'gpu': torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}


def encode_example(tokenizer, row, context):
    conversation = row['messages']
    prompt = tokenizer.apply_chat_template(conversation[:-1], tokenize=True, add_generation_prompt=True,
                                           enable_thinking=False, return_dict=False)
    full = tokenizer.apply_chat_template(conversation, tokenize=True, add_generation_prompt=False,
                                         enable_thinking=False, return_dict=False)
    if not isinstance(prompt, list) or not isinstance(full, list) or not prompt or not all(
            type(token) is int and token >= 0 for token in full + prompt) or full[:len(prompt)] != prompt or len(full) <= len(prompt):
        raise ValueError('The checkpoint chat template cannot safely mask this answer. No training was started.')
    if len(full) > context:
        raise ValueError(f"Example {row['id']} needs {len(full)} tokens, exceeding {context}. Shorten it or increase context; it was not truncated.")
    return {'id': row['id'], 'input_ids': full, 'labels': [-100] * len(prompt) + full[len(prompt):],
            'prompt_ids': prompt, 'answer_tokens': len(full) - len(prompt)}


def load_model(path):
    import torch
    from transformers import AutoConfig, AutoModelForCausalLM, AutoModelForImageTextToText
    config = AutoConfig.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    loader = AutoModelForImageTextToText if getattr(config, 'model_type', '') == 'qwen3_5' else AutoModelForCausalLM
    model = loader.from_pretrained(path, local_files_only=True, trust_remote_code=False,
        dtype=torch.bfloat16, device_map={'': 0}, attn_implementation='sdpa', use_safetensors=True)
    model.config.use_cache = False
    if getattr(model.config, 'text_config', None) is not None:
        model.config.text_config.use_cache = False
    return model


def attach_lora(model, config):
    from peft import LoraConfig, get_peft_model
    target_names = [name for name, _ in model.named_modules()
        if name.rsplit('.', 1)[-1] in {'q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj'}
        and 'visual' not in name and 'vision' not in name]
    if not target_names:
        raise ValueError('No supported text LoRA layers found in this checkpoint.')
    return get_peft_model(model, LoraConfig(r=config['rank'], lora_alpha=config['rank'] * 2,
        lora_dropout=.05, target_modules=target_names, bias='none', task_type='CAUSAL_LM'))


class Progress:
    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.RLock()
        self.stopped = threading.Event()
        self.cancelled = False
        self.state = {'state': 'loading', 'phase': 'Checking the worker', 'step': 0, 'total_steps': 0,
                      'metrics': [], 'started': time.time()}
        self.write()
        self.thread = threading.Thread(target=self._heartbeat, daemon=True)
        self.thread.start()

    def write(self, **fields):
        with self.lock:
            self.state.update(fields, updated=time.time())
            atomic(self.folder / 'status.json', self.state)

    def point(self, **fields):
        if any(isinstance(v, float) and not math.isfinite(v) for v in fields.values()):
            raise ValueError('Training produced a non-finite metric and was stopped.')
        with self.lock:
            self.state['metrics'].append(fields)
            self.state['metrics'] = self.state['metrics'][-2100:]
            self.write(step=fields.get('step', self.state['step']))

    def _heartbeat(self):
        while not self.stopped.wait(10):
            self.write()

    def check_cancel(self):
        if self.cancelled or (self.folder / 'cancel.json').exists():
            raise InterruptedError('Cancelled. The most recent completed adapter checkpoint is retained.')


def acquire_gpu(lock_path):
    import fcntl
    handle = open(lock_path, 'a+')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check = subprocess.run(['nvidia-smi', '--query-compute-apps=gpu_uuid', '--format=csv,noheader'],
                               capture_output=True, text=True, timeout=8, check=True)
        occupied = {line.strip() for line in check.stdout.splitlines()}
        cards = subprocess.run(['nvidia-smi', '--query-gpu=index,uuid,memory.free,utilization.gpu',
                                '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=8, check=True)
        minimum = float(os.environ.get('ORIGINRAG_TRAINING_MIN_VRAM_GB', '28'))
        if not math.isfinite(minimum) or minimum < 2:
            raise ValueError('Invalid host training VRAM budget.')
        visible = os.environ.get('CUDA_VISIBLE_DEVICES')
        allowed = None if visible is None else {v.strip() for v in visible.split(',') if v.strip()}
        for line in cards.stdout.splitlines():
            index, gpu_id, free, load = (v.strip() for v in line.split(','))
            if allowed is not None and index not in allowed and not any(
                    value.startswith('GPU-') and gpu_id.startswith(value) for value in allowed):
                continue
            if gpu_id not in occupied and float(load) <= 5 and float(free) * 1024**2 >= minimum * 1e9:
                os.environ['CUDA_VISIBLE_DEVICES'] = gpu_id
                return handle
        raise ValueError('No idle GPU has the configured memory headroom. Existing model processes were not unloaded.')
    except BaseException:
        handle.close()
        raise


def run(folder):
    os.umask(0o077)
    progress = Progress(folder)
    lease = None
    def cancelled(*_):
        progress.cancelled = True
    signal.signal(signal.SIGTERM, cancelled)
    signal.signal(signal.SIGINT, cancelled)
    try:
        spec = json.loads((folder / 'spec.json').read_text())
        if spec['dataset']['manifest'].get('training_permitted') is False:
            raise ValueError('Technical preflight fixtures cannot be used for training or model evaluation.')
        progress.check_cancel()
        lease = acquire_gpu(spec['lock_path'])
        readiness = probe()
        if not readiness['ready']:
            raise ValueError(readiness['message'])
        atomic(folder / 'environment.json', readiness)
        import torch
        from transformers import AutoTokenizer
        from peft import PeftModel

        cfg = spec['options']
        random.seed(spec['dataset']['manifest']['seed'])
        torch.manual_seed(spec['dataset']['manifest']['seed'])
        tokenizer = AutoTokenizer.from_pretrained(spec['model_path'], local_files_only=True, trust_remote_code=False)
        rows = {split: [encode_example(tokenizer, row, cfg['context']) for row in values]
                for split, values in spec['dataset']['splits'].items()}
        progress.check_cancel()
        progress.write(phase='Loading the local training checkpoint', total_steps=cfg['steps'])
        model = load_model(spec['model_path'])
        progress.check_cancel()
        if spec['mode'] == 'evaluate':
            model = PeftModel.from_pretrained(model, spec['adapter_path'], is_trainable=False, local_files_only=True)
            model.eval()
            results = []
            chosen = list(zip(spec['dataset']['splits']['test'], rows['test']))[:50]
            progress.write(state='evaluating', phase='Comparing baseline and adapter on held-out questions',
                           total_steps=len(chosen), step=0)
            for i, (original, encoded) in enumerate(chosen):
                result = {'id': original['id'], 'question': original['messages'][-2]['content'],
                          'reference': original['messages'][-1]['content']}
                for name in ('baseline', 'candidate'):
                    progress.check_cancel()
                    from contextlib import nullcontext
                    with model.disable_adapter() if name == 'baseline' else nullcontext():
                        tensor = torch.tensor([encoded['prompt_ids']], device='cuda')
                        start = time.monotonic()
                        with torch.inference_mode():
                            generated = model.generate(input_ids=tensor, attention_mask=torch.ones_like(tensor),
                                do_sample=False, max_new_tokens=min(768, cfg['context'] - tensor.shape[1]),
                                pad_token_id=tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id,
                                use_cache=True)
                        token_ids = generated[0, tensor.shape[1]:]
                        result[name] = tokenizer.decode(token_ids, skip_special_tokens=True)
                        result[name + '_seconds'] = round(time.monotonic() - start, 3)
                        result[name + '_tokens'] = len(token_ids)
                results.append(result)
                progress.write(step=i + 1)
            atomic(folder / 'evaluation.json', {'dataset_hash': spec['dataset']['manifest']['hash'],
                'test_total': len(rows['test']), 'evaluated': len(results), 'selection': 'first 50 by frozen example ID',
                'needs_human_review': True, 'rows': results})
            progress.write(state='completed', phase='Comparison ready for human review')
            return
        model = attach_lora(model, cfg)
        model.enable_input_require_grads()
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
        optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=cfg['learning_rate'])
        progress.write(state='running', phase='Training · validation never updates weights')

        def loss(row):
            tokens = torch.tensor([row['input_ids']], device='cuda')
            labels = torch.tensor([row['labels']], device='cuda')
            return model(input_ids=tokens, attention_mask=torch.ones_like(tokens), labels=labels).loss

        def validate():
            model.eval()
            numerator, denominator = 0., 0
            with torch.inference_mode():
                for row in rows['validation']:
                    progress.check_cancel()
                    numerator += float(loss(row)) * row['answer_tokens']
                    denominator += row['answer_tokens']
            model.train()
            return numerator / denominator

        initial = validate()
        progress.point(step=0, validation_loss=initial, gpu_peak_gib=torch.cuda.max_memory_allocated() / 1024**3)
        best, stale, index = float('inf'), 0, 0
        training = rows['train'][:]
        evaluation_interval = max(1, math.ceil(cfg['steps'] / 10))
        model.train()
        for step in range(1, cfg['steps'] + 1):
            progress.check_cancel()
            started, total, tokens = time.monotonic(), 0., 0
            optimizer.zero_grad(set_to_none=True)
            for _ in range(cfg['accumulation']):
                progress.check_cancel()
                if index % len(training) == 0:
                    random.shuffle(training)
                row = training[index % len(training)]
                index += 1
                value = loss(row)
                if not torch.isfinite(value):
                    raise ValueError('Non-finite training loss. Stopped without publishing the adapter.')
                (value / cfg['accumulation']).backward()
                total += float(value.detach())
                tokens += len(row['input_ids'])
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
            optimizer.step()
            metrics = {'step': step, 'train_loss': total / cfg['accumulation'],
                       'training_tokens_per_second': tokens / max(.001, time.monotonic() - started),
                       'gpu_peak_gib': torch.cuda.max_memory_allocated() / 1024**3}
            if step % evaluation_interval == 0 or step == cfg['steps']:
                progress.write(phase='Checking validation loss')
                score = validate()
                if not math.isfinite(score):
                    raise ValueError('Non-finite validation loss. Training stopped.')
                metrics['validation_loss'] = score
                if score < best:
                    best, stale = score, 0
                    model.save_pretrained(folder / 'adapter', safe_serialization=True)
                    tokenizer.save_pretrained(folder / 'adapter')
                    atomic(folder / 'best.json', {'step': step, 'validation_loss': score})
                else:
                    stale += 1
            progress.point(**metrics)
            progress.write(phase='Training · validation never updates weights')
            if stale >= 3:
                break
        progress.write(state='completed', phase='Adapter saved · not activated in chat',
                       stopped_early=step < cfg['steps'], baseline_validation_loss=initial, best_validation_loss=best)
    except InterruptedError as exc:
        progress.write(state='cancelled', message=str(exc))
    except Exception as exc:
        progress.write(state='failed', message=str(exc)[:600])
        import traceback
        traceback.print_exc()
    finally:
        progress.stopped.set()
        progress.thread.join(timeout=2)
        if lease:
            lease.close()


if __name__ == '__main__':
    if sys.argv[1:] == ['--probe']:
        print(json.dumps(probe()))
    elif len(sys.argv) == 2:
        run(Path(sys.argv[1]))
    else:
        raise SystemExit('Usage: training_worker.py --probe | RUN_DIRECTORY')
