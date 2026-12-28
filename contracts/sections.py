"""
The numbered text of a contract: sections 2, 3, ... with their points 2.1, 2.2, ...
Section 1 (the goods) and the last one (the parties) are written by the site itself.

Until somebody edits the text of a contract, `ContractNew.sections` is empty, and the text is the
standard one with the changes kept in ContractContext, as it was before the points editor.
The editor stores the whole text in `ContractNew.sections`, so the order of the list gives the
numbers, and later changes of the standard text cannot reach that contract:

    [{"header": "...", "std": 2, "clauses": [{"text": "...", "std": "2.1"}, ...]}, ...]

`std` names the standard section or point that the text came from. It is None for a new one.
"""
import hashlib
import json

from django.utils.translation import gettext as _

from .clauses import clean_clause, simplify_html

FIRST_NUMBER = 2
STANDARD_NUMBERS = (2, 3, 4, 5)
MAX_SECTIONS, MAX_CLAUSES, MAX_HEADER = 60, 100, 500


class SectionsError(ValueError):
    """The text cannot be saved. The message is for the user."""


def standard_sections():
    from .utils import get_default_paragraph_text
    sections = []
    for number in STANDARD_NUMBERS:
        text = get_default_paragraph_text(number)
        sections.append({'header': text['header'][1], 'std': number, 'clauses': [
            {'text': value, 'std': f'{number}.{key}'} for key, value in text['text'].items()]})
    return sections


def _sections_before_the_editor(contract):
    from .utils import get_default_paragraph_text
    changed = {(row.paragraph_number, row.key, row.value): row.paragraph_text
               for row in contract.contexts.filter(deleted=False)}
    sections = []
    for number in sorted(contract.paragraph_numbers):
        text = get_default_paragraph_text(number)
        standard = number in STANDARD_NUMBERS
        sections.append({
            'number': number,
            'header': changed.get((number, 'header', 1), text['header'][1]),
            'std': number if standard else None,
            'clauses': [{
                'key': key,
                'text': changed.get((number, 'text', key), value),
                'std': f'{number}.{key}' if standard else None,
            } for key, value in text['text'].items()],
        })
    return sections


def numbered_sections(sections):
    """Adds the numbers that follow from the order."""
    return [{
        **section, 'number': number,
        'clauses': [{**clause, 'key': key, 'number': f'{number}.{key}'}
                    for key, clause in enumerate(section['clauses'], 1)],
    } for number, section in enumerate(sections, FIRST_NUMBER)]


def contract_sections(contract):
    """The text of a contract for the page, the PDF, the Word file and the editor."""
    if contract.sections is not None:
        return numbered_sections(contract.sections)
    sections = _sections_before_the_editor(contract)
    for section in sections:
        for clause in section['clauses']:
            clause['number'] = f"{section['number']}.{clause['key']}"
    return sections


def last_number(sections):
    """The number of the section with the addresses of the parties."""
    return max((section['number'] for section in sections), default=FIRST_NUMBER - 1) + 1


def plain_sections(sections):
    """What is stored: no numbers, because the order gives them."""
    return [{
        'header': section['header'] or '', 'std': section['std'],
        'clauses': [{'text': clause['text'] or '', 'std': clause['std']} for clause in section['clauses']],
    } for section in sections]


def version(sections):
    """Changes when the text changes. Tells the editor that somebody else saved in the meantime."""
    return hashlib.sha256(json.dumps(plain_sections(sections), sort_keys=True).encode()).hexdigest()[:16]


def read_posted(raw, current):
    """
    The text that the editor sent, checked and cleaned. A point that nobody changed keeps its stored
    text to the letter, so saving one point never alters another. Raises SectionsError.
    """
    try:
        posted = json.loads(raw or '')
        sections = [{
            'header': ' '.join(str(section['header'] or '').split()),
            'std': section.get('std'),
            'clauses': [{'text': str(clause['text'] or ''), 'std': clause.get('std')} for clause in section['clauses']],
        } for section in posted]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SectionsError(_("Matn to'liq kelmadi. Sahifani yangilab, qayta urinib ko'ring."))

    standard = standard_sections()
    section_keys = {section['std'] for section in standard}
    clause_keys = {clause['std'] for section in standard for clause in section['clauses']}
    # what the editor showed and sends back unchanged -> what is stored
    same = {clean_clause(simplify_html(clause['text'])): clause['text']
            for source in (standard, current) for section in source for clause in section['clauses']}
    if not sections or len(sections) > MAX_SECTIONS:
        raise SectionsError(_("Bo'limlar juda ko'p.") if sections else _("Shartnomada kamida bitta bo'lim bo'lishi kerak."))
    for number, section in enumerate(sections, FIRST_NUMBER):
        if not section['header']:
            raise SectionsError(_("%(number)s-bo'limning sarlavhasi bo'sh.") % {'number': number})
        if len(section['header']) > MAX_HEADER:
            raise SectionsError(_("%(number)s-bo'limning sarlavhasi juda uzun.") % {'number': number})
        if not section['clauses']:
            raise SectionsError(_("%(number)s-bo'limda band yo'q. Band qo'shing yoki bo'limni o'chiring.") % {'number': number})
        if len(section['clauses']) > MAX_CLAUSES:
            raise SectionsError(_("%(number)s-bo'limda bandlar juda ko'p.") % {'number': number})
        section['std'] = section['std'] if section['std'] in section_keys else None
        for key, clause in enumerate(section['clauses'], 1):
            clean = clean_clause(clause['text'])
            if not clean:
                raise SectionsError(_("%(number)s-band bo'sh. Matn yozing yoki bandni o'chiring.") % {'number': f'{number}.{key}'})
            clause['text'] = same.get(clean, clean)
            clause['std'] = clause['std'] if clause['std'] in clause_keys else None
    return sections


def standard_for_editor():
    """Standard headings and texts by their number, as the editor shows them."""
    sections = standard_sections()
    return {
        'sections': [{'std': s['std'], 'header': s['header'], 'clauses': [c['std'] for c in s['clauses']]} for s in sections],
        'clauses': {c['std']: simplify_html(c['text']) for s in sections for c in s['clauses']},
    }
