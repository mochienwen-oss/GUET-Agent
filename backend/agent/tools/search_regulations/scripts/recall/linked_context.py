"""Resolve explicit links between document sections."""
import json
from core.paths import BACKEND_ROOT
import re
import unicodedata

from agent.core.citations import clean_path, short_title

RULES_PATH = BACKEND_ROOT / 'data/regulation_context_links.json'


def _norm(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value or ''))


def links_for(seed):
    if not RULES_PATH.exists():
        return []
    rules = json.loads(RULES_PATH.read_text(encoding='utf-8'))
    if rules.get('version') != 'regulation-context-links/1':
        raise ValueError('Unsupported regulation context link version')
    path = [_norm(p) for p in clean_path(seed.get('heading_path') or [], seed.get('source') or '')]
    title = _norm(short_title(seed.get('source') or ''))
    return [dict(link, source_sha256=document['source_sha256']) if document.get('source_sha256') else link
            for document in rules['documents'] if _norm(short_title(document['title'])) == title
            for link in document['links']
            if path[:len(link['from'])] == [_norm(p) for p in link['from']]
            and (not link.get('required_for') or path != [_norm(p) for p in link['to']])
            and (not link.get('block_type') or seed.get('block_type') == link['block_type'])]


def resolve_link(seed, link, rows):
    wanted = [_norm(p) for p in link['to']]
    return [r for r in rows if r.get('document_id') == seed.get('document_id')
            and all(r.get(k) == seed.get(k) and seed.get(k) for k in
                    ('source', 'source_sha256', 'chunking_version'))
            and [_norm(p) for p in clean_path(r.get('heading_path') or [], r.get('source') or '')] == wanted
            and link['quote'] in r.get('text', '')]
