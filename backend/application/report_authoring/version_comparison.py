"""Compare two verified working snapshots using their saved chapter projections."""
from collections import Counter

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict

from .submission import _formal


_MAX_SECTIONS = 60
_EXCERPT_LENGTH = 1800


def _from_published_source(output, published):
    return ((output['base_source_id'], output['artifact']['sha256']) in published
            or output.get('evidence', {}).get('internal_import', {}).get('choice') == 'published')


def comparable_outputs(live, state, release):
    if not (state.live or {}).get('document_content') or release['issued']:
        return set()
    issued = {item.get('output_id') for item in (state.delivery or {}, *live.completed_deliveries(state))
              if _formal(item)}
    published = {(item['source_id'], item.get('sha256')) for item in state.live.get('imported_issued', ())}
    if _from_published_source(state.outputs[-1], published):
        return set()
    return {item['output_id'] for item in state.outputs[:-1]
            if item.get('content_storage') and item['output_id'] not in issued
            and not _from_published_source(item, published)}


def _saved_view(marker, output):
    marker = marker or {}
    content = marker.get('content') or {}
    stored = marker.get('document_content') or {}
    identity = output['output_id']
    if (output['artifact']['source_id'] != identity
            or stored.get('source_id') != identity or content.get('source_id') != identity
            or stored.get('source_sha256') != output['artifact']['sha256']
            or 'chapters' not in content or 'regions' not in stored):
        raise Conflict('The saved chapter content for this editor version could not be verified.')
    return content['chapters'], stored['regions']


def _visible_sections(chapters):
    seen, sections = Counter(), {}
    for chapter in chapters:
        number, title = chapter['number'], chapter['title']
        # Editor IDs contain physical positions which can change after an insertion.
        name = number if number is not None else ' '.join(title.casefold().split())
        seen[name] += 1
        lines = []
        for block in chapter['blocks']:
            if block['kind'] == 'table':
                lines.extend(' | '.join(row) for row in block['rows'])
            elif block.get('text'):
                lines.append(block['text'])
        sections[(name, seen[name])] = (chapter['id'], title, '\n'.join(lines))
    return sections


def _excerpt(text, difference):
    if len(text) <= _EXCERPT_LENGTH:
        return text
    start = min(max(0, difference - 180), len(text) - _EXCERPT_LENGTH)
    end = start + _EXCERPT_LENGTH
    return ('…\n' if start else '') + text[start:end] + ('\n…' if end < len(text) else '')


def _differences(earlier, current):
    changes = []
    for key in dict.fromkeys((*earlier, *current)):
        old = earlier.get(key)
        new = current.get(key)
        if old and new and old[1:] == new[1:]:
            continue
        ident, title, _ = new or old
        before, after = old[2] if old else '', new[2] if new else ''
        if old and new and old[1] != new[1]:
            before, after = old[1] + '\n' + before, new[1] + '\n' + after
        difference = next((i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1]),
                          min(len(before), len(after)))
        changes.append(dict(id=ident, title=title[:240], change='changed' if old and new else
                            ('added' if new else 'removed'), before=_excerpt(before, difference),
                            after=_excerpt(after, difference)))
        if len(changes) > _MAX_SECTIONS:
            break
    return changes


def compare(live, project, expected, revision):
    from .internal_state import describe, is_internal, require_revision

    state = require_revision(live, project, expected)
    if not is_internal(state) or not state.outputs:
        raise Conflict('Open a saved version in Report Editor before comparing versions.')
    row = next((version for version in describe(live, state)['history']
                if version['revision'] == revision and version['can_compare']), None)
    if row is None:
        raise Conflict('Choose a saved editor version for comparison. Issued files are in Delivery history.')
    index = next(i for i, output in enumerate(state.outputs) if output['output_id'] == row['output_id'])
    output = state.outputs[index]
    # Read the last stored projection where this selected output was the working copy.
    prior = live.repo.before_output(project, state.outputs[index + 1]['output_id'])
    old = (prior or {}).get('outputs') or ()
    delivery = (prior or {}).get('delivery') or {}
    if _formal(delivery) and delivery.get('output_id') in (None, row['output_id']):
        raise Conflict('Open the issued report in Delivery history.')
    if (not old or prior.get('project_id') != project or old[-1]['output_id'] != row['output_id']
            or old[-1]['base_source_id'] != row['source'] or output['base_source_id'] != row['source']
            or old[-1]['artifact']['sha256'] != row['sha256'] or output['artifact']['sha256'] != row['sha256']):
        raise Conflict('The selected editor version could not be verified.')
    previous_chapters, previous_layout = _saved_view(prior.get('live'), old[-1])
    current_chapters, current_layout = _saved_view(state.live, state.outputs[-1])
    before, after = _visible_sections(previous_chapters), _visible_sections(current_chapters)
    changes = _differences(before, after)
    common = before.keys() & after.keys()
    reordered = [key for key in before if key in common] != [key for key in after if key in common]
    attachments_changed = any(previous_layout.get(key) != current_layout.get(key) for key in ('assets', 'removed'))
    other = (len(changes) > _MAX_SECTIONS or reordered or attachments_changed
             or (not changes and previous_layout != current_layout))
    return dict(current_revision=state.revision, revision=revision,
                sections=changes[:_MAX_SECTIONS], other_changes=other)
