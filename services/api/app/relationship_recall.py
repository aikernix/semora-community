"""Indexed structural leads for comparison within or across catalogs, never approval."""
from __future__ import annotations

from collections import defaultdict

from .relationship_normalization import unconditional_unique_keys
from .relationship_work import GENERIC_KEYWORDS


def _identifier(name):
    return ''.join(c for c in name.casefold() if c.isalnum())


def _key_index(cards):
    """Index qualified entity keys and actual single-column FK spellings within scope."""
    index = defaultdict(set)
    physical = {card['physical_table']: key for key, card in cards.items()}
    fields = {key: {c['name'] for c in card['columns']} for key, card in cards.items()}
    for key, card in cards.items():
        name = _identifier(card['name'].rsplit('.', 1)[-1])
        entities = {name}
        if name.endswith('s') and not name.endswith('ss'):
            entities.add(name[:-1])
        for columns in unconditional_unique_keys(card):
            if len(columns) != 1 or columns[0] not in fields[key]:
                continue
            column = columns[0]
            token = _identifier(column)
            for entity in entities:
                if not entity or not token:
                    continue
                qualified = token if token.startswith(entity) and token != entity else entity + token
                if qualified not in GENERIC_KEYWORDS:
                    index[qualified].add((key, column))
        for fk in card.get('foreign_keys', []):
            target = physical.get(fk.get('target_table'))
            refs, columns = fk.get('columns') or [], fk.get('target_columns') or []
            if (target is None or len(refs) != 1 or len(columns) != 1
                    or refs[0] not in fields[key] or columns[0] not in fields[target]):
                continue
            token = _identifier(refs[0])
            if token and token not in GENERIC_KEYWORDS:
                index[token].add((target, columns[0]))
    return index


def structural_pairs(left, right, focus_ids=None):
    """Yield pairs in A/B order, without a catalog-wide Cartesian product."""
    directions = [(left, right, False)]
    if left is not right:
        directions.append((right, left, True))
    for refs, targets, reverse in directions:
        index = _key_index(targets)
        for key, card in sorted(refs.items()):
            for field in card['columns']:
                token = _identifier(field['name'])
                for target, column in sorted(index.get(token, ())):
                    if focus_ids is not None and key not in focus_ids and target not in focus_ids:
                        continue
                    pair = (target, key) if reverse else (key, target)
                    yield pair, {'reference_table_id': key, 'reference_field': field['name'],
                                 'key_table_id': target, 'key_field': column}


def missing_key_pairs(cards, groups, covered, focus_ids=None):
    """Only compare pairs that neither a declared FK nor a recall group already covers."""
    membership = defaultdict(set)
    for number, group in enumerate(groups):
        for table in group:
            membership[table].add(number)
    declared = {
        (key, fk['columns'][0], fk['target_table'], fk['target_columns'][0])
        for key, card in cards.items() for fk in card.get('foreign_keys', [])
        if fk.get('automatic_relation_available') and len(fk['columns']) == 1
    }
    missing = set()
    for (ref, target), hint in structural_pairs(cards, cards, focus_ids):
        if ref == target or not membership[ref].isdisjoint(membership[target]):
            continue
        pair = tuple(sorted((ref, target)))
        if pair in covered or pair in missing:
            continue
        if (ref, hint['reference_field'], cards[target]['physical_table'], hint['key_field']) in declared:
            continue
        missing.add(pair)
    return sorted(missing)
