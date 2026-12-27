"""Append-only project evidence and Matrix-scoped commands. Caller owns commit and snapshot."""
import json
import logging
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel as Cell, ConfirmedMatrixVersionModel as Matrix,
)
from backend.infrastructure.storage.models_report_authoring import (
    MeasurementSourceRevisionModel as Source, MeasurementReviewRevisionModel as Review,
)


def _dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _source(row, details=True):
    data = dict(json.loads(row.metadata_json), id=row.source_id, version=row.version)
    if details:
        data["blocks"] = json.loads(row.blocks_json)
    return data


def _command(row):
    return dict(json.loads(row.payload_json), matrix_id=row.matrix_id, request_id=row.request_id)


def validate_sources(previous, additions):
    known = {s["id"]: s for s in previous}
    for source in additions:
        if not source["id"] or source["id"] in known or source["version"] != len(known) + 1:
            raise Conflict("Measurement sources changed. Reload the project before importing again.")
        if (not re.fullmatch("[0-9a-f]{64}", source.get("sha256") or "")
                or type(source.get("size_bytes")) is not int or source["size_bytes"] < 0
                or any(not isinstance(source.get(k), str) or not source[k]
                       for k in ("name", "origin", "created_at", "profile"))
                or any(not isinstance(source.get(k), list) for k in ("warnings", "aliases"))):
            raise Conflict("The measurement source metadata is incomplete.")
        blocks = source["blocks"]
        if not isinstance(blocks, list) or len({b["block_id"] for b in blocks}) != len(blocks):
            raise Conflict("Measurement block identifiers must be unique within a source.")
        if ref := source.get("ref_id"):
            original = known.get(ref)
            if (not original or original.get("ref_id") or blocks or
                    any(original[k] != source[k] for k in ("sha256", "size_bytes", "profile"))):
                raise Conflict("The original measurement source is missing or has changed.")
        known[source["id"]] = source


def validate_command(command, versions, blocks, cells):
    seen = set()
    for row in command["rows"]:
        key = row["id"]
        if key in seen or type(row["version"]) is not int or row["version"] != versions.get(key, 0) + 1:
            raise Conflict("This measurement was already reviewed. Reload its latest version.")
        if (row["source_id"], key) not in blocks:
            raise Conflict("The original measurement block is unavailable for this project.")
        if row.get("target_id") and (row.get("group_id"), row.get("row_id"), row.get("step_token")) not in cells:
            raise Conflict("The target step is unavailable in this Matrix.")
        seen.add(key)
        versions[key] = row["version"]


def step_keys(group_id, row_id, value):
    # Storage accepts both editor and historical spellings. The plan selects which
    # spelling applies using its quantity, text, duration and point authorities.
    return {(group_id, row_id, str(token.sequence) + (token.suffix_note or ""))
            for editor in (False, True)
            for token in parse_step_tokens(value, normalize_editor_suffix=editor)[0]}


def block_keys(source_id, blocks):
    return {(source_id, source_id + ":" + b["block_id"]) for b in blocks}


class MeasurementStore:
    def __init__(self, session):
        self.session = session

    def sources(self, project_id, *, details=True, source_ids=None):
        columns = [Source.source_id, Source.version, Source.metadata_json]
        if details:
            columns.append(Source.blocks_json)
        query = select(*columns).where(Source.project_id == project_id).order_by(Source.version)
        if source_ids is not None:
            query = query.where(Source.source_id.in_(source_ids))
        return [_source(row, details) for row in self.session.execute(query)]

    def reviews(self, project_id, matrix_id):
        return self.reviews_for_matrices(project_id, [matrix_id])

    def reviews_for_matrices(self, project_id, matrix_ids):
        query = select(Review).where(
            Review.project_id == project_id, Review.matrix_id.in_(matrix_ids)).order_by(Review.revision)
        return [_command(row) for row in self.session.scalars(query)]

    def receipt(self, project_id, request_id):
        row = self.session.scalar(select(Review).where(
            Review.project_id == project_id, Review.request_id == request_id))
        return _command(row) if row else None

    def append_sources(self, project_id, sources):
        validate_sources(self.sources(project_id, details=False), sources)
        self.session.add_all(Source(
            project_id=project_id, source_id=s["id"], version=s["version"],
            metadata_json=_dump({k: v for k, v in s.items() if k not in ("id", "version", "blocks")}),
            blocks_json=_dump(s["blocks"])) for s in sources)
        self._reserve(project_id)

    def append_review(self, project_id, matrix_id, review, *, expected_revision=None):
        prior = self.reviews(project_id, matrix_id)
        if expected_revision is not None and expected_revision != len(prior):
            raise Conflict("The measurement review changed. Reload it before saving.")
        versions = {r["id"]: r["version"] for command in prior for r in command["rows"]}
        ids = {row["source_id"] for row in review["rows"]}
        blocks = set()
        cells = set()
        if ids:
            for source_id, encoded in self.session.execute(select(Source.source_id, Source.blocks_json).where(
                    Source.project_id == project_id, Source.source_id.in_(ids))):
                blocks.update(block_keys(source_id, json.loads(encoded)))
            query = select(Cell.confirmed_group_id, Cell.confirmed_row_id, Cell.cell_value).where(
                Cell.confirmed_matrix_id == matrix_id, Cell.cell_value != "")
            for cell in self.session.execute(query):
                cells.update(step_keys(*cell))
        validate_command(review, versions, blocks, cells)
        self.session.add(Review(
            project_id=project_id, matrix_id=matrix_id, revision=len(prior) + 1,
            request_id=review["request_id"],
            payload_json=_dump({k: v for k, v in review.items() if k not in ("request_id", "matrix_id")})))
        self._reserve(project_id, matrix_id)

    def _reserve(self, project_id, matrix_id=None):
        # The unique revision reserves this command before checking the active authority.
        try:
            self.session.flush()
            if matrix_id is not None:
                active = self.session.scalar(select(Matrix.confirmed_matrix_id).where(
                    Matrix.project_id == project_id, Matrix.is_active_authority.is_(True)))
                if not active or active != matrix_id:
                    raise Conflict("The Matrix changed. Reload the measurement review.")
        except IntegrityError as exc:
            self.session.rollback()
            raise Conflict("The measurement version or request changed. Reload the project.") from exc
        except SQLAlchemyError as exc:
            self.session.rollback()
            logging.getLogger(__name__).exception("Saving measurement records failed for project %s", project_id)
            raise OSError("Measurement storage failed.") from exc
        except Exception:
            self.session.rollback()
            raise
