"""Large report revisions must not lock out the independent project read before publishing."""
from contextlib import closing
import sqlite3

import pytest

from backend.domain.report_authoring import ReportAuthoringConflict, ReportAuthoringState
from backend.infrastructure.storage.database import create_database_engine, create_session_factory, init_db
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.shared.config import Settings
from tests.unit.test_confirmed_matrix_authority_repository import _seed_project


@pytest.mark.parametrize('spill,cache_size,readonly', [
    (None, None, False), (0, None, False), (800, None, True), (None, 1024, False),
    (None, 512, True), (800, 1024, True),
])
def test_independent_read_during_large_publish_and_connection_reuse(tmp_path, spill, cache_size, readonly):
    db = tmp_path / 'review.sqlite3'
    settings = Settings(database_path=db, data_dir=tmp_path/'data', projects_dir=tmp_path/'projects',
                        templates_dir=tmp_path/'templates')
    engine = create_database_engine(settings, pool_size=1, max_overflow=0)
    factory = create_session_factory(engine)
    try:
        init_db(engine)
        with factory() as setup:
            _seed_project(setup)
            setup.commit()
        with engine.connect() as conn:
            if cache_size is not None:
                conn.exec_driver_sql(f'PRAGMA cache_size={cache_size}')
            if spill is not None:
                conn.exec_driver_sql(f'PRAGMA cache_spill={spill}')
            original = conn.exec_driver_sql('PRAGMA cache_spill').scalar_one()
            mode = conn.exec_driver_sql('PRAGMA journal_mode').scalar_one()
        observed = []

        def publish():
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True, timeout=.1)) as check:
                assert check.execute('SELECT count(*) FROM projects').fetchone()[0] > 0
                observed.append(check.execute('SELECT count(*) FROM report_authoring_revisions').fetchone()[0])
            if readonly:
                raise ReportAuthoringConflict('Project became read-only')

        state = ReportAuthoringState('P1', outputs=({'evidence': 'v' * (4 * 1024**2)},))
        with factory() as session:
            repo = ReportAuthoringRepository(session)
            if readonly:
                with pytest.raises(ReportAuthoringConflict, match='read-only'):
                    repo.save_with_file(state, 0, publish)
            else:
                assert repo.save_with_file(state, 0, publish).revision == 1
            assert observed == [0]
        with factory() as session:
            conn = session.connection()
            assert conn.exec_driver_sql('PRAGMA cache_spill').scalar_one() == original
            assert conn.exec_driver_sql('PRAGMA journal_mode').scalar_one() == mode
            assert ReportAuthoringRepository(session).get('P1').revision == (0 if readonly else 1)
        # The DB reservation itself can fail before the Word callback is entered.
        with engine.connect() as conn:
            conn.exec_driver_sql('PRAGMA foreign_keys=ON')
        with factory() as session:
            with pytest.raises(ReportAuthoringConflict, match='Another report edit'):
                ReportAuthoringRepository(session).save_with_file(ReportAuthoringState('missing'), 0, publish)
            assert observed == [0]
        with engine.connect() as conn:
            assert conn.exec_driver_sql('PRAGMA cache_spill').scalar_one() == original
            if spill and cache_size:
                conn.exec_driver_sql('PRAGMA cache_size=32')
                assert conn.exec_driver_sql('PRAGMA cache_spill').scalar_one() == spill
    finally:
        engine.dispose()
