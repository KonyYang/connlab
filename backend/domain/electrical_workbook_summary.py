"""Report wording for a reviewed workbook block with precision retained in its rows."""
from decimal import Decimal

from backend.domain.report_result_semantics import display


def result_text(data):
    metric = data.get('workbook_metric')
    if not metric:
        return None
    rows = data['rows']
    recorded = [r for r in rows if r['value'] is not None]
    if not recorded:
        return 'No measured value recorded.'
    qualifier = ' (recorded readings only)' if len(recorded) != len(rows) else ''
    if metric in {'ir', 'dwv'}:
        # Preserve a censoring bound. A mixture with upper/lower censoring cannot
        # generally be reduced to the minimum/maximum of the numeric labels.
        comparators = {r['comparator'] for r in recorded}
        units = {r['source_unit'] for r in recorded}
        if metric == 'ir' and comparators <= {'>', '>=', '≥', '='}:
            target = min(Decimal(r['value']) for r in recorded)
            tied = [r for r in recorded if Decimal(r['value']) == target]
            bound = '>' if all(r['comparator'] == '>' for r in tied) else '≥'
            label = f'Insulation resistance {bound}'
        elif metric == 'dwv' and comparators == {'='}:
            target = max(Decimal(r['value']) for r in recorded)
            label = 'Maximum leakage'
        else:
            return f'{metric.upper()} readings with recorded limits; see individual values.' + qualifier
        # Return the original engineering unit when all measurements share it.
        unit = recorded[0]['unit']
        if len(units) == 1:
            unit = recorded[0]['source_unit']
            factor = {'TΩ': 1000000, 'GΩ': 1000, 'MΩ': 1, 'Ω': Decimal('0.000001'),
                      'mA': 1000, 'µA': 1, 'μA': 1, 'uA': 1, 'nA': Decimal('0.001')}[unit]
            target /= factor
        return f'{label} {display(target)} {unit}' + qualifier
    statistic = data.get('report_statistic','maximum')
    name = 'ΔR' if recorded[0]['quantity'] == 'delta' else 'contact resistance'

    def statistic_text(rows):
        values = [Decimal(r['value']) for r in rows]
        if statistic == 'minimum':
            return f'Minimum {name} {min(values):.5g} mΩ'
        if statistic == 'mean':
            return f'Mean {name} {sum(values)/len(values):.5g} mΩ'
        if statistic == 'range':
            return f'{name.capitalize()} range {min(values):.5g} to {max(values):.5g} mΩ'
        return f'Maximum {name} {max(values):.5g} mΩ'

    circuits = sorted({r.get('circuit') for r in recorded if r.get('circuit')})
    if circuits:
        return '; '.join(c.title() + ' pin: ' + statistic_text([r for r in recorded if r.get('circuit') == c])
                         for c in circuits) + qualifier
    return statistic_text(recorded) + qualifier
