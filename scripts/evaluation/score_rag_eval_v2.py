"""Score normalized, independently collected answers for rag_structured_eval_v2.

The input is an export of a real run, not a tool that invokes a RAG system.
See the test set's evaluation_instructions for the input and evidence contract.
"""
import argparse
import json
import re
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path


def normalized(value):
    if isinstance(value, dict):
        return {str(k): normalized(v) for k, v in value.items()}
    if isinstance(value, list):
        return sorted((normalized(v) for v in value), key=lambda v: json.dumps(v, ensure_ascii=False, sort_keys=True))
    if value is None or isinstance(value, bool):
        return value
    s = unicodedata.normalize('NFKC', str(value)).strip()
    try:
        return str(Decimal(s).normalize()) if s and not (len(s) > 1 and s[0] == '0' and s[1].isdigit()) else s
    except InvalidOperation:
        return ''.join(s.split())


def evidence_hit(question, prediction):
    """Match candidate records; a reviewer must verify the quote and row binding."""
    required = question['expected'].get('evidence', [])
    if not required:
        return None
    actual = prediction.get('evidence', [])
    uncertain = False
    for item in required:
        found = False
        unresolved = False
        for hit in actual:
            if not hit.get('source_id'):
                unresolved = True
                continue
            if hit.get('source_id') != item['source_id']:
                continue
            if item.get('page') is not None and hit.get('page') is None:
                unresolved = True
                continue
            if item.get('page') is not None and hit.get('page') != item['page']:
                continue
            fields = hit.get('fields', {})
            if not all(k in fields for k in item.get('fields', {})):
                unresolved = True
                continue
            if not all(normalized(fields[k]) == normalized(v) for k, v in item.get('fields', {}).items()):
                continue
            # Evidence must include the actual returned passage, not just a claim of the label.
            if not isinstance(hit.get('quote'), str) or not hit['quote'].strip():
                unresolved = True
                continue
            quote = unicodedata.normalize('NFKC', hit['quote'])
            compact_quote = ''.join(quote.split())
            values_present = True
            for value in item.get('fields', {}).values():
                needle = ''.join(unicodedata.normalize('NFKC', str(value)).split())
                if re.fullmatch(r'\d+(?:\.\d+)?', needle):
                    present = re.search(r'(?<![\d.])' + re.escape(needle) + r'(?![\d.])', quote) is not None
                else:
                    present = needle in compact_quote
                if not present:
                    values_present = False
                    break
            if not values_present:
                continue
            found = True
            break
        if not found:
            if not unresolved:
                return False
            uncertain = True
    return None if uncertain else True


def score(dataset, predictions):
    questions = dataset['questions']
    by_id = {p['id']: p for p in predictions}
    if len(by_id) != len(predictions):
        raise ValueError('duplicate prediction id')
    known = {q['id'] for q in questions}
    unknown = set(by_id) - known
    if unknown:
        raise ValueError(f'unknown prediction ids: {sorted(unknown)}')
    results = []
    for q in questions:
        p = by_id.get(q['id'])
        if p is None:
            results.append({'id': q['id'], 'scenario': q['scenario'], 'status': 'missing', 'answer_correct': None, 'evidence_hit': None})
            continue
        correct = p.get('outcome') == q['expected']['outcome'] and normalized(p.get('answer')) == normalized(q['expected'].get('answer'))
        results.append({'id': q['id'], 'scenario': q['scenario'], 'status': 'scored', 'answer_correct': correct,
                        'evidence_required': bool(q['expected'].get('evidence')), 'evidence_hit': evidence_hit(q, p)})
    groups = defaultdict(list)
    for item in results:
        groups[item['scenario']].append(item)
    def summary(rows):
        scored = [r for r in rows if r['status'] == 'scored']
        evidence = [r for r in scored if r['evidence_required']]
        return {'total': len(rows), 'scored': len(scored), 'missing': len(rows)-len(scored),
                'answer_correct': sum(r['answer_correct'] for r in scored),
                'evidence_applicable': len(evidence),
                'evidence_hit': sum(r['evidence_hit'] is True for r in evidence),
                'evidence_unknown': sum(r['evidence_hit'] is None for r in evidence)}
    return {'overall': summary(results), 'by_scenario': {k: summary(v) for k, v in groups.items()}, 'results': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', default=str(Path(__file__).resolve().parents[2] / '测试集' / 'rag_structured_eval_v2.json'))
    parser.add_argument('--predictions', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    dataset = json.loads(Path(args.dataset).read_text(encoding='utf-8'))
    predictions = json.loads(Path(args.predictions).read_text(encoding='utf-8'))
    report = score(dataset, predictions)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report['overall'], ensure_ascii=False))


if __name__ == '__main__':
    main()
