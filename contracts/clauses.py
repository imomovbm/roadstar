"""
Contract clause text: one reader and three writers (page, PDF, Word).

The text is stored as a little HTML. Everything passes through `read_lines`, so a clause looks the
same everywhere and nothing but the formats below can reach a page or ReportLab, which raises on
markup it doesn't know.

Texts saved before the full editor came have only bold and line breaks. Contracts with such texts
are already with clients, so any other markup in them stays ignored, as before. A text that uses
the new formats begins with RICH.
"""
import re
from collections import Counter
from html import escape
from html.parser import HTMLParser

from django.conf import settings
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.shared import Mm, Pt
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph

RICH = '<!--rich-->'
INLINE = {
    'b': 'b', 'strong': 'b', 'i': 'i', 'em': 'i', 'u': 'u', 'ins': 'u',
    's': 's', 'strike': 's', 'del': 's', 'sup': 'sup', 'sub': 'sub',
}
ORDER = ('b', 'i', 'u', 's', 'sup', 'sub')
OLD_BLOCKS = {'div', 'p'}
BLOCKS = OLD_BLOCKS | {'ul', 'ol', 'li', 'blockquote', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}


class Line:
    def __init__(self, align=None, item=None):
        self.runs = []       # [(formats, text)]
        self.align = align   # None is the contract's own justified text
        self.item = item     # None or (list id, 'ul' / 'ol', item id)
        self.ended = False   # a line break follows

    def add(self, formats, text):
        if self.runs and self.runs[-1][0] == formats:
            text = self.runs.pop()[1] + text
        self.runs.append((formats, text))

    @property
    def text(self):
        return ''.join(text for _, text in self.runs)


class Block:
    """Lines that belong together: running text, an aligned part, or one item of a list."""
    def __init__(self, align=None, item=None, number=0):
        self.align, self.item, self.number, self.lines = align, item, number, []

    @property
    def plain(self):
        return self.align is None and self.item is None

    @property
    def marker(self):
        return f'{self.number}.' if self.item[1] == 'ol' else '•'


class _Reader(HTMLParser):
    def __init__(self, rich):
        super().__init__(convert_charrefs=True)
        self.rich = rich
        self.lines, self.line = [], None
        self.formats, self.aligns, self.lists = Counter(), [], []
        self.item, self.serial, self.hidden = None, 0, 0

    def next_id(self):
        self.serial += 1
        return self.serial

    def open_line(self):
        if self.line is None:
            align = next((a for _, a in reversed(self.aligns) if a), None)
            self.line = Line(None if align == 'justify' else align, self.item)
            self.lines.append(self.line)
        return self.line

    def end_line(self):
        if self.line:
            self.line.ended = True
            self.line = None

    def handle_comment(self, data):
        if data == 'rich':
            self.rich = True

    def handle_starttag(self, tag, attrs):
        if tag in INLINE:
            self.formats[INLINE[tag]] += 1
        elif tag == 'br':
            self.open_line()
            self.end_line()
        elif tag in ('script', 'style'):
            self.hidden += 1
        elif tag in (BLOCKS if self.rich else OLD_BLOCKS):
            self.end_line()
            if not self.rich:
                return
            attrs = dict(attrs)
            align = re.search(r'text-align:\s*(left|center|right|justify)', attrs.get('style') or '')
            align = align[1] if align else attrs.get('align')
            self.aligns.append((tag, align if align in ('left', 'center', 'right', 'justify') else None))
            if tag in ('ul', 'ol'):
                self.lists.append((self.next_id(), tag))
            elif tag == 'li':
                # a list inside a list becomes further items of the outer one
                self.item = (*(self.lists[0] if self.lists else (0, 'ul')), self.next_id())

    def handle_endtag(self, tag):
        if tag in INLINE:
            self.formats[INLINE[tag]] = max(0, self.formats[INLINE[tag]] - 1)
        elif tag in ('script', 'style'):
            self.hidden = max(0, self.hidden - 1)
        elif tag in (BLOCKS if self.rich else OLD_BLOCKS):
            self.end_line()
            if any(name == tag for name, _ in self.aligns):
                while self.aligns.pop()[0] != tag:
                    pass
            if tag in ('ul', 'ol') and self.lists:
                self.lists.pop()
            if tag in ('ul', 'ol', 'li'):
                self.item = None

    def handle_data(self, data):
        data = re.sub(r'[ \t]*[\r\n]+[ \t\r\n]*', ' ', data)
        if self.hidden or not data or (self.line is None and not data.strip(' \t')):
            return
        formats = tuple(name for name in ORDER if self.formats[name] and (self.rich or name == 'b'))
        self.open_line().add(formats, data)


def read_lines(html, rich=False):
    reader = _Reader(rich)
    reader.feed(html or '')
    reader.close()
    return reader.lines


def group(lines):
    blocks = []
    for line in lines:
        last = blocks[-1] if blocks else None
        if not last or (last.align, last.item) != (line.align, line.item):
            number = 0
            if line.item:
                same_list = last and last.item and last.item[0] == line.item[0]
                number = last.number + 1 if same_list else 1
            last = Block(line.align, line.item, number)
            blocks.append(last)
        last.lines.append(line)
    return blocks


def numbered(clauses):
    """Blocks of several (number, text) clauses. Running text goes on from one clause to the next."""
    result = []
    for number, text in clauses:
        blocks = group(read_lines(text))
        if not blocks or blocks[0].item:
            blocks.insert(0, Block())
            blocks[0].lines.append(Line())
        blocks[0].lines[0].runs.insert(0, ((), f'{number}. '))
        if result and result[-1].plain and blocks[0].plain:
            result[-1].lines += blocks.pop(0).lines
        result += blocks
    return result


# ---- The page and the database ----

def _run_html(formats, text):
    text = escape(text, quote=False)
    for name in reversed(formats):
        text = f'<{name}>{text}</{name}>'
    return text


def _line_html(line):
    return ''.join(_run_html(*run) for run in line.runs)


def _html(blocks):
    out, open_list = [], None
    for block in blocks:
        list_id = block.item and block.item[:2]
        if open_list and open_list != list_id:
            out.append(f'</{open_list[1]}>')
        if list_id and open_list != list_id:
            out.append(f'<{list_id[1]}>')
        open_list = list_id
        if block.plain:
            out += [_line_html(line) + ('<br/>' if line.ended else '') for line in block.lines]
            continue
        tag = 'li' if block.item else 'div'
        style = f' style="text-align:{block.align}"' if block.align else ''
        inner = '<br/>'.join(_line_html(line) for line in block.lines)
        if not block.lines[-1].runs:
            inner += '<br/>'
        out.append(f'<{tag}{style}>{inner}</{tag}>')
    if open_list:
        out.append(f'</{open_list[1]}>')
    return ''.join(out)


def simplify_html(html):
    """Clause text for a page: known formats only, balanced and escaped."""
    return _html(group(read_lines(html)))


def numbered_html(number, text):
    return _html(numbered([(number, text)]))


def plain_text(html):
    return ' '.join(line.text for line in read_lines(html) if line.text.strip())


def clean_clause(html):
    """What the editor sent, ready to be stored."""
    lines = read_lines(html, rich=True)
    while lines and not lines[0].text.strip():
        lines.pop(0)
    while lines and not lines[-1].text.strip():
        lines.pop()
    if not lines:
        return ''
    lines[-1].ended = False
    rich = any(line.align or line.item or any(set(formats) - {'b'} for formats, _ in line.runs) for line in lines)
    return (RICH if rich else '') + _html(group(lines))


# ---- PDF ----

PDF_FONTS = {
    'TimesNewRoman': 'TIMES.TTF', 'TimesNewRomanBold': 'TIMESBD.TTF',
    'TimesNewRomanItalic': 'TIMESI.TTF', 'TimesNewRomanBoldItalic': 'TIMESBI.TTF',
}
PDF_TAGS = {'u': 'u', 's': 'strike', 'sup': 'super', 'sub': 'sub'}
PDF_ALIGN = {'left': TA_LEFT, 'center': TA_CENTER, 'right': TA_RIGHT}


def use_pdf_font(name):
    """Parse a large TTF file once per process, and only when a text needs it."""
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name, str(settings.BASE_DIR / 'static' / 'fonts' / PDF_FONTS[name])))
    return name


def _line_pdf(line):
    out = []
    for formats, text in line.runs:
        text = escape(text, quote=False)
        for name in reversed(formats):
            if name in PDF_TAGS:
                text = f'<{PDF_TAGS[name]}>{text}</{PDF_TAGS[name]}>'
        font = ('Bold' if 'b' in formats else '') + ('Italic' if 'i' in formats else '')
        if font:
            text = f"<font name='{use_pdf_font('TimesNewRoman' + font)}'>{text}</font>"
        out.append(text)
    return ''.join(out)


def clean_paragraph_for_pdf(html):
    """A short text, such as a heading, as ReportLab markup."""
    return ''.join(_line_pdf(line) + ('<br/>' if line.ended else '') for line in read_lines(html))


def pdf_clauses(clauses, style, final_break=True):
    """(number, text) clauses as ReportLab paragraphs."""
    blocks, out = numbered(clauses), []
    for block in blocks:
        text = '<br/>'.join(_line_pdf(line) for line in block.lines)
        if block.plain:
            if block is blocks[-1] and final_break:
                text += '<br/>'
            out.append(Paragraph(text, style))
            continue
        options = {'alignment': PDF_ALIGN.get(block.align, style.alignment)}
        if block.item:
            options.update(leftIndent=24, bulletIndent=12, bulletFontName=style.fontName, bulletFontSize=style.fontSize)
        out.append(Paragraph(
            text, ParagraphStyle(name='Clause', parent=style, **options),
            bulletText=block.marker if block.item else None,
        ))
    return out


# ---- Word ----

DOCX_ALIGN = {
    None: WD_ALIGN_PARAGRAPH.JUSTIFY, 'left': WD_ALIGN_PARAGRAPH.LEFT,
    'center': WD_ALIGN_PARAGRAPH.CENTER, 'right': WD_ALIGN_PARAGRAPH.RIGHT,
}


def add_line(paragraph, line):
    """Write one line into a python-docx paragraph."""
    for formats, text in line.runs:
        run = paragraph.add_run(text)
        if 'b' in formats:
            run.bold = True
        if 'i' in formats:
            run.italic = True
        if 'u' in formats:
            run.underline = True
        if 's' in formats:
            run.font.strike = True
        if 'sup' in formats:
            run.font.superscript = True
        elif 'sub' in formats:
            run.font.subscript = True


def docx_clauses(document, clauses):
    """
    Add (number, text) clauses to a python-docx document. Every line is a paragraph of its own:
    Word stretches a justified line that ends with a line break across the whole page.
    """
    paragraph = None
    for block in numbered(clauses):
        for i, line in enumerate(block.lines):
            if i and block.item:
                paragraph.add_run().add_break(WD_BREAK.LINE)
            else:
                paragraph = document.add_paragraph()
                paragraph.alignment = DOCX_ALIGN[block.align or ('left' if block.item else None)]
                paragraph.paragraph_format.space_after = Pt(0)
            if block.item and not i:
                paragraph.paragraph_format.left_indent = Mm(10)
                paragraph.paragraph_format.first_line_indent = Mm(-5)
                paragraph.paragraph_format.tab_stops.add_tab_stop(Mm(10))
                paragraph.add_run(f'{block.marker}\t')
            add_line(paragraph, line)
    if paragraph:
        paragraph.paragraph_format.space_after = Pt(2)
