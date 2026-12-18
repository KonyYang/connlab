"""Vocabulary shared by the editable cover and the first project Word target."""
import re

from .report_authoring import customer_report_file_name, report_file_revision


_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_IDENTIFIER = re.compile(r'(?<![A-Z0-9])DL-\d{4}-\d{2}-\d{3}[A-Z0-9]*(?:-CR)?(?![A-Z0-9])', re.I)
_REVISION = re.compile(r'(?:^|[ _-])Rev(?:ision)?[ ._-]+([a-z0-9]+)(?=[ ._-]|$)', re.I)
# Keep arbitrary wording (including Retest, analyses and explicit "Test") intact.
_TEST_FAMILIES = re.compile(
    r'(?:qualification|thermal shock|temperature (?:cycling|rise)|humidity|damp heat|'
    r'vibration|mechanical shock|environmental|durability|salt spray|current rating|'
    r'contact resistance|insulation resistance|dielectric withstand voltage|'
    r'LLCR|DWV|(?:mating|withdraw|retention) force)', re.I)


def suggested_title(product: str, test: str) -> str:
    product = ' '.join(product.split())
    test = ' '.join(test.split())
    if product and test.casefold().startswith(product.casefold() + ' '):
        test = test[len(product):].strip()
    test = re.sub(r'\s+Report$', '', test, flags=re.I)
    if _TEST_FAMILIES.fullmatch(test):
        if product.casefold().endswith(' ' + test.casefold()):
            return product + ' Testing'
        test += ' Testing'
    if test and (product.casefold() == test.casefold() or product.casefold().endswith(' ' + test.casefold())):
        return product
    return f'{product} {test}'.strip()


def file_words(text: str) -> str:
    return _FORBIDDEN.sub('-', ' '.join(text.split())).strip(' .')


class FileNameReview(ValueError):
    def __init__(self, proposed: str, message: str):
        self.proposed = proposed
        super().__init__(message)


def named_report(number: str, title: str) -> str:
    """Reserve room for the customer suffix, keeping the full business wording visible."""
    name = ' '.join(part for part in (number, title, 'Report_Rev_A.docx') if part)
    if len(customer_report_file_name(name).encode('utf-16-le')) > 510:
        raise FileNameReview(name, 'The report filename exceeds the Windows limit. Edit the filename before creating Word.')
    if (_FORBIDDEN.search(title) or _IDENTIFIER.search(title) or re.search(
            r'_Rev_|\.docx?\b|\b(?:customer report|test record)\b|\breport$', title, re.I)):
        raise FileNameReview(name, 'Edit the filename using only the product and test wording, without a path, number or version.')
    return name


def naming_issues(file_name: str, report_number: str, revision: str, title: str = '',
                  *, customer: bool = False) -> list[tuple[str, bool]]:
    """Distinguish a conflicting identity from a custom but reviewable filename."""
    role = 'Customer' if customer else 'Internal'
    expected = report_number + ('-CR' if customer else '')
    issues = []
    ids = _IDENTIFIER.findall(file_name)
    if any(value.casefold() != expected.casefold() for value in ids):
        issues.append((f'{role} filename does not belong to {expected}. Select the correct report.', True))
    level = report_file_revision(file_name)
    # Product revisions in the title (e.g. "Housing Rev. C") are not report revisions.
    _, _, suffix = file_name.casefold().rpartition('report')
    markers = _REVISION.findall(suffix)
    if revision and any(v.upper() != revision.upper() for v in markers):
        issues.append((f'{role} filename and Chapter 8 disagree. Check Rev. {revision}.', True))
    if not ids or not level:
        issues.append((f'Check the {role.lower()} filename against {expected} and the revision record.', False))
    elif title and not issues:
        words = re.sub(r'(?i)\s+Report(?:_Customer)?_Rev_[A-Z]+\.docx$', '', file_name[len(expected):])
        if ' '.join(words.split()).casefold() != file_words(title).casefold():
            issues.append((f'Check the {role.lower()} filename against the first-page title.', False))
    return issues
