"""Full-size reports need lossless location checks across edits and report versions."""
from hashlib import sha256
import json

from backend.application.report_authoring.assembly import applied_region_index
from backend.application.report_authoring.document_review import _region_history


def test_result_locations_round_trip_without_repeating_thousands_of_identical_tags():
    owner = 'connlab-report-result:' + 'b' * 32
    regions = [dict(region_id=f'word/document.xml:{i}', sha256=sha256(str(i % 2026).encode()).hexdigest(),
                    owned_result=owner if i else '', associated_result=owner) for i in range(6649)]
    other = dict(regions[1], owned_result='connlab-report-result:old', region_id='word/document.xml:8000')
    index = applied_region_index([*regions, other], [{'result': {'result_id':'b' * 32}}])
    serialized = json.dumps(index)
    assert len(serialized) < len(json.dumps(regions)) / 2
    record = {'evidence': {'applied_region_index': json.loads(serialized)}}
    expected = {r['region_id']: {k:r[k] for k in ('region_id','sha256','owned_result')} for r in regions}
    assert _region_history([record])[1] == expected


def test_legacy_locations_and_newer_overrides_still_follow_the_word_paragraph():
    start = 'word/document.xml:'
    previous = dict(region_id=start+'1', sha256='old', owned_result='old tag')
    legacy = {'evidence': {'applied_regions': [previous, dict(previous,region_id=start+'2')]}}
    changed = dict(previous, owned_result='connlab-report-result:new', sha256='changed')
    batch = {'evidence': {'applied_region_index': applied_region_index([changed],[{'result':{'result_id':'new'}}])}}
    moved = {'evidence': {'paragraph_remap': {'1': 5, '2': 6}}}
    assert _region_history([moved,batch,legacy])[1] == {
        start+'5': dict(changed,region_id=start+'5'), start+'6': dict(previous,region_id=start+'6')}
    removed = {'evidence': {'paragraph_remap': {'5': None}}}
    assert _region_history([removed,moved,batch,legacy])[1] == {start+'6':dict(previous,region_id=start+'6')}
