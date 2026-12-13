"""One suggested sentence and placeholder policy for startup and the Word copy."""
import re

PENDING = '[To be confirmed]'
UNRESOLVED_PURPOSE = 'This report concerns {{product}}. [To be confirmed]'
SUGGESTED_PURPOSE = ('This report summarizes the {{test_item}} conducted on {{product}} '
                     'to assess the conformance to AFCI product specification {{specification}}.')


def purpose_specification(value: str | None) -> str:
    specification = (value or '').strip()
    template_marker = 'GS-XX-XXXX (Rev.X, DATE)'
    placeholders = (PENDING.casefold(), template_marker.casefold(), f'[{template_marker}]'.casefold())
    if specification.casefold() in placeholders or re.fullmatch(r'GS[-\s]*', specification, re.I):
        return ''
    return specification


def _fill_purpose(wording, product, test_item, specification):
    values = {'product': product, 'test_item': test_item, 'specification': specification}
    return re.sub(r'\{\{(product|test_item|specification)\}\}',
                  lambda match: values[match.group(1)] or PENDING, wording)


def generated_purpose(report):
    if not report.purpose_text.strip():
        if getattr(report, 'purpose_revision', 0):
            return ''
        if getattr(report, 'suggested_wording', ''):
            return report.suggested_wording
    wording = report.purpose_text if report.purpose_text.strip() else SUGGESTED_PURPOSE
    return _fill_purpose(wording, report.product_name, report.test_description,
                         purpose_specification(report.applicable_specification))


def _project_scope_template(original):
    # Preserve the Word form's article, spacing and punctuation, never its old project values.
    match = re.fullmatch(
        r'(\s*This report summarizes\s+(?:the\s+)?).+?(\s+conducted on\s+).+?'
        r'(\s+to assess the conformance to AFCI product specification\s+).+?(\.?\s*)',
        original, re.I)
    if not match:
        return SUGGESTED_PURPOSE
    opening, on, assessment, ending = match.groups()
    return opening + '{{test_item}}' + on + '{{product}}' + assessment + '{{specification}}' + ending


def purpose_suggestions(report, original=''):
    """Offer project-specific alternatives without changing the paragraph already in Word."""
    product = report.product_name.strip() or PENDING
    item = report.test_description.strip() or PENDING
    specification = purpose_specification(report.applicable_specification) or PENDING
    options = [
        {'label': 'Project test scope',
         'text': _fill_purpose(_project_scope_template(original), product, item, specification)},
        {'label': 'Interim scope', 'text': f'This interim report summarizes the selected tests performed '
         f'on {product} under {specification}. The reported results cover the steps identified in this report.'},
    ]
    tests = dict.fromkeys(step.test_item.strip() for group in report.groups for step in group.steps
                          if step.test_item.strip())
    for name in tests:
        options.append({'label': 'Single test · ' + name,
                        'text': f'This report documents the {name} test on {product} under {specification}.'})
    return options
