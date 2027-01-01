"""Project and Matrix scoped append-only Chapter 6 revisions."""
import json
import logging

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.step_execution import validate_history
from .current_execution import current_starts, is_current_plan, observed_revision
from .step_continuity import continued_drafts, initial_progress, prior_keys
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixStepQuantityModel as Quantity, ConfirmedMatrixVersionModel,
)
from backend.infrastructure.storage.models_report_authoring import (
    ReportAuthoringRevisionModel, ResultsWorksheetRevisionModel as Revision, StepExecutionRevisionModel as Execution,
)


class WorksheetRepository:
    def __init__(self, session):
        self.session = session

    def _latest_report(self, project_id):
        report = ReportAuthoringRevisionModel
        return (select(report.payload_json).where(report.project_id == project_id)
                .order_by(report.revision.desc()).limit(1).scalar_subquery())

    def has_outputs(self, project_id):
        outputs = func.json_array_length(self._latest_report(project_id), '$.outputs')
        return bool(self.session.scalar(select(outputs)))

    def project_identity(self, project_id):
        project = self.session.get(ProjectModel, project_id, populate_existing=True)
        return [project.project_id, project.project_no, project.product_name, project.requestor,
                project.business_unit, project.status, project.lifecycle_state, project.registry_state,
                project.registry_changed_at]

    def active_project(self, project_id):
        state = select(ProjectModel.registry_state).where(ProjectModel.project_id == project_id)
        return self.session.scalar(state) == 'active'

    def delivery_unfinished(self, project_id):
        delivery = func.json_extract(self._latest_report(project_id), '$.delivery')
        return self.session.scalar(select(func.coalesce(func.json_extract(delivery, '$.status'),
                                                         'pending')).where(delivery.is_not(None))) not in (None, 'completed')

    def associated_steps(self, project_id, matrix_id):
        """Use the same execution-scoped links for worksheet suggestions and progress."""
        linked, _ = self.professional_exclusions(project_id, matrix_id)
        return linked

    def current_step_references(self, project_id, matrix_id):
        if is_current_plan(self.session, matrix_id):
            return {}
        return prior_keys(self.session, project_id, matrix_id)

    def worksheet_revision(self, project_id, matrix_id, key, version):
        payload = self.session.scalar(select(Revision.payload_json).where(
            Revision.project_id == project_id, Revision.matrix_id == matrix_id,
            Revision.group_id == key[0], Revision.row_id == key[1], Revision.step_token == key[2],
            Revision.version == version))
        return json.loads(payload) if payload else None

    def protected_detail_source(self, project_id, matrix_id, key, *, ordinary_history=False):
        """Check the original scope. A continuation intentionally omits earlier signatures."""
        from backend.infrastructure.storage.models_report_authoring import MeasurementReviewRevisionModel as Review
        from backend.infrastructure.storage.models_result_dataset import ResultDatasetRevisionModel as Dataset

        addresses = {(matrix_id, *key)}
        if not is_current_plan(self.session, matrix_id):
            addresses.update(prior_keys(self.session, project_id, matrix_id, key))
        fields = ('revocation', 'measurement_id', 'temperature_basis')
        if not ordinary_history:
            fields += ('decision', 'reviewed_scope')
        protected = select(Revision.version).where(
            Revision.project_id == project_id,
            tuple_(Revision.matrix_id, Revision.group_id, Revision.row_id, Revision.step_token).in_(addresses),
            or_(*(func.json_extract(Revision.payload_json, '$.' + field).is_not(None) for field in fields)))
        if self.session.scalar(protected.limit(1)) is not None:
            return True
        # Read only target identities from retained professional records, never the readings.
        for model, matrix, path, names in (
                (Review, Review.matrix_id, '$.rows', ('group_id', 'row_id', 'step_token')),
                (Dataset, Dataset.confirmed_matrix_id, '$.entries',
                 ('confirmed_group_id', 'confirmed_row_id', 'matrix_step_token'))):
            entries = func.json_each(model.payload_json, path).table_valued('value', joins_implicitly=True)
            keys = [func.json_extract(entries.c.value, '$.' + name) for name in names]
            query = select(matrix).select_from(model, entries).where(
                model.project_id == project_id, tuple_(matrix, *keys).in_(addresses))
            if model is Review:
                query = query.where(func.json_extract(entries.c.value, '$.status') == 'confirmed')
            if self.session.scalar(query.limit(1)) is not None:
                return True
        return len(addresses) > 1 and any(
            (event['matrix_id'], event['group_id'], row['row_id'], row['step_token']) in addresses
            for event in self.management_events(project_id) if event['action'] == 'complete'
            for row in event['basis']['rows'])

    def merge_facts(self, project_id, matrix_id):
        """Read execution and source boundaries, excluding unrelated text and output revisions."""
        from backend.infrastructure.storage.models_group_completion import (
            GroupCompletionEventModel, ManagementEvent,
        )
        from backend.infrastructure.storage.models_report_authoring import (
            MeasurementReviewRevisionModel as Review, MeasurementSourceRevisionModel as Source,
        )
        from backend.infrastructure.storage.models_result_dataset import ResultDatasetRevisionModel as Dataset

        def counter(model, field, *scope):
            return select(field).where(model.project_id == project_id, *scope).scalar_subquery()

        # One consistent read. An immutable source/review revision or a retest
        # (even a later cancellation) invalidates a pending automatic merge.
        report = self._latest_report(project_id)
        return list(self.session.execute(select(
            counter(Execution, func.max(Execution.revision), Execution.matrix_id == matrix_id),
            counter(ManagementEvent, func.max(ManagementEvent.sequence)),
            counter(GroupCompletionEventModel, func.count()),
            counter(Review, func.max(Review.revision), Review.matrix_id == matrix_id),
            counter(Source, func.max(Source.version)),
            counter(Dataset, func.count(), Dataset.confirmed_matrix_id == matrix_id),
            func.json_extract(report, '$.results', '$.mappings'),
        )).one())

    def latest(self, project_id, matrix_id):
        rows = {} if is_current_plan(self.session, matrix_id) else continued_drafts(self.session, project_id, matrix_id)
        scope = (Revision.project_id == project_id, Revision.matrix_id == matrix_id)
        keys = (Revision.group_id, Revision.row_id, Revision.step_token)
        latest = select(*keys, func.max(Revision.version)).where(*scope).group_by(*keys)
        values = self.session.scalars(select(Revision).where(
            *scope, tuple_(*keys, Revision.version).in_(latest)).order_by(*keys))
        for row in values:
            rows[row.group_id, row.row_id, row.step_token] = (
                row.request_id, row.request_sha256, json.loads(row.payload_json))
        return rows

    def rows(self, project_id, matrix_id):
        return [row for _, _, row in self.latest(project_id, matrix_id).values()]

    def unresolved_signed_failures(self, project_id, matrix_id, drafts):
        from .progress_reads import signed_failures
        return signed_failures(self.session, {(project_id, matrix_id): drafts})[project_id]

    def professional_exclusions(self, project_id, matrix_id):
        from .progress_reads import report_index
        prior = {project_id: self.current_step_references(project_id, matrix_id)}
        _, _, linked, retained = report_index(self.session, {project_id: matrix_id}, prior=prior)
        return linked[project_id], retained[project_id]

    def last_exclusions(self, project_id, matrix_id):
        prior = {project_id: self.current_step_references(project_id, matrix_id)}
        return exclusion_history(self.session, [matrix_id], prior=prior,
                                 active={project_id: matrix_id}).get((project_id, matrix_id), {})

    def batch_records(self, project_id, batch_id):
        # Query the immutable ledger, including rows later superseded by hand edits.
        return dict(self.session.execute(select(Revision.request_id, Revision.request_sha256).where(
            Revision.project_id == project_id,
            func.json_extract(Revision.payload_json, '$.batch_id') == batch_id)).all())

    def last_quick_edit(self, project_id, matrix_id, key, field):
        """Provenance for undo only. Never infer authorship from identical cell text."""
        payload = self.session.scalar(select(Revision.payload_json).where(
            Revision.project_id == project_id, Revision.matrix_id == matrix_id,
            Revision.group_id == key[0], Revision.row_id == key[1], Revision.step_token == key[2],
            func.json_extract(Revision.payload_json, '$.quick_fill.field') == field,
        ).order_by(Revision.version.desc()).limit(1))
        return json.loads(payload) if payload else None

    def current(self, project_id, matrix_id, key):
        record = self.session.scalar(select(Revision).where(
            Revision.project_id == project_id, Revision.matrix_id == matrix_id,
            Revision.group_id == key[0], Revision.row_id == key[1], Revision.step_token == key[2],
        ).order_by(Revision.version.desc()).limit(1))
        if record is None:
            if is_current_plan(self.session, matrix_id):
                return None, None, None
            return continued_drafts(self.session, project_id, matrix_id, key).get(key, (None, None, None))
        return record.request_id, record.request_sha256, json.loads(record.payload_json)

    def append(self, project_id, matrix_id, row, request_id, digest, saved_at):
        self.append_many(project_id, matrix_id, [(row, request_id, digest)], saved_at)

    def append_details(self, project_id, matrix_id, row, request_id, digest, saved_at):
        """Only the details command validates an explicit return to an ordinary step."""
        self.append_many(project_id, matrix_id, [(row, request_id, digest)], saved_at, editing_details=True)

    def group_records(self, project_id):
        from .group_completion import GroupCompletionRepository
        return GroupCompletionRepository(self.session).list_by_project(project_id)

    def management_events(self, project_id):
        from .group_completion import management_history
        return management_history(self.session, [project_id]).get(project_id, [])

    def progress_history(self, project_id, matrix_id):
        records = self.session.execute(select(Execution.revision, Execution.request_id, Execution.payload_json).where(
            Execution.project_id == project_id, Execution.matrix_id == matrix_id).order_by(Execution.revision))
        return decode_progress(matrix_id, records)

    def initial_progress(self, matrix_id):
        current = current_starts(self.session, [matrix_id])
        if matrix_id in current:
            return current[matrix_id]
        return initial_progress(self.session, [matrix_id]).get(matrix_id)

    def progress_states(self, project_id, matrix_id):
        return validate_history(self.progress_history(project_id, matrix_id),
                                initial=self.initial_progress(matrix_id))

    def prior_progress(self, project_id, matrices):
        from collections import defaultdict
        if not matrices:
            return []
        # A current-only plan has no previous execution scope.
        legacy = set(matrices) - current_starts(self.session, matrices).keys()
        if not legacy:
            return []
        grouped = defaultdict(list)
        records = self.session.execute(select(
            Execution.matrix_id, Execution.revision, Execution.request_id, Execution.payload_json
        ).where(Execution.project_id == project_id, Execution.matrix_id.in_(legacy))
            .order_by(Execution.revision))
        for matrix, *entry in records:
            grouped[matrix].append(entry)
        initial = initial_progress(self.session, legacy) if grouped else {}
        return [validate_history(decode_progress(matrix, rows), initial=initial.get(matrix))
                for matrix, rows in grouped.items()]

    def progress_request_exists(self, project_id, request_id):
        return self.session.scalar(select(Execution.revision).where(
            Execution.project_id == project_id, Execution.request_id == request_id)) is not None

    @staticmethod
    def applied_step_action(command, history):
        """A lost receipt may be retried after unrelated rows were saved."""
        key = command['group_id'], command['row_id'], command['step_token']
        for event in reversed(history):
            if not any((c['group_id'], c['row_id'], c['step_token']) == key for c in event['changes']):
                continue
            recorded = event['command']
            if recorded['request_id'] == command['request_id'] and recorded == dict(command, revision=recorded['revision']):
                return event
            break
        return None

    def check_step_write(self, project_id, original, target, history):
        """An old window may save only if this occurrence was untouched since it opened."""
        from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
        target_key = target['group_id'], target['row_id'], target['step_token']
        identities, relevant = {}, []
        if original['matrix_id'] != target['matrix_id']:
            if is_current_plan(self.session, target['matrix_id']):
                raise Conflict('The step changed. Keep your input and reopen this step.')
            past = prior_keys(self.session, project_id, target['matrix_id'], target_key)
            identities = {matrix: tuple(key) for matrix, *key in past}
            if original['matrix_id'] not in identities:
                raise Conflict('The step changed. Keep your input and reopen this step.')
            relevant = list(identities)[list(identities).index(original['matrix_id']):]
        for matrix in relevant + [target['matrix_id']]:
            events = history if matrix == target['matrix_id'] else self.progress_history(project_id, matrix)
            offset = original['revision'] if matrix == original['matrix_id'] else 0
            key = identities.get(matrix, target_key)
            if matrix == original['matrix_id'] == target['matrix_id']:
                start = current_starts(self.session, [matrix]).get(matrix)
                if start:
                    if offset < start.last_changed.get(key, 0):
                        raise Conflict('Tested changed for this step. Refresh before changing it.')
                    offset = max(0, offset - start.revision)
            if offset > len(events) or any(
                (c['group_id'], c['row_id'], c['step_token']) == key
                for event in events[offset:] for c in event['changes']
            ):
                raise Conflict('Tested changed for this step. Refresh before changing it.')

    def append_progress(self, project_id, payload):
        command = payload['command']
        self.reserve(project_id, command['matrix_id'], [Execution(
            project_id=project_id, matrix_id=command['matrix_id'], revision=command['revision'] + 1,
            request_id=command['request_id'], payload_json=json.dumps(payload, ensure_ascii=False))])

    def append_many(self, project_id, matrix_id, changes, saved_at, *, editing_details=False):
        self.reserve(project_id, matrix_id, [Revision(
            project_id=project_id, matrix_id=matrix_id, group_id=row['group_id'], row_id=row['row_id'],
            step_token=row['step_token'], version=row['version'], request_id=request_id,
            request_sha256=digest, saved_at=saved_at, payload_json=json.dumps(row, ensure_ascii=False))
            for row, request_id, digest in changes], editing_details=editing_details)

    def reserve(self, project_id, matrix_id, records, *, editing_details=False):
        """Reserve all accepted row versions. The registry guard owns the single commit."""
        version = ConfirmedMatrixVersionModel
        try:
            self.session.add_all(records)
            self.session.flush()
            # The INSERT acquired SQLite's write reservation. Recheck the active
            # authority under it before acknowledging a durable version.
            active = self.session.execute(select(
                version.confirmed_matrix_id, version.confirmed_revision, version.current_execution_json.is_not(None)
            ).where(version.project_id == project_id, version.is_active_authority.is_(True))).one_or_none()
            if not active or active[0] != matrix_id:
                raise ReportAuthoringConflict('The Matrix changed. Reopen this step from Workbench.')
            if active[2]:
                self._check_current_targets(matrix_id, active[1], records)
            if not editing_details:
                self._protect_details(project_id, matrix_id, records, legacy=not active[2])
        except IntegrityError as exc:
            self.session.rollback()
            raise ReportAuthoringConflict('This request or version was already saved. Reload this step.') from exc
        except SQLAlchemyError as exc:
            self.session.rollback()
            logging.getLogger(__name__).error('Saving worksheet failed for project %s (%s)',
                                              project_id, type(exc).__name__)
            raise OSError('Worksheet storage failed.') from exc
        except Exception:
            self.session.rollback()
            raise

    def _protect_details(self, project_id, matrix_id, records, *, legacy):
        """Recheck concurrent splits under the same write lock as batch, review and Done edits."""
        previous, progress = [], []
        for record in records:
            if isinstance(record, Revision) and (legacy or record.version > 1):
                previous.append((record.group_id, record.row_id, record.step_token, record.version - 1))
            if isinstance(record, Execution):
                for item in json.loads(record.payload_json)['changes']:
                    progress.append((item['group_id'], item['row_id'], item['step_token']))
        # An edit just inserted its new row, whereas Done only appended to the
        # progress log. Check the exact previous or latest version respectively.
        scope = (Revision.project_id == project_id, Revision.matrix_id == matrix_id)
        keys = (Revision.group_id, Revision.row_id, Revision.step_token)
        versioned = tuple_(*keys, Revision.version)
        missing = set()
        message = 'Step {} has execution details. Edit its individual rows.'
        for candidates, use_latest in ((previous, False), (progress, True)):
            for start in range(0, len(candidates), 200):
                batch = candidates[start:start + 200]
                versions = batch
                if use_latest:
                    versions = select(*keys, func.max(Revision.version)).where(
                        *scope, tuple_(*keys).in_(batch)).group_by(*keys)
                if legacy:
                    missing.update(item[:3] for item in batch)
                count = func.json_array_length(Revision.payload_json, '$.execution_details')
                query = select(*keys, count).where(*scope, versioned.in_(versions))
                if not legacy:
                    query = query.where(count > 0).limit(1)
                for group, row, token, size in self.session.execute(query):
                    if size:
                        raise ReportAuthoringConflict(message.format(token))
                    missing.discard((group, row, token))
        # A first local write may still be replacing a prior version's result.
        if missing:
            key = next(iter(missing)) if len(missing) == 1 else None
            inherited = continued_drafts(self.session, project_id, matrix_id, key)
            for key in missing & inherited.keys():
                if inherited[key][2].get('execution_details'):
                    raise ReportAuthoringConflict(message.format(key[2]))

    def _check_current_targets(self, matrix_id, revision, records):
        """A publication can change the steps under a stable Matrix ID while we acquire the lock."""
        expected = observed_revision(self.session, matrix_id)
        if expected is not None and expected != revision:
            raise ReportAuthoringConflict('The Matrix changed during saving. Keep your input and reopen this step.')
        keys = set()
        for record in records:
            if isinstance(record, Revision):
                keys.add((record.group_id, record.row_id, record.step_token))
            elif isinstance(record, Execution):
                for change in json.loads(record.payload_json)['changes']:
                    keys.add((change['group_id'], change['row_id'], change['step_token']))
        if not keys:
            return
        rows = select(Quantity.confirmed_group_id, Quantity.confirmed_row_id,
                      Quantity.step_sequence, Quantity.step_suffix_note).where(
            Quantity.confirmed_matrix_id == matrix_id, Quantity.confirmed_group_id.in_({key[0] for key in keys}))
        current = {(group, row, str(sequence) + suffix) for group, row, sequence, suffix in self.session.execute(rows)}
        if not keys <= current:
            raise ReportAuthoringConflict('The step changed. Keep your input and reopen this step.')


def decode_progress(matrix_id, records):
    history = []
    for revision, request_id, payload in records:
        event = json.loads(payload)
        command = event.get('command') if isinstance(event, dict) else None
        if (revision != len(history) + 1 or not isinstance(command, dict)
                or command.get('request_id') != request_id or command.get('matrix_id') != matrix_id):
            raise ReportAuthoringConflict('Tested history is inconsistent. Review the saved project.')
        history.append(event)
    return history


def exclusion_history(session, matrices, *, prior=None, active=None):
    """Keep the last exclusion boundary even after a later edit withdrew it."""
    result = {}
    existing = set(matrices)
    sources = {k[0] for mapping in (prior or {}).values() for k in mapping}
    rows = select(Revision.project_id, Revision.matrix_id, Revision.group_id, Revision.row_id,
                  Revision.step_token, Revision.saved_at).where(
        Revision.matrix_id.in_(existing | sources),
        func.json_extract(Revision.payload_json, '$.decision.outcome') == 'not_applicable',
    ).order_by(Revision.version)
    for project, matrix, group, row, token, at in session.execute(rows):
        key = group, row, token
        if matrix not in existing:
            key = prior[project].get((matrix, group, row, token))
            if not key:
                continue
            matrix = active[project]
        latest = result.setdefault((project, matrix), {})
        latest[key] = max(latest.get(key, ''), at)
    return result
