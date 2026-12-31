"""Replay a single Matrix's explicit execution history without inferring any steps."""
from datetime import datetime
from dataclasses import dataclass, field, replace
import re
from uuid import UUID


_COMMAND = {'action', 'matrix_id', 'group_id', 'revision', 'request_id'}
_STEP = {'group_id', 'row_id', 'step_token'}


def inverse_changes(event):
    return [dict(change, before=change['after'], after=change['before']) for change in event['changes']]


def _require(condition):
    if not condition:
        raise ValueError('Inconsistent Tested history.')


def _identity(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and value.strip()


def _validate_event(event, revision, previous, requests):
    _require(isinstance(event, dict) and set(event) == {'command', 'changes', 'saved_at', 'actor'})
    actor = event['actor']
    _require(actor is None or (_identity(actor) and len(actor) <= 80))
    _require(isinstance(event['saved_at'], str) and datetime.fromisoformat(event['saved_at']).tzinfo)
    command, changes = event['command'], event['changes']
    _require(isinstance(command, dict) and _COMMAND <= command.keys())
    _require(_identity(command['matrix_id']) and _identity(command['group_id']))
    _require(type(command['revision']) is int and command['revision'] == revision)
    request_id = command['request_id']
    _require(_identity(request_id) and request_id == str(UUID(request_id)) and request_id not in requests)
    requests.add(request_id)
    _require(isinstance(changes, list) and changes)
    if previous:
        _require(command['matrix_id'] == previous['command']['matrix_id'])
    if command['action'] == 'undo':
        _require(command.keys() == _COMMAND | {'undo_request_id'} and previous)
        prior = previous['command']
        _require(prior['action'] != 'undo' and command['undo_request_id'] == prior['request_id']
                 and command['group_id'] == prior['group_id'] and changes == inverse_changes(previous))
    else:
        _require(command['action'] in ('test', 'clear'))
        _require(command.keys() in (_COMMAND | {'scope'}, _COMMAND | _STEP))
        if 'row_id' in command:
            _require(len(changes) == 1 and isinstance(changes[0], dict)
                     and all(changes[0].get(k) == command[k] for k in _STEP))
        else:
            _require(isinstance(command['scope'], str) and re.fullmatch('[0-9a-f]{64}', command['scope']))


@dataclass(frozen=True)
class ExecutionStart:
    states: dict
    tested_at: dict
    last_changed: dict = field(default_factory=dict)
    revision_floor: int = 0

    @property
    def revision(self):
        return max(self.revision_floor, max(self.last_changed.values(), default=0))


def validate_history(payloads, *, initial: ExecutionStart | None = None):
    """Check ordered commands including exact undo scope, for local reads and portable imports."""
    states, requests, previous = dict(initial.states) if initial else {}, set(), None
    for revision, event in enumerate(payloads):
        _validate_event(event, revision, previous, requests)
        command = event['command']
        for change in event['changes']:
            _require(isinstance(change, dict) and change.keys() == _STEP | {'before', 'after'})
            _require(all(_identity(change[field]) for field in _STEP))
            key = (change['group_id'], change['row_id'], change['step_token'])
            _require(key[0] == command['group_id'] and states.get(key, 'unknown') == change['before'])
            if command['action'] == 'test':
                _require(change['before'] != 'tested' and change['after'] == 'tested')
            elif command['action'] == 'clear':
                _require(change['before'] == 'tested' and change['after'] == 'not_tested')
            states[key] = change['after']
        previous = event
    return states


def replay_bound_steps(ordered_matrices, steps, histories):
    """Translate real executions only, without writing synthetic events or group attestations."""
    from backend.domain.group_progress import test_times
    retained, initial = {}, {}
    for matrix in ordered_matrices:
        bindings = steps.get(matrix, {})
        carried = {key: retained[scope] for key, scope in bindings.items() if scope in retained}
        starting = ExecutionStart({key: state for key, (state, _) in carried.items()},
                                  {key: at for key, (_, at) in carried.items() if at})
        initial[matrix] = starting
        events = histories.get(matrix, ())
        states = validate_history(events, initial=starting)
        times = test_times(events, initial=starting)
        for key, state in states.items():
            if key in bindings:
                retained[bindings[key]] = state, times.get(key)
    return initial


def separate_open_retests(snapshot, previous_id, prior_steps, management):
    """The original test remains recorded. It cannot stand in for an outstanding retest."""
    from backend.domain.group_management import active_events
    pending = {(event['group_id'], step['row_id'], step['step_token'])
               for key, event in active_events(management).items()
               if event['matrix_id'] == previous_id and event['action'] == 'request'
               for step in event['steps'] if step['retest_id'] == key}
    if not pending:
        return snapshot
    affected = {q.step_id or q.confirmed_step_quantity_id for q in prior_steps
                if (q.confirmed_group_id, q.confirmed_row_id,
                    str(q.step_sequence) + (q.step_suffix_note or '')) in pending}
    return replace(snapshot, step_quantities=tuple(
        replace(q, execution_scope_id=None) if q.step_id in affected else q for q in snapshot.step_quantities))
