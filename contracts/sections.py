"""
The numbered text of a contract: sections 2, 3, ... with their points 2.1, 2.2, ...
Section 1 (the goods) and the last one (the parties) are written by the site itself.

Every organisation has a template (ContractTemplate), edited on the site. Until somebody edits it, it is
the standard text of the site, `standard_sections()`. A new contract gets a copy of the template in
`ContractNew.sections`, so later changes of the template cannot reach it. The order of the list gives
the numbers:

    [{"header": "...", "std": 2, "clauses": [{"text": "...", "std": "2.1"}, ...]}, ...]

`std` is the key of the section or point of the template that the text came from. It is None for one
that somebody added to the contract. In a template every section and point has a key: that of the
standard text, or a new one.

Contracts from before the templates, whose text nobody edited, have no `sections`. Their text is the
standard one with the changes kept in ContractContext.
"""
import hashlib
import json
from typing import NamedTuple
from uuid import uuid4

from django.utils.translation import gettext as _

from .clauses import clean_clause, simplify_html
from .models import ContractTemplate

FIRST_NUMBER = 2
STANDARD_NUMBERS = (2, 3, 4, 5)
MAX_SECTIONS, MAX_CLAUSES, MAX_HEADER = 60, 100, 500


class SectionsError(ValueError):
    """The text or the table cannot be saved. The message is for the user."""


def standard_sections():
    """The text that every template starts from."""
    from .utils import get_default_paragraph_text
    sections = []
    for number in STANDARD_NUMBERS:
        text = get_default_paragraph_text(number)
        sections.append({'header': text['header'][1], 'std': number, 'clauses': [
            {'text': value, 'std': f'{number}.{key}'} for key, value in text['text'].items()]})
    return sections


def template_of(department):
    """What new contracts of this organisation start with. Not in the database until somebody changes it."""
    template = ContractTemplate.objects.filter(department=department).first() if department else None
    return template or ContractTemplate(department=department, sections=standard_sections())


def with_keys(sections):
    """The text of a template: what has no key yet gets one, so contracts find their point again after it moved."""
    used = set()

    def key(std):
        if std is None or std in used:
            std = uuid4().hex[:12]
        used.add(std)
        return std

    return [{
        **section, 'std': key(section['std']),
        'clauses': [{**clause, 'std': key(clause['std'])} for clause in section['clauses']],
    } for section in sections]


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


class Draft(NamedTuple):
    """Everything that the points editor changes in a contract or a template."""
    sections: list
    columns: list = None  # of the table of products, see columns.py
    parties: dict = None  # the last section, see parties.py


def draft_of(owner):
    """What a contract or a template holds now, with the numbers of the points."""
    sections = numbered_sections(owner.sections) if isinstance(owner, ContractTemplate) else contract_sections(owner)
    return Draft(sections, owner.columns, owner.parties)


def version(sections, columns=None, parties=None):
    """Changes when anything of a Draft changes. Tells the editor that somebody else saved in the meantime."""
    return hashlib.sha256(json.dumps([plain_sections(sections), columns, parties], sort_keys=True).encode()).hexdigest()[:16]


def read_posted(post, current, standard):
    """
    The text that the editor sent, checked and cleaned. `current` is what is stored, `standard` what the
    editor can put back. A point that nobody changed keeps its stored text to the letter, so saving one
    point never alters another. Raises SectionsError.
    """
    try:
        posted = json.loads(post.get('sections') or '')
        sections = [{
            'header': ' '.join(str(section['header'] or '').split()),
            'std': section.get('std'),
            'clauses': [{'text': str(clause['text'] or ''), 'std': clause.get('std')} for clause in section['clauses']],
        } for section in posted]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SectionsError(_("Matn to'liq kelmadi. Sahifani yangilab, qayta urinib ko'ring."))

    known = [*standard, *current]
    section_keys = {str(section['std']): section['std'] for section in known}
    clause_keys = {str(clause['std']): clause['std'] for section in known for clause in section['clauses']}
    # what the editor showed and sends back unchanged -> what is stored
    same = {clean_clause(simplify_html(clause['text'])): clause['text']
            for section in known for clause in section['clauses']}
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
        section['std'] = section_keys.get(str(section['std']))
        for key, clause in enumerate(section['clauses'], 1):
            clean = clean_clause(clause['text'])
            if not clean:
                raise SectionsError(_("%(number)s-band bo'sh. Matn yozing yoki bandni o'chiring.") % {'number': f'{number}.{key}'})
            clause['text'] = same.get(clean, clean)
            clause['std'] = clause_keys.get(str(clause['std']))
    return sections


def check_version(post, draft):
    """Raises SectionsError when the text or the table in the database is not the one that this user began with."""
    if post.get('version') != version(*draft):
        raise SectionsError(_("Siz yozayotganda bu matnni boshqa xodim ham o'zgartirdi. Quyida sizning "
                              "matningiz. Saqlasangiz, ularning o'zgarishlari o'rniga shu yoziladi."))


def standard_for_editor(sections):
    """The headings and texts that the editor can put back, by their key."""
    return {
        'sections': [{'std': s['std'], 'header': s['header'], 'clauses': [c['std'] for c in s['clauses']]} for s in sections],
        'clauses': {c['std']: simplify_html(c['text']) for s in sections for c in s['clauses']},
    }
