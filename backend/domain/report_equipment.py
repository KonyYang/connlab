"""Check Chapter 7 against the report's stated test dates, independently of today's status."""
from dataclasses import dataclass
from datetime import date, datetime
import re


_DATE = r"(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[- /]\w{1,3}[- /]\d{4})"
_PERIOD = re.compile(rf"({_DATE})(?:(?:\s*(?:to|[-~–—～])\s*|\n)({_DATE}))?", re.I)
_NOT_APPLICABLE = {"na", "n/a", "not applicable"}


def _day(value: str) -> date | None:
    for fmt in ("%d/%b/%Y", "%d-%b-%Y", "%d %b %Y", "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def test_period(text: str) -> tuple[date, date] | None:
    found = _PERIOD.fullmatch(text.strip())
    if not found:
        return None
    start = _day(found[1])
    end = _day(found[2]) if found[2] else start
    return (start, end) if start and end and start <= end else None


@dataclass(frozen=True)
class CalibrationCheck:
    problem: str = ""
    usage_window: tuple[date, date] | None = None
    expired_today: bool = False
    later_cycle: bool = False


def calibration_check(identifier: str, last: str, due: str, period: tuple[date, date] | None,
                      *, today: date | None = None) -> CalibrationCheck:
    start, end = _day(last), _day(due)
    last_text, due_text = " ".join(last.split()).casefold(), " ".join(due.split()).casefold()
    exempt = last_text in _NOT_APPLICABLE or (
        identifier.startswith("DG-L-") and last_text == "not calibrated"
    )
    if exempt and due_text in _NOT_APPLICABLE:
        return CalibrationCheck()
    expired = bool(today and end and end < today)
    if not start or not end or start > end:
        return CalibrationCheck("Check both calibration dates or the applicable exemption.", expired_today=expired)
    if not period:
        return CalibrationCheck("Verify Dates Tested in the header to check calibration.", expired_today=expired)
    if start > period[1]:
        return CalibrationCheck("Calibration followed testing. Check the earlier certificate.",
                                expired_today=expired, later_cycle=True)
    if end < period[0]:
        return CalibrationCheck("Calibration expired before testing. Check the certificate.", expired_today=True)
    if start > period[0] or end < period[1]:
        # Equipment may only have been used for a subset of this multi-step project.
        return CalibrationCheck("Calibration covers only part of testing. Cite usage dates and certificate.",
                                usage_window=(max(start, period[0]), min(end, period[1])), expired_today=expired)
    return CalibrationCheck(expired_today=expired)


# Candidate classes only. Never derive an actual ID from a previous report.
_EQUIPMENT_TYPES = (
    (r"\bvisual (?:inspection|examination)\b|外观检查", "Microscope", r"\bmicroscope\b|显微镜"),
    (r"\bthermal[ -]shock\b|冷热冲击|温度冲击", "Thermal shock chamber", r"thermal[ -]shock.*chamber|冷热冲击箱"),
    (r"\b(?:temperature cycling|thermal cycling)\b|温度循环", "Temperature cycling chamber",
     r"\b(?:temperature|thermal) cycl\w*.*chamber|温度循环箱"),
    (r"\b(?:damp heat|humidity)\b|湿热", "Humidity chamber", r"humidity.*chamber|湿热箱"),
    (r"\b(?:retention|withdraw(?:al)?|mating|unmating) force\b|插拔力|保持力", "Force gauge",
     r"\bforce gauge\b|测力计"),
)


def candidate_types(tests: tuple[str, ...]) -> dict[str, str]:
    return {label: equipment for test, label, equipment in _EQUIPMENT_TYPES
            if any(re.search(test, item, re.I) for item in tests)}
