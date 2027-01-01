"""Office-free field rules shared between the draft preview and the two Word writers."""

from collections import defaultdict
import re

from backend.application.confirmed_matrix_test_record_preview_service import (
    is_llcr_test_item,
    llcr_description,
)


def record_step_values(step) -> tuple[str, ...]:
    description = getattr(step, "description", None)
    requirement = _as_text(getattr(step, "requirement", ""))
    return (
        _step_display_text(step),
        description if description is not None else _as_text(getattr(step, "test_item", "")),
        _as_text(getattr(step, "method", "")),
        _as_text(getattr(step, "condition", "")),
        "", "", "", "",
        requirement if getattr(step, "requirement_is_override", False)
        else _remark_requirement_only_if_numeric(requirement),
    )


def report_step_numbers(rows):
    """Display-only aliases. Never collapse duplicate, gapped or lettered legacy steps."""
    numbers = {}
    for number, row in enumerate(rows, 1):
        token = row['token']
        if token == str(number):
            continue
        if not re.fullmatch(rf'{number}\s*(?:\(\d+\)|（\d+）)', token):
            return {}
        numbers[token] = str(number)
    return numbers


def report_sequences(group) -> dict[str, str]:
    tokens: dict[str, list[str]] = {}
    for step in group.steps:
        tokens.setdefault(step.test_item, []).append(step.display_token)
    return {name: ",".join(values) for name, values in tokens.items()}


def report_methods(groups) -> dict[tuple[str, str, str], str]:
    methods: dict[tuple[str, str, str], list[str]] = {}
    scopes = defaultdict(list)
    variants = defaultdict(set)
    scoped = False
    for group in groups:
        scoped |= getattr(group, 'scoped_methods', False)
        for step in group.steps:
            key = (step.test_item, step.method, step.condition)
            label = _test_sequence_group_label(group.group_label)
            scopes[key].append((label, step.display_token, step.requirement))
            variants[step.test_item].add(key)
            requirements = methods.setdefault(key, [])
            if step.requirement and step.requirement not in requirements:
                requirements.append(step.requirement)
    result = {}
    for key, values in methods.items():
        rows = scopes[key]
        # Keep traditional Initial/Final wording for a single method in one group.
        # A scoped change must identify exactly which occurrences use each alternative.
        if scoped and (len(variants[key[0]]) > 1 or len({r for _, _, r in rows}) > 1):
            result[key] = "\n".join(f"Group {g} · Step {t} — {r or ''}".rstrip() for g, t, r in rows)
        else:
            result[key] = "; ".join(values)
    return result


def scoped_requirements(value):
    """Read a complete set of unambiguous generated scope labels or leave manual text alone."""
    lines = (value or '').splitlines()
    if not lines or not lines[0].startswith('Group ') or ' · Step ' not in lines[0]:
        return None
    result = {}
    key = None
    for line in lines:
        match = re.fullmatch(r'Group (.+?) · Step (.+?) —(?: (.*))?', line)
        if not match:
            if key is None or line.startswith('Group ') and ' · Step' in line:
                return {}
            result[key] += '\n' + line
            continue
        key = ' '.join(match[1].casefold().split()), match[2].strip()
        if key in result:
            return {}
        result[key] = match[3] or ''
    return result


def report_results(group):
    llcr_indexes = tuple(
        index
        for index, candidate in enumerate(group.steps)
        if is_llcr_test_item(candidate.test_item)
    )
    for step_index, step in enumerate(group.steps):
        description = _step_description(
            group.steps,
            step_index,
            llcr_indexes,
        )
        # The plan supplies no observation or engineering decision.
        yield (
            step.display_token,
            step.test_item,
            step.requirement,
            description,
            "",
            "",
        )


def _remark_requirement_only_if_numeric(requirement_text: str) -> str:
    text = requirement_text.strip()
    if not text:
        return ""
    return text if _is_requirement_threshold_expression(text) else ""


def _is_requirement_threshold_expression(text: str) -> bool:
    normalized = text.strip()
    if not normalized:
        return False
    if not re.search(r"\d", normalized):
        return False
    threshold_patterns = (
        # Symbolic comparator with numeric value, optional unit.
        r"(?:<=|>=|<|>|≤|≥)\s*\d+(?:\.\d+)?\s*(?:mΩ|mohm|ohm|v|mv|a|ma|n|kgf|℃|c|%)?",
        # Verbal comparator with numeric value.
        r"(?:shall\s+not\s+exceed|must\s+not\s+exceed|not\s+to\s+exceed|max(?:imum)?|"
        r"not\s+less\s+than|min(?:imum)?)\s*[:=]?\s*\d+(?:\.\d+)?",
        # Resistance-style change phrasing.
        r"(?:delta\s*r|ΔR|change(?:\s+in\s+resistance)?)\s*(?:<=|>=|<|>|≤|≥|[:=])?\s*\d+(?:\.\d+)?",
        # Initial/final style with threshold nearby.
        r"(?:initial|final)\b[^.;,\n]{0,40}(?:<=|>=|<|>|≤|≥)\s*\d+(?:\.\d+)?",
    )
    combined = re.compile("|".join(threshold_patterns), re.IGNORECASE)
    return combined.search(normalized) is not None


def _as_text(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _format_sample_quantity(group_label: str, expression: str) -> str:
    raw = expression.strip()
    match = re.search(r"\d+", raw)
    if match is None:
        return raw
    number = match.group(0)
    normalized = _normalize_group_number_label(group_label)
    quantity = f"{raw} sets" if re.fullmatch(r"\d+", raw) else raw
    return f"{quantity} (Group{normalized}-1#~{number}#)"


def _normalize_group_number_label(group_label: str) -> str:
    compact = re.sub(r"\s+", "", group_label).strip()
    if not compact:
        return "-"
    prefixed = re.match(r"^(?:group|g(?=\d))(.+)$", compact, flags=re.IGNORECASE)
    value = prefixed.group(1) if prefixed else compact
    return value or "-"


def _step_display_text(step: object) -> str:
    sequence = getattr(step, "sequence", None)
    if index := getattr(step, "record_index", None):
        return f"{sequence}{step.suffix_note or ''}-{index}"
    if isinstance(sequence, int):
        return str(sequence)
    raw_token = _as_text(getattr(step, "raw_token", "")).strip()
    if raw_token:
        match = re.search(r"\d+", raw_token)
        if match is not None:
            return str(int(match.group(0)))
        return raw_token
    return _as_text(sequence)


def _test_sequence_group_label(value: str) -> str:
    return re.sub(r"^Group\s+", "", value.strip(), flags=re.IGNORECASE)


def _step_description(steps, step_index: int, llcr_indexes: tuple[int, ...]) -> str:
    step = steps[step_index]
    if getattr(step, "description", None) is not None:
        return step.description
    if not is_llcr_test_item(step.test_item):
        suffix = (step.suffix_note or "").strip()
        if not suffix:
            return step.test_item
        # Matrix tokens already retain their parentheses, including legacy full-width pairs.
        if not re.fullmatch(r"\(.*\)|（.*）", suffix):
            suffix = f"({suffix})"
        return f"{step.test_item} {suffix}"
    return llcr_description(steps, step_index, llcr_indexes.index(step_index), len(llcr_indexes))
