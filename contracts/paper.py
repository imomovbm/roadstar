"""
Documents for clients: one description, two kinds of file.

    paper = PdfPaper(...)  or  WordPaper(...)
    paper.title(...); paper.text(...); paper.goods(table); paper.parties(contract)
    return paper.response(document_name(contract, paper.extension))

PdfPaper and WordPaper have the same methods, so the PDF and the Word file of a document always say the
same. Texts are the little HTML of clauses.py: <b>...</b> and <br/>, with values passed through esc().
"""
import re
from html import escape
from io import BytesIO

import docx
import qrcode
from django.http import HttpResponse
from django.utils.http import content_disposition_header
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from docx.text.run import Run
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .clauses import add_line, clean_paragraph_for_pdf, docx_clauses, pdf_clauses, read_lines, use_pdf_font

SIGNATURE = '_' * 24
STAMP_COLOR = 'B3261E'


def esc(value):
    """A value from the database, placed inside a text."""
    return '' if value is None else escape(str(value), quote=False)


# --------------------------------------------------------------------------
# What both kinds of file need
# --------------------------------------------------------------------------

def document_name(contract, extension, part=None, suffix=''):
    """
    '12 ROAD STAR MCHJ.pdf': the number of the contract and the name of the client.
    `part` is the number of an additional agreement: '12-1 ROAD STAR MCHJ.pdf'.
    """
    code = '-'.join(str(value) for value in (contract.code, part) if value)
    name = re.sub(r'["“”„«»]', '', f'{code} {contract.get_client_name() or ""}')
    name = re.sub(r'[\\/:*?<>|\x00-\x1f]+', '-', name)  # Windows allows none of these
    name = ' '.join(name.split())[:100]
    return f"{' '.join([name, suffix]).strip(' .') or 'shartnoma'}.{extension}"


def file_response(content, content_type, filename):
    """Download response whose file name survives Cyrillic letters and quotes."""
    response = HttpResponse(content, content_type=content_type)
    response['Content-Disposition'] = content_disposition_header(True, re.sub(r'[\r\n]+', ' ', filename))
    return response


def qr_png(url):
    buffer = BytesIO()
    qrcode.make(url).save(buffer, format='PNG')
    buffer.seek(0)
    return buffer


def parties(contract):
    """
    The two sides at the end of a document: [{title, name, details: [(label, value)], head}].
    A person or a sole trader may have no INN; then only the JSHSHIR is shown.
    """
    seller, company, person = contract.partner, contract.client_company, contract.client_person
    sides = [{
        'title': 'СОТУВЧИ',
        'name': seller and seller.department_name,
        'details': seller and [
            ('Адрес', seller.address), ('ИНН', seller.tin_number), ('Хисоб рақам', seller.account_number),
            ('Банк', seller.bank_address), ('МФО', seller.mfo), ('Тел', seller.phone_number),
        ],
        'head': seller and seller.head_of_company,
    }]
    client = company or person
    details = []
    if client:
        pinfl = company.pinfl_number_if_yatt if company else person.pinfl
        passport = company.passport_series_number_if_yatt if company else person.passport_number
        details.append(('Адрес', client.address))
        if client.tin_number or not pinfl:
            details.append(('ИНН', client.tin_number))
        if pinfl:
            details.append(('ЖШШИР', pinfl))
        if passport:
            details.append(('Паспорт серия', passport))
        if company:
            details += [('Хисоб рақам', company.account_number), ('Банк', company.bank_address), ('МФО', company.mfo)]
        details.append(('Тел', client.phone_number))
    sides.append({
        'title': 'СОТИБ ОЛУВЧИ',
        'name': contract.get_client_name(),
        'details': details,
        # a person signs with their own name
        'head': contract.get_head_of_company() or (person and person.client_name),
    })
    return [{key: value or ([] if key == 'details' else '') for key, value in side.items()} for side in sides]


def fit_columns(table, width, padding=5):
    """
    The font size and the widths of the columns of a goods table, in points. No word or number is cut
    while a smaller font can prevent it; what is left goes to the columns with long texts.
    """
    heads = [column.title for column in table.columns]
    cells = [[row[i].text for row in table.rows] for i in range(len(heads))]
    totals = [cell.text for cell in table.totals] or [''] * len(heads)
    regular, bold = use_pdf_font('TimesNewRoman'), use_pdf_font('TimesNewRomanBold')

    for size in (7.5, 7, 6.5, 6, 5.5, 5):
        narrow, wide = [], []
        for head, texts, total in zip(heads, cells, totals):
            words = [stringWidth(word, bold, size) for word in f'{head} {total}'.split(' ')]
            words += [stringWidth(word, regular, size) for text in texts for word in text.split(' ')]
            lines = [stringWidth(head, bold, size) / 4] + [stringWidth(text, regular, size) for text in texts]
            # a very long word may not take the place of the others, it is cut
            narrow.append(min(max(words), width / 4) + padding)
            wide.append(max(max(lines) + padding, narrow[-1]))
        if sum(narrow) <= width:
            break
    if sum(narrow) > width:
        return size, [width * value / sum(narrow) for value in narrow]
    spare, wants = width - sum(narrow), [most - least for most, least in zip(wide, narrow)]
    if sum(wants) > spare:
        return size, [least + spare * want / sum(wants) for least, want in zip(narrow, wants)]
    # everything fits on one line: the names get the rest, or all columns equally
    rest = spare - sum(wants)
    names = [i for i, column in enumerate(table.columns) if column.data == 'name'] or list(range(len(wide)))
    return size, [most + (rest / len(names) if i in names else 0) for i, most in enumerate(wide)]


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------

class _NumberedCanvas(Canvas):
    """Writes "1 / 3" under each page. The number of pages is known only at the end."""

    def __init__(self, *args, footer='', margin=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.footer, self.margin, self.pages = footer, margin, []

    def showPage(self):
        self.pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for index, page in enumerate(self.pages, 1):
            self.__dict__.update(page)
            self.setFont('TimesNewRoman', 7.5)
            self.setFillGray(0.35)
            self.drawString(self.margin, 7 * mm, self.footer)
            self.drawRightString(A4[0] - self.margin, 7 * mm, f'{index} / {len(self.pages)}')
            super().showPage()
        super().save()


class PdfPaper:
    extension = 'pdf'
    content_type = 'application/pdf'

    def __init__(self, title, author='', footer='', size=9, margin=12):
        use_pdf_font('TimesNewRoman')
        use_pdf_font('TimesNewRomanBold')
        self.size, self.margin, self.footer = size, margin * mm, footer
        self.width = A4[0] - 2 * self.margin
        self.parts = []
        self.buffer = BytesIO()
        side = self.margin - 6  # ReportLab adds 6 points of its own on every side
        self.document = SimpleDocTemplate(
            self.buffer, pagesize=A4, leftMargin=side, rightMargin=side, topMargin=12 * mm - 6, bottomMargin=13 * mm - 6,
            title=title, author=author or '', creator='roadstar.uz',
        )

    def style(self, align=TA_JUSTIFY, bold=False, size=None, **options):
        size = size or self.size
        return ParagraphStyle('', alignment=align, fontName='TimesNewRoman' + ('Bold' if bold else ''),
                              fontSize=size, leading=options.pop('leading', round(size * 1.3, 1)), **options)

    def _space(self, lines=1.0):
        self.parts.append(Spacer(1, self.size * lines))

    def stamp(self, text):
        color = colors.HexColor(f'#{STAMP_COLOR}')
        self.parts.append(Table(
            [[Paragraph(esc(text), self.style(TA_CENTER, bold=True, size=self.size + 1, textColor=color))]],
            colWidths=[self.width / 2], style=[('BOX', (0, 0), (-1, -1), 1.2, color), ('BOTTOMPADDING', (0, 0), (-1, -1), 5)],
        ))
        self._space()

    def title(self, *lines):
        for line in lines:
            self.parts.append(Paragraph(esc(line), self.style(TA_CENTER, bold=True, size=self.size + 1.5)))
        self._space()

    def between(self, left, right):
        """Two short texts on one line: the place and the date."""
        self.parts.append(Table(
            [[Paragraph(esc(left), self.style(TA_LEFT, bold=True)), Paragraph(esc(right), self.style(TA_RIGHT, bold=True))]],
            colWidths=[self.width / 2] * 2,
            style=[('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)],
        ))
        self._space(0.5)

    def heading(self, text):
        self.parts.append(Paragraph(
            clean_paragraph_for_pdf(text), self.style(TA_CENTER, bold=True, spaceBefore=self.size * 0.9, spaceAfter=3, keepWithNext=1)))

    def text(self, html, align='justify'):
        align = {'justify': TA_JUSTIFY, 'left': TA_LEFT, 'center': TA_CENTER, 'right': TA_RIGHT}[align]
        self.parts.append(Paragraph(clean_paragraph_for_pdf(html), self.style(align, spaceAfter=4)))

    def clauses(self, clauses):
        self.parts += pdf_clauses(clauses, self.style(), final_break=False)

    def goods(self, table):
        size, widths = fit_columns(table, self.width)
        aligns = {'left': TA_LEFT, 'center': TA_CENTER, 'right': TA_RIGHT}
        styles = {(align, bold): self.style(value, bold=bold, size=size, leading=size + 1.5)
                  for align, value in aligns.items() for bold in (False, True)}

        def cells(row, bold=False):
            return [Paragraph(esc(cell.text), styles[cell.column.align, bold]) for cell in row]

        rows = [[Paragraph(esc(column.title), styles['center', True]) for column in table.columns]]
        rows += [cells(row) for row in table.rows]
        if table.totals:
            rows.append(cells(table.totals, bold=True))
        self.parts.append(Table(rows, colWidths=widths, repeatRows=1, style=TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#ECECEC')),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2),
            ('TOPPADDING', (0, 0), (-1, -1), 2.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
            # the total never stands alone on a new page
            *([('NOSPLIT', (0, -2), (-1, -1))] if table.rows and table.totals else []),
        ])))
        self._space(0.7)

    def parties(self, sides, heading='', qr='', details=True):
        """The end of the document, always on one page: the two sides, the place to sign, the QR code."""
        left, center = self.style(TA_LEFT), self.style(TA_CENTER, bold=True)
        rows = [[Paragraph(esc(side['title']), center) for side in sides],
                [Paragraph(esc(side['name']), center) for side in sides]]
        if details:
            rows.append([[Paragraph(f"<font name='TimesNewRomanBold'>{esc(label)}:</font> {esc(value)}", left)
                          for label, value in side['details']] for side in sides])
        rows.append([[Spacer(1, self.size * 2.2), Paragraph(SIGNATURE, center), Paragraph(esc(side['head']), center)]
                     for side in sides])
        parts = [Table(rows, colWidths=[self.width / 2] * 2, style=[
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 12), ('RIGHTPADDING', (0, 0), (-1, -1), 12),
            ('TOPPADDING', (0, 0), (-1, -1), 1), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ])]
        if heading:
            parts.insert(0, Paragraph(esc(heading), self.style(TA_CENTER, bold=True, spaceBefore=self.size, spaceAfter=4)))
        if qr:
            parts += [Spacer(1, self.size), Image(qr_png(qr), width=80, height=80)]
        self.parts.append(KeepTogether(parts))

    def response(self, filename):
        def canvas(*args, **kwargs):
            return _NumberedCanvas(*args, footer=self.footer, margin=self.margin, **kwargs)

        self.document.build(self.parts, canvasmaker=canvas)
        return file_response(self.buffer.getvalue(), self.content_type, filename)


# --------------------------------------------------------------------------
# Word
# --------------------------------------------------------------------------

def _set(parent, name, before=(), **attributes):
    """Add <w:name w:attribute="..."> to an element. Word wants a fixed order: `before` names what must come later."""
    element = OxmlElement(f'w:{name}')
    for key, value in attributes.items():
        element.set(qn(f'w:{key}'), str(value))
    later = next(parent.iterchildren(*(qn(f'w:{tag}') for tag in before)), None) if before else None
    if later is None:
        parent.append(element)
    else:
        later.addprevious(element)
    return element


class WordPaper:
    extension = 'docx'
    content_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    ALIGN = {
        'justify': WD_ALIGN_PARAGRAPH.JUSTIFY, 'left': WD_ALIGN_PARAGRAPH.LEFT,
        'center': WD_ALIGN_PARAGRAPH.CENTER, 'right': WD_ALIGN_PARAGRAPH.RIGHT,
    }

    def __init__(self, title, author='', footer='', size=9, margin=12):
        self.size = size
        self.document = docx.Document()
        properties = self.document.core_properties
        properties.title, properties.author, properties.comments = title[:255], (author or '')[:255], ''

        normal = self.document.styles['Normal']
        normal.font.name, normal.font.size = 'Times New Roman', Pt(size)
        fonts = normal.element.rPr.rFonts
        for script in ('cs', 'eastAsia'):
            fonts.set(qn(f'w:{script}'), 'Times New Roman')
        # without it Word underlines the whole text as misspelled English
        _set(normal.element.rPr, 'lang', val='uz-Cyrl-UZ')
        normal.paragraph_format.space_after = Pt(0)
        normal.paragraph_format.line_spacing = 1.1

        section = self.document.sections[0]
        section.page_width, section.page_height = Mm(210), Mm(297)
        section.left_margin = section.right_margin = Mm(margin)
        section.top_margin, section.bottom_margin = Mm(12), Mm(13)
        section.header_distance = section.footer_distance = Mm(6)
        self.width = Mm(210 - 2 * margin).pt
        self._footer(section.footer.paragraphs[0], footer)

    def _footer(self, paragraph, text):
        paragraph.paragraph_format.tab_stops.clear_all()
        paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(self.width), WD_TAB_ALIGNMENT.RIGHT)
        paragraph.style = self.document.styles['Normal']
        paragraph.add_run(f'{text}\t')
        for part in ('PAGE', ' / ', 'NUMPAGES'):
            if part.isupper():
                field = _set(paragraph._p, 'fldSimple', instr=part)
                run = Run(_set(field, 'r'), paragraph)
                run.text = '1'
                run.font.size = Pt(7.5)
            else:
                paragraph.add_run(part)
        for run in paragraph.runs:
            run.font.size = Pt(7.5)

    def _paragraph(self, place=None, text='', align='justify', bold=False, size=None, before=0, after=0, keep=False):
        paragraph = (place or self.document).add_paragraph()
        paragraph.alignment = self.ALIGN[align]
        self._spacing(paragraph, before, after, keep)
        if text:
            run = paragraph.add_run(text)
            run.bold = bold or None
            run.font.size = Pt(size) if size else None
        return paragraph

    @staticmethod
    def _spacing(paragraph, before=0, after=0, keep=False):
        paragraph.paragraph_format.space_before, paragraph.paragraph_format.space_after = Pt(before), Pt(after)
        paragraph.paragraph_format.keep_with_next = keep or None

    def _table(self, rows, widths):
        """A table with fixed widths, whose rows are never cut by the end of a page."""
        table = self.document.add_table(rows=rows, cols=len(widths))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        margins = _set(table._tbl.tblPr, 'tblCellMar', before=['tblLook'])
        for side in ('left', 'right'):
            _set(margins, side, w=40, type='dxa')
        for column, width in zip(table.columns, widths):
            column.width = Pt(width)
        for row in table.rows:
            _set(row._tr.get_or_add_trPr(), 'cantSplit')
            for cell, width in zip(row.cells, widths):
                cell.width = Pt(width)
        return table

    def stamp(self, text):
        paragraph = self._paragraph(text=text, align='center', bold=True, size=self.size + 1, after=self.size)
        paragraph.runs[0].font.color.rgb = RGBColor.from_string(STAMP_COLOR)

    def title(self, *lines):
        for line in lines:
            self._paragraph(text=line, align='center', bold=True, size=self.size + 1.5, after=self.size if line is lines[-1] else 0)

    def between(self, left, right):
        paragraph = self._paragraph(text=f'{left}\t{right}', align='left', bold=True, after=self.size * 0.6)
        paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(self.width), WD_TAB_ALIGNMENT.RIGHT)

    def heading(self, text):
        paragraph = self._paragraph(align='center', before=self.size * 0.9, after=3, keep=True)
        for line in read_lines(text):
            add_line(paragraph, line)
        for run in paragraph.runs:
            run.bold = True

    def text(self, html, align='justify'):
        for line in read_lines(html):
            add_line(self._paragraph(align=align, after=4), line)

    def clauses(self, clauses):
        docx_clauses(self.document, clauses)

    def goods(self, table):
        size, widths = fit_columns(table, self.width)
        rows = [[(column.title, 'center') for column in table.columns]]
        rows += [[(cell.text, cell.column.align) for cell in row] for row in [*table.rows, table.totals] if row]
        drawn = self._table(len(rows), widths)
        drawn.style = 'Table Grid'
        _set(drawn.rows[0]._tr.get_or_add_trPr(), 'tblHeader')  # again on the next page
        for index, (texts, row) in enumerate(zip(rows, drawn.rows)):
            is_head, is_total = index == 0, bool(table.totals) and index == len(rows) - 1
            for (text, align), cell in zip(texts, row.cells):
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                paragraph = cell.paragraphs[0]
                paragraph.alignment = self.ALIGN[align]
                paragraph.paragraph_format.line_spacing = 1
                # the head and the last product stay with the row below them
                self._spacing(paragraph, 1.5, 1.5, keep=is_head or (bool(table.totals) and index == len(rows) - 2))
                run = paragraph.add_run(text)
                run.font.size, run.bold = Pt(size), is_head or is_total or None
                if is_head:
                    _set(cell._tc.get_or_add_tcPr(), 'shd', before=['vAlign'], val='clear', color='auto', fill='ECECEC')
        self._paragraph(size=self.size * 0.5)

    def parties(self, sides, heading='', qr='', details=True):
        if heading:
            self._paragraph(text=heading, align='center', bold=True, before=self.size, after=4, keep=True)
        table = self._table(3 if details else 2, [self.width / 2] * 2)
        for column, side in enumerate(sides):
            cells = [row.cells[column] for row in table.rows]
            first = cells[0].paragraphs[0]
            first.alignment = self.ALIGN['center']
            self._spacing(first, keep=True)
            first.add_run(side['title']).bold = True
            self._paragraph(cells[0], side['name'], 'center', bold=True, after=3, keep=True)
            if details:
                for index, (label, value) in enumerate(side['details']):
                    paragraph = cells[1].paragraphs[0] if index == 0 else self._paragraph(cells[1], align='left')
                    self._spacing(paragraph, keep=True)
                    paragraph.paragraph_format.left_indent = paragraph.paragraph_format.right_indent = Mm(4)
                    paragraph.add_run(f'{label}: ').bold = True
                    paragraph.add_run('' if value is None else str(value))
            sign = cells[-1].paragraphs[0]
            sign.alignment = self.ALIGN['center']
            self._spacing(sign, before=self.size * 2.4, keep=True)
            sign.add_run(SIGNATURE).bold = True
            self._paragraph(cells[-1], side['head'], 'center', bold=True, keep=bool(qr))
        if qr:
            paragraph = self._paragraph(align='center', before=self.size)
            paragraph.add_run().add_picture(qr_png(qr), width=Pt(80))

    def response(self, filename):
        buffer = BytesIO()
        self.document.save(buffer)
        return file_response(buffer.getvalue(), self.content_type, filename)
