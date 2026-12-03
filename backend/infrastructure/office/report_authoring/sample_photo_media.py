"""Remove only superseded document image relationships and their orphaned media."""
import posixpath
from urllib.parse import unquote

from .photo_slots import NS, RELS, _xml


def _target(name, relationship):
    if relationship.get('TargetMode') == 'External':
        return None
    base = posixpath.dirname(posixpath.dirname(name))
    path = unquote(relationship.get('Target', '').split('#', 1)[0])
    return posixpath.normpath(posixpath.join(base, path)).lstrip('/')


def prune(archive, root, relationships, types, replaced_ids):
    if not replaced_ids:
        return set()
    # Other occurrences, including VML fallbacks and deleted revisions, can share
    # the same relationship. Another part can also point at the same media bytes.
    used = {value for node in root.iter() for value in node.attrib.values()}
    candidates = set()
    for rel in list(relationships):
        if (rel.get('Id') in replaced_ids - used and rel.get('Type') == NS['r']+'/image'):
            path = _target(RELS, rel)
            if path and path.startswith('word/media/'):
                candidates.add(path)
                relationships.remove(rel)
    for name in archive.namelist():
        if not candidates:
            break
        if not name.endswith('.rels'):
            continue
        rels = relationships if name == RELS else _xml(archive.read(name))
        candidates.difference_update(_target(name, rel) for rel in rels)
    for item in list(types):
        if unquote(item.get('PartName', '')).lstrip('/') in candidates:
            types.remove(item)
    return candidates
