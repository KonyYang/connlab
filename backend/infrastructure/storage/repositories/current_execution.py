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
    return read_current(raw)[0]


def read_current(raw):
    """Retired exclusions are private receipts, never steps or inputs to progress."""
    if not isinstance(raw, str):
        raise ValueError('Invalid current Matrix execution data.')
    entries = json.loads(raw)
    floor, withdrawn = 0, []
    if isinstance(entries, dict) and entries.keys() == {'steps', 'counter', 'withdrawn_exclusions'}:
        floor, withdrawn, entries = entries['counter'], entries['withdrawn_exclusions'], entries['steps']
        if type(floor) is not int or not 0 <= floor < 2**53:
            raise ValueError('Invalid current Matrix execution counter.')
        if not isinstance(withdrawn, list) or any(
            not isinstance(item, dict) or item.keys() != {*_KEY, 'request_id', 'saved_at', 'reason'}
            or not all(isinstance(v, str) and v.strip() for v in item.values()) for item in withdrawn
        ):
            raise ValueError('Invalid withdrawn applicability note.')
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
    return ExecutionStart(states, times, changed, floor), withdrawn


def encode_start(start, withdrawn=()):
    entries = [dict(zip(_KEY, key, strict=True), state=state, tested_at=start.tested_at.get(key),
                    last_changed=start.last_changed[key])
               for key, state in sorted(start.states.items())]
    # Keep the compact list unless deletion removed the highest change counter or a private note.
    if withdrawn or start.revision > max(start.last_changed.values(), default=0):
        entries = dict(steps=entries, counter=start.revision, withdrawn_exclusions=list(withdrawn))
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
