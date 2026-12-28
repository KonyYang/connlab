"""Internal chapter and row data, kept alongside the immutable layout/attachment package."""
import json


def project_content(service, state, artifact, data):
    from backend.infrastructure.office.report_authoring.chapters import WordChapters
    path = service.assets.path(state.project_id, artifact)
    chapters, numbers = WordChapters().report_outline(path, data)
    # Persist parsed business content independently of any export location. Complex
    # objects remain in the retained package, never round-tripped through plain text.
    payload = dict(schema=1, source_id=artifact.source_id, chapters=chapters, numbers=numbers)
    try:
        groups, contexts = service.read_worksheet(data)
    except (LookupError, ValueError):
        payload['results_unavailable'] = True
    else:
        payload.update(groups=groups, contexts=[[list(k), v] for k, v in contexts.items()])
    return json.loads(json.dumps(payload, ensure_ascii=False))


def chapters(state):
    from copy import deepcopy
    content = state.live['content']
    if content['source_id'] != state.outputs[-1]['output_id']:
        raise ValueError('The internal document version changed. Reload this report.')
    return deepcopy(content['chapters']), list(content['numbers'])
