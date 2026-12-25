"""Bind one dispatch identity and estimate, then append its completion event."""
from __future__ import annotations

import fcntl
import json
import math
import os
import tempfile
from pathlib import Path
from time import time


def _temporary(target, row):
    descriptor, name = tempfile.mkstemp(prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(row, stream)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _sync_directory(target):
    descriptor = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def create(path, *, run_id, estimate, model, kind):
    if not run_id or not str(run_id).strip():
        raise ValueError('--receipt requires --run-id from the dispatch result')
    quantiles = {key: estimate.get(key) for key in ('p50', 'p80', 'p90')}
    for key, value in quantiles.items():
        if value is None and key == 'p90':
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('dispatch receipt requires positive finite P50 and P80')
    if quantiles['p80'] < quantiles['p50']:
        raise ValueError('P80 must be at least P50')
    now = time()
    row = dict(v=1, run_id=str(run_id), estimate=quantiles, model=model, kind=kind,
               dispatched_at=now, events=[dict(action='dispatch', at=now, run_id=str(run_id))])
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = _temporary(target, row)
    try:
        # Hard linking publishes a complete file while refusing an existing dispatch identity.
        os.link(temporary, target)
        _sync_directory(target)
    finally:
        temporary.unlink(missing_ok=True)
    return row


def complete(path):
    """Capture a completion notification once under the receipt's file lock."""
    target = Path(path)
    with target.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        row = json.loads(target.read_text())
        if 'completed_at' not in row:
            row['completed_at'] = time()
            row['events'].append(dict(action='complete', at=row['completed_at'], run_id=row['run_id']))
            temporary = _temporary(target, row)
            try:
                temporary.replace(target)
                _sync_directory(target)
            finally:
                temporary.unlink(missing_ok=True)
    return row
