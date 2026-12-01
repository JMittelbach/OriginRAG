import json
from types import SimpleNamespace

import pytest

from originrag import training_worker as worker


def test_current_transformers_chat_template_format_is_requested_explicitly():
    class Tokenizer:
        def apply_chat_template(self, messages, **kwargs):
            tokens = [1, 2] if len(messages) == 2 else [1, 2, 3, 4]
            return tokens if kwargs.get('return_dict') is False else {'input_ids': tokens}
    row = {'id': 'test', 'messages': [{}, {}, {}]}
    assert worker.encode_example(Tokenizer(), row, 100)['labels'] == [-100, -100, 3, 4]


@pytest.mark.parametrize('invalid', [[], [True, 2], [[1, 2]], [-1, 2], {'input_ids': [1, 2]}, None])
def test_invalid_token_sequences_cannot_bypass_answer_masking(invalid):
    class Tokenizer:
        def apply_chat_template(self, messages, **kwargs):
            return invalid if len(messages) == 2 else [1, 2, 3, 4]
    with pytest.raises(ValueError, match='safely mask'):
        worker.encode_example(Tokenizer(), {'id': 'test', 'messages': [{}, {}, {}]}, 100)


@pytest.fixture
def gpu_environment(monkeypatch):
    monkeypatch.delenv('CUDA_VISIBLE_DEVICES', raising=False)
    monkeypatch.setenv('ORIGINRAG_TRAINING_MIN_VRAM_GB', '28')
    occupied = []
    def query(args, **kwargs):
        result = '\n'.join(occupied) if 'apps=' in args[1] else '0, GPU-first, 44000, 0\n1, GPU-second, 44000, 0'
        return SimpleNamespace(stdout=result)
    monkeypatch.setattr(worker.subprocess, 'run', query)
    return occupied


def test_gpu_admission_skips_busy_cards_and_locks(tmp_path, gpu_environment, monkeypatch):
    gpu_environment.append('GPU-first')
    lease = worker.acquire_gpu(tmp_path / 'gpu.lock')
    try:
        assert worker.os.environ['CUDA_VISIBLE_DEVICES'] == 'GPU-second'
        with pytest.raises(BlockingIOError):
            worker.acquire_gpu(tmp_path / 'gpu.lock')
    finally:
        lease.close()


@pytest.mark.parametrize('visible', ['', '-1', '0', 'GPU-first'])
def test_gpu_admission_respects_existing_device_restrictions(tmp_path, gpu_environment, monkeypatch, visible):
    gpu_environment.append('GPU-first')
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES', visible)
    with pytest.raises(ValueError, match='No idle GPU'):
        worker.acquire_gpu(tmp_path / 'gpu.lock')


def test_progress_never_serializes_nonfinite_metrics_and_honours_cancel(tmp_path):
    progress = worker.Progress(tmp_path)
    try:
        progress.point(step=1, train_loss=1.4)
        assert json.loads((tmp_path / 'status.json').read_text())['step'] == 1
        with pytest.raises(ValueError, match='non-finite'):
            progress.point(step=2, train_loss=float('nan'))
        assert json.loads((tmp_path / 'status.json').read_text())['step'] == 1
        (tmp_path / 'cancel.json').write_text('{}')
        with pytest.raises(InterruptedError):
            progress.check_cancel()
    finally:
        progress.stopped.set()
        progress.thread.join(timeout=2)


def test_direct_worker_invocation_cannot_train_a_technical_fixture(tmp_path, monkeypatch):
    (tmp_path / 'spec.json').write_text(json.dumps({'dataset': {'manifest': {'training_permitted': False}}}))
    monkeypatch.setattr(worker, 'acquire_gpu', lambda _: pytest.fail('GPU must not be touched.'))
    monkeypatch.setattr(worker.signal, 'signal', lambda *args: None)
    worker.run(tmp_path)
    status = json.loads((tmp_path / 'status.json').read_text())
    assert status['state'] == 'failed'
    assert 'Technical preflight' in status['message']
    assert not (tmp_path / 'adapter').exists()
