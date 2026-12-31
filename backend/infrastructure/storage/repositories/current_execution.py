"""Execution facts stored directly on a single current Matrix."""
from datetime import datetime
import json

from sqlalchemy import select

from backend.domain.step_execution import ExecutionStart
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixVersionModel as Matrix,
)


_KEY = ('group_id', 'row_id', 'step_token')
_FIELDS = {*_KEY, 'state', 'tested_at', 'last_changed'}


def decode_start(raw):
    """A saved execution time belongs only to a real, still recorded Tested action."""
    if not isinstance(raw, str):
        raise ValueError('Invalid current Matrix execution data.')
    entries = json.loads(raw)
    if not isinstance(entries, list):
        raise ValueError('Invalid current Matrix execution data.')
    states, times, changed = {}, {}, {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.keys() != _FIELDS:
            raise ValueError('Invalid current Matrix execution fields.')
        key = tuple(entry[field] for field in _KEY)
        if not all(isinstance(v, str) and v.strip() and len(v) <= 256 for v in key) or key in states:
            raise ValueError('Missing or duplicate current Matrix execution identity.')
        state, at = entry['state'], entry['tested_at']
        if state == 'tested':
            if not isinstance(at, str) or datetime.fromisoformat(at).tzinfo is None:
                raise ValueError('Missing current Matrix execution time.')
            times[key] = at
        elif state not in ('not_tested', 'unknown') or at is not None:
            raise ValueError('Invalid current Matrix execution state.')
        states[key] = state
        revision = entry['last_changed']
        if type(revision) is not int or not 0 < revision < 2**53:
            raise ValueError('Invalid step change counter.')
        changed[key] = revision
    return ExecutionStart(states, times, changed)


def encode_start(start):
    entries = [dict(zip(_KEY, key, strict=True), state=state, tested_at=start.tested_at.get(key),
                    last_changed=start.last_changed[key])
               for key, state in sorted(start.states.items())]
    raw = json.dumps(entries, ensure_ascii=False, separators=(',', ':'))
    decode_start(raw)
    return raw


def current_starts(session, matrix_ids, *, inconsistent=None):
    """NULL identifies legacy storage. A corrupt current plan must never fall back to legacy reads."""
    starts = {}
    query = select(Matrix.project_id, Matrix.confirmed_matrix_id, Matrix.current_execution_json).where(
        Matrix.confirmed_matrix_id.in_(matrix_ids), Matrix.current_execution_json.is_not(None))
    for project, matrix, raw in session.execute(query):
        try:
            starts[matrix] = decode_start(raw)
        except ValueError:
            if inconsistent is None:
                raise
            inconsistent.add(project)
            starts[matrix] = ExecutionStart({}, {})
    return starts


def _observations(session):
    """Share the first plan read across repositories, only within this write transaction."""
    transaction = session.get_transaction()
    seen, revisions = session.info.get('observed_current_plans', (None, {}))
    if seen is not transaction:
        revisions = {}
        session.info['observed_current_plans'] = (transaction, revisions)
    return revisions


def observe_current_plan(session, version):
    if version.current_execution_json is not None:
        _observations(session).setdefault(version.confirmed_matrix_id, version.confirmed_revision)


def observed_revision(session, matrix_id):
    return _observations(session).get(matrix_id)


def is_current_plan(session, matrix_id):
    if observed_revision(session, matrix_id) is not None:
        return True
    return session.scalar(select(Matrix.current_execution_json.is_not(None)).where(
        Matrix.confirmed_matrix_id == matrix_id))
