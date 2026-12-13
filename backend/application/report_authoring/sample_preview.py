"""Render the pending sample edit in isolation, without saving an output or a review."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from .chapters import _read
from .sample_grid import record_grid, restore_grid
from .sample_photos import prepare_photos


def _sample_page(pages):
    headings = [p for p in pages if re.search(
        r'(?im)^\s*(?:3\s*[.)]?\s*)?sample\s*description\s*$', p['text'])]
    if len(headings) == 1:
        return headings[0]['page']
    for p in headings or pages:
        if re.search(r'samples?\s+were\s+received|details of the submitted samples|information was supplied by the requestor',
                     p['text'], re.I):
            return p['page']
    return None


def preview_samples_pdf(service, project_id, output_id, request, files):
    revision = request['expected_revision']
    state, context, output, path = _read(service, project_id, output_id, revision)
    renderer = service.document_review.renderer
    if renderer is None:
        raise ValueError('Microsoft Word preview is not configured on this computer.')
    writer = WordChapters()
    chapter = next((c for c in writer.inspect(path)
                    if c['number'] == 3 and c['id'] == request['chapter_id']), None)
    if not chapter:
        raise ReportAuthoringConflict('Reload Sample description before previewing the current report.')
    edits = request['edits']
    restore_grid(chapter, service.document_review._ancestors(state, output))
    record_grid(chapter, edits, {})
    selections = request.get('photo_plan') or request.get('photos')
    images = None
    if selections:
        # Never invoke the retention callback. Dropping the preview drops staged photos too.
        _, images, _, _ = prepare_photos(service, state, context, output, selections, files, chapter, edits)
    with TemporaryDirectory(prefix='connlab-samples-') as directory:
        preview = path
        if edits or images:
            preview = Path(directory) / 'sample.docx'
            writer.apply(path, preview, chapter['id'], edits, sample_photos=images)
        with writer.protected.readable_copy(preview) as readable:
            result = renderer.render(readable.read_bytes(), review={'changed_text_anchors': [chapter['title']]})
    _, current, _, _ = _read(service, project_id, output_id, revision)
    if current != context:
        raise ReportAuthoringConflict('Project details changed while rendering. Reload the report.')
    return result['content'], _sample_page(result['pages'])
