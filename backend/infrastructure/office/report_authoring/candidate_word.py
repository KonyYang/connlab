"""Bounded reads and version-scoped Word search metadata. Never cache document bytes."""
from collections import OrderedDict
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import os
from threading import Lock
from zipfile import BadZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError

from backend.infrastructure.files.report_authoring_assets import inspect_upload, readable_word_bytes
from backend.infrastructure.project_library.material_paths import checked_material_path
from backend.infrastructure.files.report_wording_import import inspect_purpose


_CACHE = OrderedDict()
_PURPOSES = OrderedDict()
_LOCK = Lock()
_LIMIT = 50 * 1024 * 1024


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            getattr(info, 'st_birthtime_ns', None), info.st_ctime_ns)


def _search_text(content):
    with readable_word_bytes(content) as readable:
        document = Document(BytesIO(readable))
        roots = [document.element]
        roots.extend(rel.target_part.element for rel in document.part.rels.values()
                     if not rel.is_external and rel.reltype.endswith(('/header', '/footer')))
        return ' '.join(''.join(p.xpath('.//w:t/text()')) for root in roots for p in root.xpath('.//w:p'))


class CandidateWord:
    def __init__(self, files):
        self.files = files

    def _path(self, folder, relative):
        path = checked_material_path(self.files.resolve(folder, relative))
        if not path.is_relative_to(checked_material_path(folder)) or not path.is_file():
            raise ValueError('The indexed report is unavailable.')
        return path

    def version(self, folder, relative):
        info = self._path(folder, relative).stat()
        if not 0 < info.st_size <= _LIMIT:
            raise ValueError('The report exceeds the supported size or is empty.')
        return _identity(info), datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()

    def read(self, folder, relative, version):
        path = self._path(folder, relative)
        with path.open('rb') as stream:
            opened = _identity(os.fstat(stream.fileno()))
            # On Windows stat and fstat may expose different ctime semantics.
            # Compare ctime only within each API, keeping creation time across both.
            if opened[:-1] != version[:-1] or (os.name != 'nt' and opened != version):
                raise ValueError('The indexed report changed.')
            content = stream.read(_LIMIT + 1)
            after = _identity(os.fstat(stream.fileno()))
        if after != opened or len(content) != version[2] or self.version(folder, relative)[0] != version:
            raise ValueError('The indexed report changed.')
        return content

    def purpose(self, folder, relative):
        """Use only the configured index and validate every cached source against its file version."""
        version, _ = self.version(folder, relative)
        key = (folder, relative, version)
        with _LOCK:
            if key in _PURPOSES:
                _PURPOSES.move_to_end(key)
                return _PURPOSES[key]
        view = inspect_purpose(relative, self.read(folder, relative, version))
        with _LOCK:
            _PURPOSES[key] = view
            while len(_PURPOSES) > 256:
                _PURPOSES.popitem(last=False)
        return view

    @staticmethod
    def inspect(key, name, read, *, need_text=False, fresh=False):
        with _LOCK:
            cached = _CACHE.get(key)
            if not fresh and cached and (not need_text or cached[2] is not None):
                _CACHE.move_to_end(key)
                return (*cached, None)
        content = read()
        try:
            number = inspect_upload(name, content, 'layout_reference', '')
            if not number or number.upper().endswith('-CR'):
                raise ValueError('Choose an identified internal report.')
            text = _search_text(content) if need_text else None
        except (BadZipFile, PackageNotFoundError, XMLSyntaxError, KeyError, TypeError, IndexError) as exc:
            raise ValueError('Unreadable Word report.') from exc
        digest = sha256(content).hexdigest()
        with _LOCK:
            # Oversized text is searched in full but never retained or truncated for later searches.
            _CACHE[key] = (number, digest, text if text and len(text) <= 32768 else None)
            _CACHE.move_to_end(key)
            while len(_CACHE) > 512:
                _CACHE.popitem(last=False)
        return number, digest, text, content if fresh else None
