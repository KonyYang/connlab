"""Surface conflicting provenance. Never select a specification from a filename."""
import re

_CODE = re.compile(r"(?<![A-Z0-9])GS[- ]\d+[- ]\d+[A-Z]?(?![A-Z0-9])", re.I)
# Word and application forms also use "GS-12-2113_Rev3" and dotted editions.
_REV = re.compile(r"(?<![a-z0-9])rev(?:ision)?[. :_-]*([a-z0-9]+(?:\.[a-z0-9]+)*)", re.I)


def _codes(text):
    return {match.upper().replace(" ", "-") for match in _CODE.findall(text or "")}


def specification_review(confirmed, imported, revision, attachments):
    """Check structured Matrix metadata first. Attachment names are review hints only."""
    confirmed = (confirmed or "").strip()
    imported = (imported or "").strip()
    matrix_codes = _codes(imported)
    basic_codes = _codes(confirmed)
    if imported:
        matched = (matrix_codes <= basic_codes if matrix_codes else
                   bool(re.search(rf'(?<!\w){re.escape(imported)}(?!\w)', confirmed, re.I)))
        supplied_revision = _REV.search(confirmed)
        revision = _REV.sub(r'\1', revision or '').strip()
        if not matched or (revision and supplied_revision and supplied_revision[1].casefold() != revision.casefold()):
            label = f'{imported} Rev. {revision}' if revision else imported
            return (f'Check the test basis. Basic Information lists {confirmed or "no specification"} '
                    f'and the Matrix source lists {label}. Confirm the applicable specification or project exception.')
    names = set().union(*(_codes(name) for name in attachments))
    if names and not names.intersection(basic_codes):
        return (f'Check the test basis. Basic Information lists {confirmed or "no specification"}. '
                f'Project attachment names suggest {", ".join(sorted(names))}. '
                'Check the original documents and any project exception before delivery.')
    return ''
