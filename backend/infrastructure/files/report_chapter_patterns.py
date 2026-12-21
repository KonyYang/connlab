"""Local, immutable chapter pattern versions. Store only operator-selected reusable content."""
from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3
from pathlib import Path


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class ChapterPatterns:
    def __init__(self, root):
        self.path = Path(root) / 'chapter-patterns.sqlite3'

    def _connect(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('CREATE TABLE IF NOT EXISTS patterns (id TEXT PRIMARY KEY, chapter INTEGER NOT NULL, payload TEXT NOT NULL)')
        return db

    def list(self, chapter):
        with closing(self._connect()) as db:
            rows = db.execute(
                'SELECT payload FROM patterns WHERE chapter=? ORDER BY rowid DESC', (chapter,))
            # The legacy picker cannot evaluate eligibility or protect archived wording.
            return [item for row in rows if 'series' not in (item := json.loads(row[0]))]

    def save(self, pattern):
        return self._insert({**pattern, 'id': _digest(pattern)})

    def import_early_purpose(self, row):
        # Keep the immutable identifier referenced by already-stored drafts.
        return self._insert({**row, 'chapter': 1, 'rows': None, 'layout': None,
                             'conditions': '', 'source_title': '1. PURPOSE'})

    def _insert(self, entry):
        with closing(self._connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO patterns VALUES(?,?,?)',
                       (entry['id'], entry['chapter'], json.dumps(entry, ensure_ascii=False)))
        return entry


_HEADER = re.compile(r'^(?:test\s+conditions?|(?:maximum|max\.?)\s+(?:t[- ]?rise|temperature rise)|'
                     r'calculated current|results?|(?:sample|group|step)(?:\s*(?:id|no\.?))?|'
                     r'unit|condition|current|temperature|method|requirement|description|revision|date|'
                     r'remarks?|items?|verdict)$', re.I)


def table_shell(block):
    rows = []
    for i, row in enumerate(block['rows']):
        fields = []
        for j, cell in enumerate(row):
            value = cell.strip().lstrip('\ufeff\u200b\x07').strip()
            if not value:
                fields.append('')
            elif i == 0 and _HEADER.fullmatch(value):
                fields.append(value)
            else:
                fields.append('{{r%d_c%d}}' % (i + 1, j + 1))
        rows.append(fields)
    return rows


def candidates(chapters, source_name, source_hash, number):
    found = []
    for chapter in chapters:
        if chapter['number'] != number:
            continue
        blocks = chapter['blocks']
        for area in [chapter, *chapter.get('result_photos', [])]:
            for note in area.get('report_notes', []):
                if not note['editable']:
                    continue
                found.append(dict(chapter=number, text=note['text'], rows=None, layout=None,
                                  source_name=source_name, source_sha256=source_hash,
                                  source_title=chapter['title'], name=note['text'][:64], conditions=''))
        table_seen = False
        for i, block in enumerate(blocks):
            if block['kind'] == 'table':
                table_seen = True
            if block['kind'] != 'paragraph':
                continue
            # Historical results and equipment are protected. Offer only recognizable
            # note wording for explicit selection, never the table or photo captions.
            if number in (6, 7):
                if not table_seen or not re.match(
                        r'^\s*(?:[*#①]|notes?\b|remarks?\b|see appendix\b|注[:：])', block['text'], re.I):
                    continue
            elif not block['editable']:
                continue
            paragraph = block['text']
            # An adjacent table contributes only its merge structure and labels.
            table = blocks[i+1] if i+1 < len(blocks) and blocks[i+1]['kind'] == 'table' else None
            rows = table_shell(table) if table else None
            # The selected text stays visible for human redaction before publishing the pattern.
            found.append(dict(chapter=number, text=paragraph, rows=rows, layout=table['layout'] if table else None,
                              source_name=source_name, source_sha256=source_hash,
                              source_title=chapter['title'], name=paragraph[:64], conditions=''))
    return found
