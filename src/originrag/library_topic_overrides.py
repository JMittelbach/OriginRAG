import json
import logging
from functools import lru_cache
from pathlib import Path
import re


@lru_cache(maxsize=8)
def _read_assignments(path, stamp):
    try:
        with Path(path).open(encoding='utf-8') as stream:
            content = stream.read(4_000_001)
        if len(content) > 4_000_000:
            raise ValueError('Topic overrides exceed the size limit.')
        data = json.loads(content)
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('Unsupported topic override format.')
        groups = data.get('groups')
        if not isinstance(groups, list) or len(groups) > 50:
            raise ValueError('Expected at most 50 curated groups.')
        assignments, seen_groups = {}, set()
        for group in groups:
            if not isinstance(group, dict):
                raise ValueError('Invalid curated group.')
            key, label, members = group.get('id'), group.get('label'), group.get('paper_ids')
            if not isinstance(key, str) or not re.fullmatch(r'curated_[a-z0-9_]{1,64}', key) or key in seen_groups:
                raise ValueError('Curated groups need unique identifiers.')
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 120:
                raise ValueError('Curated groups need a short label.')
            if not isinstance(members, list) or len(members) > 50_000:
                raise ValueError('Invalid curated membership list.')
            seen_groups.add(key)
            for paper in members:
                if not isinstance(paper, str) or not paper or len(paper) > 128:
                    raise ValueError('Invalid paper identifier.')
                if paper in assignments and assignments[paper][0] != key:
                    raise ValueError('A paper may belong to only one chart group.')
                assignments[paper] = (key, label.strip())
        return assignments
    except (OSError, UnicodeError, ValueError) as exc:
        logging.getLogger(__name__).warning('Ignoring invalid local topic overrides at %s: %s', path, exc)
        return {}


def apply_library_topic_overrides(records, path):
    """Overlay local, explicitly curated chart groups without changing the corpus."""
    source = tuple(records)
    path = Path(path)
    try:
        info = path.stat()
    except OSError:
        return source
    assignments = _read_assignments(str(path.resolve()), (info.st_mtime_ns, info.st_ctime_ns, info.st_size))
    if not assignments:
        return source
    return tuple(
        dict(row, topic=assignments[row['paper_id']][0], topic_label=assignments[row['paper_id']][1], topic_curated=True)
        if row.get('paper_id') in assignments else row
        for row in source
    )
