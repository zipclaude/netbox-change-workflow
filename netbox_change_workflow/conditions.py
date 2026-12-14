# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Conditions on the request answers, used for question visibility ("shown only if")
and for automatic N/A of checklist items ("N/A when").

Grammar (one clause; codes are question codes):

    B10 = Yes           equal (a multi-valued answer: contains)
    D7 ≠ None           different ("!=" also accepted)
    B5 empty            empty
    B5 not empty        not empty

The Italian keywords "vuoto" / "non vuoto" are accepted as well.
An unanswered (or hidden) question makes "=" and "≠" false and "empty" true.
Text that does not follow the grammar (e.g. "no service users") is not
evaluated: such items stay manual.
"""
import re

_CMP = re.compile(r'^\s*(?P<code>[A-Za-z][\w.]*)\s*(?P<op>=|!=|≠)\s*(?P<value>.+?)\s*$')
_EMPTY = re.compile(r'^\s*(?P<code>[A-Za-z][\w.]*)\s+(?P<neg>non\s+|not\s+)?(?:vuoto|empty)\s*$', re.IGNORECASE)


def parse(condition):
    """(code, op, value) with op in '=', '!=', 'empty', 'not_empty'; None if not evaluable."""
    if not condition or not condition.strip():
        return None
    if m := _EMPTY.match(condition):
        return m['code'], 'not_empty' if m['neg'] else 'empty', None
    if m := _CMP.match(condition):
        return m['code'], '!=' if m['op'] in ('!=', '≠') else '=', m['value']
    return None


def is_evaluable(condition):
    return parse(condition) is not None


def referenced_code(condition):
    parsed = parse(condition)
    return parsed[0] if parsed else None


def _values(answer):
    if answer is None or answer == '' or answer == []:
        return []
    if isinstance(answer, dict):  # NetBox object: {"id": ..., "display": ...}
        return [str(answer.get('display', ''))]
    if isinstance(answer, (list, tuple)):
        return [_values(a)[0] for a in answer if _values(a)]
    return [str(answer).strip()]


def evaluate(condition, answers):
    """True / False, or None when the condition is empty or not evaluable."""
    parsed = parse(condition)
    if parsed is None:
        return None
    code, op, value = parsed
    values = _values(answers.get(code))
    if op == 'empty':
        return not values
    if op == 'not_empty':
        return bool(values)
    if not values:
        return False
    return (value in values) if op == '=' else (value not in values)
