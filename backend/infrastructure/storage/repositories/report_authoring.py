"""Save current information atomically and retain immutable legacy and issued records."""
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
import json
import sqlite3
from sqlalchemy import select, func, or_, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
import logging
from backend.domain.report_authoring import ReportAuthoringState, ReportSource, ReportMapping, ReportAuthoringConflict
from backend.infrastructure.storage.models_report_authoring import ReportAuthoringRevisionModel, ResultsWorksheetRevisionModel


@contextmanager
def _allow_independent_guard_read(session):
    """Keep SQLite from taking an exclusive lock before the final project protection check."""
    connection = session.connection()
    if connection.dialect.name != 'sqlite':
        yield
        return
    # Use the same checked-out handle even when a failed flush has put the ORM
    # session into pending rollback. Restore it before commit/rollback returns it to the pool.
    with closing(connection.connection.driver_connection.cursor()) as cursor:
        enabled = cursor.execute('PRAGMA cache_spill').fetchone()[0]
        if not enabled:
            yield
            return
        cursor.execute('PRAGMA cache_spill=OFF')
        try:
            yield
        finally:
            # The reported number may be the cache size rather than the spill
            # threshold. Toggle the flag back without replacing the threshold.
            cursor.execute('PRAGMA cache_spill=ON')


class ReportAuthoringRepository:
    @staticmethod
    def read_delivery_projection(settings, project_id):
        """Independent short read; never changes the request session lifetime."""
        from pathlib import Path
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        database = Path(settings.database_path)
        if not database.is_file():
            raise OSError('Report save state is unavailable; restore the configured database before writing.')
        # Do not call the runtime database initializer: this read must not create
        # directories, empty databases, library lease markers or migrations.
        engine = create_engine('sqlite://', creator=lambda: sqlite3.connect(database.as_uri() + '?mode=ro',
            uri=True, check_same_thread=False))
        try:
            with Session(engine) as reader:
                return ReportAuthoringRepository(reader).get(project_id).delivery
        finally:
            engine.dispose()

    def __init__(self, session):
        self._session = session

    def worksheet_edits(self, project_id, matrix_id, request_ids):
        """Resolve every acknowledged write, including revisions superseded since preview."""
        model = ResultsWorksheetRevisionModel
        records = {}
        for offset in range(0, len(request_ids), 500):
            rows = self._session.execute(select(model.request_id, model.payload_json).where(
                model.project_id == project_id, model.matrix_id == matrix_id,
                model.request_id.in_(request_ids[offset:offset + 500])))
            records.update((request, json.loads(payload)) for request, payload in rows)
        return records

    def get(self, project_id: str) -> ReportAuthoringState:
        row = self._session.scalar(select(ReportAuthoringRevisionModel).where(
            ReportAuthoringRevisionModel.project_id == project_id
        ).order_by(ReportAuthoringRevisionModel.revision.desc()).limit(1))
        if row is None:
            return ReportAuthoringState(project_id)
        data = json.loads(row.payload_json)
        return ReportAuthoringState(project_id, row.revision,
            tuple(ReportSource(**item) for item in data["sources"]),
            tuple(ReportMapping(**{**item, "sample_ids": tuple(item["sample_ids"])}) for item in data["mappings"]),
            data.get("base_source_id"), tuple(data.get("outputs", [])), tuple(data.get("results", [])),
            tuple(data.get('customer_outputs', [])), data.get('assembly_plan'), data.get('delivery'), data.get('live'))

    def report_content(self, project_id, checksum, *, origin=None):
        """Only legacy documents may resolve a working copy by a previous checksum."""
        model = ReportAuthoringRevisionModel
        payload = func.json_extract(model.payload_json, '$.live.document_content')
        marker = func.json_extract(model.payload_json, '$.live.current_workspace')
        latest = self._session.execute(select(marker, payload).where(model.project_id == project_id)
                                       .order_by(model.revision.desc()).limit(1)).first()
        if latest and latest[0]:
            saved = json.loads(latest[1])
            if saved['source_sha256'] != checksum or origin and saved.get('template_origin_source_id') != origin:
                return None
            return saved
        query = select(payload).where(
            model.project_id == project_id,
            func.json_extract(model.payload_json, '$.live.document_content.source_sha256') == checksum,
        )
        if origin is not None:
            query = query.where(or_(
                func.json_extract(model.payload_json, '$.live.document_content.template_origin_source_id') == origin,
                func.json_extract(model.payload_json, '$.live.document_content.accepted_content_source_id') == origin,
            ))
        value = self._session.scalar(query.order_by(model.revision.desc()).limit(1))
        return json.loads(value) if value else None

    def worksheet_content_at(self, project_id, checksum, revision):
        """Read an internal worksheet snapshot without loading the retained Word."""
        model = ReportAuthoringRevisionModel
        content = func.json_extract(model.payload_json, '$.live.content')
        source = func.json_extract(model.payload_json, '$.live.document_content.source_id')
        saved_source = func.json_extract(model.payload_json, '$.live.content.source_id')
        value = self._session.scalar(select(content).where(
            model.project_id == project_id,
            model.revision <= revision,
            func.json_extract(model.payload_json, '$.live.document_content.source_sha256') == checksum,
            source == saved_source,
        ).order_by(model.revision.desc()).limit(1))
        return json.loads(value) if value else {}

    def save_with_file(self, state, expected_revision, write):
        """Reserve the next revision before touching Word. Disk wins after a commit interruption."""
        try:
            # SQLite can commit an outermost SAVEPOINT on release before the file write.
            # Reserve the row and hold its transaction until publication succeeds.
            updated = self._next_revision(state, expected_revision)
            with _allow_independent_guard_read(self._session):
                self._insert(updated)
                write()
            self._session.commit()
            return updated
        except IntegrityError as exc:
            self._session.rollback()
            raise ReportAuthoringConflict('Another report edit completed first. Refresh before saving.') from exc
        except (SQLAlchemyError, sqlite3.Error) as exc:
            self._session.rollback()
            logging.getLogger(__name__).exception('Project report transaction interrupted for %s', state.project_id)
            raise ReportAuthoringConflict(
                'The report transaction was interrupted. Keep your edits and check the current Word file '
                'before retrying.') from exc
        except Exception:
            self._session.rollback()
            raise

    def completed_deliveries(self, project_id):
        """Read saved pair metadata retained by portable authoring revisions, even without local recovery journals."""
        model = ReportAuthoringRevisionModel
        projection = func.json_extract(model.payload_json, '$.delivery')
        values = self._session.scalars(select(projection).where(model.project_id == project_id,
            func.json_extract(model.payload_json, '$.delivery.status') == 'completed').distinct())
        return [json.loads(value) for value in values]

    def save_durable(self, state, expected_revision):
        """Commit the receipt projection before returning a successful file save."""
        try:
            updated = self.save(state, expected_revision)
            self._session.commit()
            return updated
        except SQLAlchemyError as exc:
            self._session.rollback()
            logging.getLogger(__name__).exception('Report delivery projection commit failed for %s', state.project_id)
            raise ReportAuthoringConflict('Report save state could not be recorded. Restore database access, inspect the current save status and retry the same operation; do not regenerate reports.') from exc
        except Exception:
            self._session.rollback()
            raise

    def before_output(self, project_id, output_id):
        """Read the immutable authoring snapshot before this output first appeared."""
        model = ReportAuthoringRevisionModel
        entries = func.json_each(model.payload_json, '$.outputs').table_valued('value')
        contains = select(1).select_from(entries).where(
            func.json_extract(entries.c.value, '$.output_id') == output_id).correlate(model).exists()
        introduced = self._session.scalar(select(func.min(model.revision)).where(
            model.project_id == project_id, contains))
        if introduced is None:
            return None
        payload = self._session.scalar(select(model.payload_json).where(
            model.project_id == project_id, model.revision == introduced - 1))
        return json.loads(payload) if payload else None

    def _next_revision(self, state, expected_revision):
        previous = self.get(state.project_id)
        if previous.revision != expected_revision:
            raise ReportAuthoringConflict("Report sources changed. Reload and review your changes again.")
        archives = (previous.live or {}).get('archived_revisions')
        if archives and state.live is not None and 'archived_revisions' not in state.live:
            state = replace(state, live={**state.live, 'archived_revisions': archives})
        return replace(state, revision=expected_revision + 1)

    def _insert(self, updated):
        payload = json.dumps(asdict(updated), ensure_ascii=False)
        # Never update legacy snapshots or formal delivery evidence in place.
        if (updated.revision > 1 and (updated.live or {}).get('current_workspace')
                and not updated.delivery and not updated.customer_outputs):
            model = ReportAuthoringRevisionModel
            result = self._session.execute(update(model).where(
                model.project_id == updated.project_id, model.revision == updated.revision - 1,
                func.json_extract(model.payload_json, '$.live.current_workspace') == 1,
                func.json_extract(model.payload_json, '$.delivery').is_(None),
                func.json_array_length(model.payload_json, '$.customer_outputs') == 0,
            ).values(revision=updated.revision, payload_json=payload).execution_options(synchronize_session=False))
            if result.rowcount == 1:
                return
            # An initial template may follow a pre-existing source or formal record.
            if self.get(updated.project_id).revision != updated.revision - 1:
                raise ReportAuthoringConflict("Another edit completed first. Reload before saving.")
        self._session.add(ReportAuthoringRevisionModel(project_id=updated.project_id,
            revision=updated.revision, payload_json=payload))
        self._session.flush()

    def save(self, state: ReportAuthoringState, expected_revision: int) -> ReportAuthoringState:
        # Two SQLite readers inside SAVEPOINT cannot both upgrade to writers.
        # Read first and let the unique revision key arbitrate simultaneous inserts.
        updated = self._next_revision(state, expected_revision)
        try:
            with self._session.begin_nested():
                self._insert(updated)
        except IntegrityError as exc:
            raise ReportAuthoringConflict("Another report edit completed first. Reload before saving.") from exc
        return updated
