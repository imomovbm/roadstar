"""
A list as an Excel file. openpyxl makes an object of every cell, which takes a second for a few thousand
rows and holds up a web process. A plain list needs a fraction of that file format, so it is written here.
"""
import re
import zipfile
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape, quoteattr

HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
RELATIONS = 'http://schemas.openxmlformats.org/package/2006/relationships'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml'

FILES = {
    '[Content_Types].xml': (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{TYPE}.sheet.main+xml"/>'
        f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{TYPE}.worksheet+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{TYPE}.styles+xml"/></Types>'),
    '_rels/.rels': (
        f'<Relationships xmlns="{RELATIONS}"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'),
    'xl/_rels/workbook.xml.rels': (
        f'<Relationships xmlns="{RELATIONS}"><Relationship Id="rId1" Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{OFFICE}/styles" Target="styles.xml"/></Relationships>'),
    # The looks of a cell, by number: 0 text, 1 heading, 2 whole number (1 000 000), 3 date
    'xl/styles.xml': (
        f'<styleSheet {MAIN}><numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/></numFmts>'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'),
}
FIRST_DAY = date(1899, 12, 30).toordinal()  # Excel counts the days from here
LONGEST = 32767  # characters in a cell
HEADING = ' s="1"'
# XML has no place for most control characters
NO_PLACE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def _row(number, values, columns, look=''):
    cells = []
    for column, value in zip(columns, values):
        if value is None or value == '':
            continue
        if isinstance(value, int):
            cells.append(f'<c r="{column}{number}" s="2"><v>{value:d}</v></c>')
        elif isinstance(value, date):
            cells.append(f'<c r="{column}{number}" s="3"><v>{value.toordinal() - FIRST_DAY}</v></c>')
        else:  # always text: a client name that starts with "=" is not a formula
            text = escape(NO_PLACE.sub('', str(value)[:LONGEST]))
            cells.append(f'<c r="{column}{number}"{look} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
    return f'<row r="{number}">{"".join(cells)}</row>'


def write_xlsx(title, headers, rows, widths=()):
    """
    The bytes of a file with one sheet: a heading that stays in place, then the rows. A value is a text, a whole
    number, a date or None. At most 26 columns.
    """
    columns = [chr(ord('A') + index) for index in range(len(headers))]
    sizes = ''.join(f'<col min="{index}" max="{index}" width="{width}" customWidth="1"/>' for index, width in enumerate(widths, 1))
    book = (f'<workbook {MAIN} xmlns:r="{OFFICE}"><sheets><sheet name={quoteattr(str(title))} sheetId="1" r:id="rId1"/>'
            '</sheets></workbook>')
    file = BytesIO()
    with zipfile.ZipFile(file, 'w', zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
        for name, text in {**FILES, 'xl/workbook.xml': book}.items():
            archive.writestr(name, HEAD + text)
        with archive.open('xl/worksheets/sheet1.xml', 'w') as sheet:
            sheet.write((
                f'{HEAD}<worksheet {MAIN}><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
                f'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>{f"<cols>{sizes}</cols>" if sizes else ""}'
                f'<sheetData>{_row(1, headers, columns, HEADING)}').encode())
            part = []  # a long list does not have to be in the memory at once
            for number, values in enumerate(rows, 2):
                part.append(_row(number, values, columns))
                if len(part) == 500:
                    sheet.write(''.join(part).encode())
                    part.clear()
            sheet.write((''.join(part) + '</sheetData></worksheet>').encode())
    return file.getvalue()
