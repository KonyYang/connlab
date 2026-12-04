"""One suggested sentence and placeholder policy for startup and the Word copy."""
import re

PENDING = '[To be confirmed]'
SUGGESTED_PURPOSE = ('This report summarizes the {{test_item}} conducted on {{product}} '
                     'to assess the conformance to AFCI product specification {{specification}}.')


def generated_purpose(report):
    values = {'product': report.product_name, 'test_item': report.test_description,
              'specification': report.applicable_specification}
    wording = report.purpose_text if report.purpose_text.strip() else SUGGESTED_PURPOSE
    return re.sub(r'\{\{(product|test_item|specification)\}\}',
                  lambda match: values[match.group(1)] or PENDING, wording)
