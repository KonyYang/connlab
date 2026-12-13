"""Statistics for corrected absolute or delta readings, never the raw instrument values."""
from decimal import Decimal
import re
from statistics import mean, stdev

from backend.domain.result_dataset_models import LlcrResultEntry, LlcrSummaryRow, ResultDatasetRevision


_DELTA = re.compile(r'[Δ∆]\s*R|\bdelta\s*r\b', re.I)
_NOISE = Decimal("1e-12")


def llcr_sample_stdev(entry: LlcrResultEntry) -> Decimal:
    if len(entry.measurements) == 1:
        return Decimal("0")
    return stdev(m.value for m in entry.measurements)


def statistic_matches(cached: Decimal | None, expected: Decimal) -> bool:
    """Allow spreadsheet floating-point noise, not display rounding."""
    return (isinstance(cached, Decimal) and cached.is_finite()
            and abs(cached - expected) <= max(_NOISE, abs(expected) * _NOISE))


def _same_report_value(cached: Decimal, expected: Decimal) -> bool:
    # A retained cache is printed as-is. Even tiny noise at a rounding
    # boundary must not change a Word cell relative to the calculated value.
    return statistic_matches(cached, expected) and f'{cached:.3f}' == f'{expected:.3f}'


def _identity(item: LlcrResultEntry | LlcrSummaryRow) -> tuple[str, str]:
    group = re.sub(r'^group\s+', '', item.group_label.strip().casefold())
    stage = re.sub(r'\bLLCR\b', '', _DELTA.sub('', item.stage_label), flags=re.I)
    return group, ' '.join(stage.casefold().split())


def _conflict(entry: LlcrResultEntry, summary: LlcrSummaryRow | None) -> str | None:
    values = [m.value for m in entry.measurements]
    if not values or any(not isinstance(v, Decimal) or not v.is_finite() for v in values):
        return 'readings'
    # A stale entry aggregate and a stale Summary can agree with each other.
    for name, expected in (('min', min(values)), ('max', max(values)), ('average', mean(values))):
        field = f'summary_{name}'
        retained = getattr(entry, field)
        if not _same_report_value(retained, expected):
            return name
        if summary and not _same_report_value(getattr(summary, field), retained):
            return name
    if summary:
        cached = summary.summary_stdev
        if not _same_report_value(cached, llcr_sample_stdev(entry)) or cached < 0:
            return 'Stdev'
    return None


def legacy_summary_issue(dataset: ResultDatasetRevision, *, preserve_v2_label: bool = False) -> str | None:
    """Verify old cached rows before using them for either report text or Appendix A."""
    if dataset.parser_profile_version not in {'connlab-llcr-macro-v1', 'connlab-llcr-macro-v2'}:
        return None
    remaining = list(dataset.payload.summary_rows)
    for entry in dataset.payload.entries:
        label = f'Group {entry.group_label} Step {entry.matrix_step_token}: legacy LLCR Summary'
        summary = None
        if dataset.payload.summary_rows:
            key = _identity(entry)
            matches = [row for row in remaining if _identity(row) == key]
            if len(matches) != 1:
                return f'{label} has no unique match. Review and reimport the workbook before updating Word.'
            summary = matches[0]
            remaining.remove(summary)
            # v2's standalone Word adapter preserves original labels. Selection
            # against the active Matrix still requires explicit quantity evidence.
            unlabelled_v2_delta = (preserve_v2_label and dataset.parser_profile_version == 'connlab-llcr-macro-v2'
                                   and entry.stage == 'delta' and not _DELTA.search(entry.stage_label))
            if bool(_DELTA.search(summary.stage_label)) != (entry.stage == 'delta') and not unlabelled_v2_delta:
                return f'{label} quantity is ambiguous. Reimport and confirm the LLCR workbook before updating Word.'
        if field := _conflict(entry, summary):
            return (f'{label} {field} does not match the readings. '
                    'Review and reimport the workbook before updating Word.')
    if remaining:
        return 'The legacy LLCR Summary has unmatched rows. Reimport the workbook before updating Word.'
    return None
