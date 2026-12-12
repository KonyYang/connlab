"""One suggested sentence and placeholder policy for startup and the Word copy."""
import re

PENDING = '[To be confirmed]'
SUGGESTED_PURPOSE = ('This report summarizes the {{test_item}} conducted on {{product}} '
                     'to assess the conformance to AFCI product specification {{specification}}.')


def purpose_specification(value: str | None) -> str:
    specification = (value or '').strip()
    template_marker = 'GS-XX-XXXX (Rev.X, DATE)'
    placeholders = (PENDING.casefold(), template_marker.casefold(), f'[{template_marker}]'.casefold())
    if specification.casefold() in placeholders or re.fullmatch(r'GS[-\s]*', specification, re.I):
        return ''
    return specification


def generated_purpose(report):
    values = {'product': report.product_name, 'test_item': report.test_description,
              'specification': purpose_specification(report.applicable_specification)}
    wording = report.purpose_text if report.purpose_text.strip() else SUGGESTED_PURPOSE
    return re.sub(r'\{\{(product|test_item|specification)\}\}',
                  lambda match: values[match.group(1)] or PENDING, wording)


def purpose_suggestions(report):
    """Offer project-specific alternatives without changing the paragraph already in Word."""
    product = report.product_name.strip() or PENDING
    item = report.test_description.strip() or PENDING
    specification = purpose_specification(report.applicable_specification) or PENDING
    options = [
        {'label': 'Project test scope', 'text': f'This report summarizes the {item} conducted on {product} '
         f'to assess conformance with {specification}.'},
        {'label': 'Interim scope', 'text': f'This interim report summarizes the selected tests performed '
         f'on {product} under {specification}. The reported results cover the steps identified in this report.'},
    ]
    tests = dict.fromkeys(step.test_item.strip() for group in report.groups for step in group.steps
                          if step.test_item.strip())
    for name in tests:
        options.append({'label': 'Single test · ' + name,
                        'text': f'This report documents the {name} test on {product} under {specification}.'})
    return options
