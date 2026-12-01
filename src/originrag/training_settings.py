from __future__ import annotations

import math


def options(raw):
    if not isinstance(raw, dict) or set(raw) - {'steps', 'context', 'learning_rate', 'rank', 'accumulation'}:
        raise ValueError('Unsupported training settings.')
    result = {'steps': 100, 'context': 4096, 'learning_rate': 0.0001, 'rank': 16, 'accumulation': 4, **raw}
    for name, lower, upper in [('steps', 1, 2000), ('context', 512, 8192), ('rank', 4, 64), ('accumulation', 1, 32)]:
        if type(result[name]) is not int or not lower <= result[name] <= upper:
            raise ValueError(f'{name} must be an integer from {lower} to {upper}.')
    rate = result['learning_rate']
    if type(rate) not in (int, float) or not math.isfinite(rate) or not 1e-6 <= rate <= .001:
        raise ValueError('Learning rate must be between 0.000001 and 0.001.')
    return result


def split_settings(seed=42, validation=15, test=15):
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError('Seed must be a non-negative 32-bit integer.')
    if (type(validation) is not int or type(test) is not int or
            not 5 <= validation <= 30 or not 5 <= test <= 30 or validation + test > 50):
        raise ValueError('Validation and test shares must each be 5–30%, with at least 50% for training.')
    return {'seed': seed, 'validation': validation, 'test': test}


def preparation_settings(raw):
    if not isinstance(raw, dict) or set(raw) - {'model', 'options', 'seed', 'validation', 'test', 'folds'}:
        raise ValueError('Unsupported preparation settings.')
    model = raw.get('model', '')
    if not isinstance(model, str) or len(model) > 120 or any(ord(c) < 32 for c in model):
        raise ValueError('Choose a configured training checkpoint.')
    folds = raw.get('folds', 5)
    if type(folds) is not int or not 2 <= folds <= 10:
        raise ValueError('Use 2–10 cross-validation folds.')
    return {**split_settings(raw.get('seed', 42), raw.get('validation', 15), raw.get('test', 15)),
            'model': model, 'folds': folds, 'options': options(raw.get('options', {}))}
