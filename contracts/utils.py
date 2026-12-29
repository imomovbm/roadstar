"""The documents of a contract, and the standard text of the site. How a document is drawn is in paper.py."""
import base64
import threading
from functools import wraps

from django.shortcuts import get_object_or_404
from django.utils import timezone

from .agreements import agreement_goods, agreement_points, goods_before
from .goods import Line, contract_columns, contract_lines, goods_table, number
from .models import Agreement, ContractNew
from .paper import Fingerprint, PdfPaper, WordPaper, document_name, esc, qr_png
from .parties import parties, parties_heading
from .sections import contract_sections, last_number

SITE = 'https://roadstar.uz'

# ReportLab parses every paragraph with one shared parser object, so two PDFs
# must not be built at the same time in one process (web request + background).
_pdf_lock = threading.RLock()


def one_pdf_at_a_time(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        with _pdf_lock:
            return func(*args, **kwargs)
    return wrapper


def get_default_paragraph_text(paragraph_number):
    default_paragraphs = {
        2: {
            "header": { 1: "ШАРТНОМАНИНГ УМУМИЙ МИҚДОРИ ВА ХИСОБ-КИТОБ ШАРТЛАРИ."},
            "text": {
                        1:"<b>“СОТИБ ОЛУВЧИ”</b> қуйидаги тартибда ва муддатларда тўловларни амалга ошириш мажбуриятини олади: ҳар икки томон ушбу шартномани имзолаган кундан бошлаб 5 банк куни ичида шартноманинг умумий суммасининг 100 фоиз миқдорида олдиндан тўловни амалга оширади.<br/>",
                        2: "Агар <b>“СОТИБ ОЛУВЧИ”</b> шартноманинг 2.1-бандда назарда тутилган шартларни бажармаса,  ушбу шартномадан <b>“СОТУВЧИ”</b> етказиб берилган товарларнинг нархларини ўзгартириш ёки товарларни етказиб бериш бўйича ўз зиммасига олган мажбуриятларни бажаришдан бош тортиш ҳуқуқини ўзида сақлаб қолади.<br/>",
                        3: "Товарнинг 100 фоиз аванс маблағи сотувчининг ҳисоб рақамига келиб тушгандан сўнг 10 куни ичида етказиб берилади.<br/>",
                        4: "Товарлар шартноманинг 2.3-бандда кўрсатилган муддат ичида <b>“СОТИБ ОЛУВЧИ”</b> томонидан ўз кучи ва маблағи билан олиб кетилади.<br/>",
                    }
        },
        3: {
            "header": { 1: "ТОМОНЛАРНИНГ ЖАВОБГАРЛИГИ."},
            "text": {
            1: "<b>“СОТИБ ОЛУВЧИ”</b> томонидан шартноманинг 2.1-бандида назарда тутилган мажбуриятлар бажарилмаган ёки лозим даражада бажарилмаган тақдирда <b>“СОТИБ ОЛУВЧИ”</b> <b>“СОТУВЧИ”</b>га ҳар бир кечиктирилган кун учун тўлов суммасининг 0,4 фоизи миқдорида, лекин кечиктирилган тўлов суммасининг 50 (эллик) фоизидан кўп бўлмаган миқдорда пеня тўлайди.<br/>",
            2: "Товарларни танлаб олмаслик, шунингдек <b>“СОТУВЧИ”</b> шартномада белгиланган муддатда (даврда) уларни етказиб берганда <b>“СОТИБ ОЛУВЧИ”</b> товарларни олишни асоссиз равишда рад этганлик учун сотиб олувчи <b>“СОТУВЧИ”</b> га танлаб олинмаган (ўз муддатида олинмаган) товарлар қийматининг 10 фоизи миқдорида жарима тўлайди. Товарлар танлаб олинмаган (олиш асоссиз рад этилган) ҳолларда, <b>“СОТУВЧИ”</b> жарима ундиришдан ташқари, ушбу товарлар мавжудлигининг кафолатларини тақдим этган ҳолда, <b>“СОТИБ ОЛУВЧИ”</b> дан танлаб олинмаган (ўз муддатида олинмаган) товарлар қиймати тўланишини талаб қилишга ҳақлидир.<br/>",
            3: "Автомашиналарнинг бошқа давлатлар чегараларида навбатларда тўхтаб қолиши, турли эпидемиялар сабабли шахарларнинг ёпилиши ва бошқа ҳолатлар юзага келганда шартноманинг 2.4-бандида белгиланган етказиб бериш муддатининг ўтиши тўхтатилади.<br/>",
            4: "Агарда шартноманинг 2.3 бандида кўрсатилган муддат ичида <b>“СОТУВЧИ”</b> томонидан етказилган товарни <b>“СОТИБ ОЛУВЧИ”</b> қабул қилиб олмаса (асоссиз рад этса), ҳисобварақ фактурани асоссиз рад этса, ишончнома бермаса, юборилган товар-транспорт юк хатини асоссиз рад этса, <b>“СОТИБ ОЛУВЧИ”</b> томонидан олдиндан <b>“СОТУВЧИ”</b>нинг ҳисоб рақамига ўтказиб берилган маблағ қайтарилмайди ва <b>“СОТУВЧИ”</b> ҳисобида қолади.<br/>",
            }
        },
        4: {
            "header": { 1: "ФОРС-МАЖОР."},
            "text": {
            1: "Умумэътироф этилган форс-можор ҳолатлари юзага келган тақдирда, ҳеч бир томон мажбуриятларнинг тўлиқ ёки қисман бажарилмаганлиги учун жавобгар бўлмайди. Бундай мажбуриятларга эга бўлган томон бошқа томонни улар пайдо бўлган кундан бошлаб 2 (икки) календар кун ичида хабардор қилиши шарт.<br/>"
            }
        },
        5: {
            "header": { 1: "НИЗОЛАРНИ ҲАЛ ҚИЛИШ ТАРТИБИ ВА БОШҚА ШАРТЛАР"},
            "text": {
            1: "Мазкур шартнома бўйича томонлар ўртасида юзага келадиган низо ва келишмовчиликлар ўзаро музокаралар ўтказиш йўли билан ҳал этилади.<br/>",
            2: "Шартномани бажариш чоғида юзага келган низо ва келишмовчиликларни музокаралар йўли билан ҳал этишнинг имконияти бўлмаса, улар Ўзбекистон Республикасининг амалдаги қонунчилиги асосида Бухоро туманлараро иқтисодий судда ҳал этилади.<br/>",
            3: "Ушбу шартнома ҳар икки томон имзолаган кундан бошлаб кучга киради ва тўлиқ бажарилгунга қадар амал қилади.<br/>",
            4: "Шартномани ўзгартириш ёки муддатидан олдин бекор қилиш томонларнинг ўзаро розилиги билан амалга оширилиши ва ёзма равишда амалга оширилиши керак.<br/>",
            5: "Ушбу шартнома билан тартибга солинмаган масалалар Ўзбекистон Республикасининг амалдаги қонунчилиги билан тартибга солинади.<br/>",
            6: "Мазкур шартнома Ўзбекистон Республикасининг амалдаги қонунчилигига мувофиқ талқин этилади ва ижро этилади.<br/>",
            7: " Ушбу шартнома ҳар бири бир хил юридик кучга эга бўлган икки нусхада имзоланди.<br/>",
            }
        },
    }

    return default_paragraphs.get(paragraph_number, {
        "header": {1:None},
        "text": {1:"Paragraf matni topilmadi."}
    })

uNames = ["", "бир", "икки", "уч", "тўрт", "беш", "олти", "етти", "саккиз", "тўққиз"]
dNames = ["", "ўн", "йигирма", "ўттиз", "қирқ", "эллик", "олтмиш", "етмиш", "саксон", "тўқсон"]
cNames = ["", "бир юз", "икки юз", "уч юз", "тўрт юз", "беш юз", "олти юз", "етти юз", "саккиз юз", "тўққиз юз"]

def read_class(num_str):
    num_str = num_str.zfill(3)
    c, d, u = int(num_str[0]), int(num_str[1]), int(num_str[2])
    result = []
    if c: result.append(cNames[c])
    if d: result.append(dNames[d])
    if u: result.append(uNames[u])
    return " ".join(result).strip()


def num_to_uz_cyrillic_text(value):
    try:
        num = int(value)
    except (ValueError, TypeError):
        return value

    if num == 0:
        return "нол"

    parts = []
    num_str = str(num).zfill(12)
    trillions = num_str[:-12]
    billions = num_str[-12:-9]
    millions = num_str[-9:-6]
    thousands = num_str[-6:-3]
    rest = num_str[-3:]

    if trillions and int(trillions) > 0:
        parts.append(read_class(trillions) + " триллион")
    if int(billions) > 0:
        parts.append(read_class(billions) + " миллиард")
    if int(millions) > 0:
        parts.append(read_class(millions) + " миллион")
    if int(thousands) > 0:
        parts.append(read_class(thousands) + " минг")
    if int(rest) > 0:
        parts.append(read_class(rest))

    result = " ".join(parts)

    # Clean-ups
    result = result.replace("бир юз минг", "юз минг")
    result = result.replace("бир юз миллион", "юз миллион")
    result = result.replace("миллион минг", "миллион")
    result = result.replace("миллиард миллион", "миллиард")
    if result.strip() == "бир минг":
        result = "минг"
    return result.strip()

# --------------------------------------------------------------------------
# QR codes: they open the PDF for the client
# --------------------------------------------------------------------------

def contract_qr_url(contract):
    """Empty until the contract is public."""
    if not (contract.is_public and contract.public_token):
        return ''
    return f"{SITE}/contracts/{'canceled' if contract.canceled else 'public'}-pdf/{contract.public_token}/"


def agreement_qr_url(contract, agreement):
    if not (contract.is_public and contract.public_token and agreement.is_public):
        return ''
    return f"{SITE}/contracts/public-pdf/{contract.public_token}/agreement/{agreement.pk}/"


def qr_base64(url):
    return f"data:image/png;base64,{base64.b64encode(qr_png(url).getvalue()).decode()}" if url else None


# --------------------------------------------------------------------------
# The contract. The page (_paper.html) uses the same texts.
# --------------------------------------------------------------------------

PLACE = "Бухоро ш."
SUBJECT_CLAUSES = [
    ('1.1', "<b>“СОТУВЧИ”</b> қуйидаги товарларни етказиб бериш, <b>“СОТИБ ОЛУВЧИ”</b> товарлар учун шартномада кўрсатилган муддатларда хақ тўлаш ва товарларни тўлиқ миқдорда қабул қилиб олиш мажбуриятини ўз зиммасига олади."),
    ('1.2', "Товар ҳақида маълумотлар Ушбу шартноманинг № 1-жадвалида кўрсатилган ёки товар-транспорт юк хати орқали юборилган бўлади."),
    ('1.3', "<b>“СОТИБ ОЛУВЧИ”</b> 1-жадвалда кўрсатилган жами шартнома суммасидан ошмаган ҳолда бошқа товарлар олиш хуқуқига эга."),
]
CANCELED = "ШАРТНОМА БЕКОР ҚИЛИНГАН"
SELLER, BUYER = "“СОТУВЧИ”", "“СОТИБ ОЛУВЧИ”"


def _day(date):
    return date.strftime('%d.%m.%Y')


def _acts_through(contract, words):
    """"..., on whose behalf director X acts": nothing for a person who signs for themselves."""
    head = contract.get_head_of_company()
    return f" {words} <b>{esc(head)}</b>" if head else ''


def intro_text(contract):
    seller = contract.partner
    seller_name, buyer_name = ("“Бажарувчи”", "“Буюртмачи”") if contract.old_party_names else (SELLER, BUYER)
    return (
        f"<b>{esc(seller and seller.department_name)}</b> (бундан буён - {seller_name} деб аталади) номидан ҳаракат қилувчи директор "
        f"<b>{esc(seller and seller.head_of_company)}</b>, бир томондан, ва "
        f"<b>{esc(contract.get_client_name())}</b> (бундан буён – {buyer_name} деб аталади)"
        f"{_acts_through(contract, 'номидан ҳаракат қилувчи директор')}, иккинчи томондан, "
        "биргаликда “Тарафлар”, алоҳида эса “Тараф” деб аталувчилар мазкур шартномани қуйидагилар ҳақида туздилар:"
    )


def subject_text(contract):
    seller_name, buyer_name = ("Ижрочи", "Мижоз") if contract.old_party_names else (SELLER, BUYER)
    return (f"<b>Ушбу шартномага биноан, {buyer_name} тўлайди ва қабул қилади ва {seller_name} қуйидаги шартлар асосида "
            "товарларни (хизматларни) етказиб беради:</b>")


def total_text(table):
    """The sum of a goods table, in words and in figures."""
    return (f"<b>Шартноманинг умумий миқдори: ҚҚС инобатга олган холда - {num_to_uz_cyrillic_text(table.total)} сўм</b> "
            f"(сумма сўзлар билан), ({number(table.total)})")


def contract_table(contract):
    return goods_table(contract_lines(contract), contract_columns(contract))


def _write_contract(kind, pk):
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    seller = contract.partner
    paper = kind(title=f"Шартнома №{contract.code}", author=seller and seller.department_name, footer=f"Шартнома №{contract.code}")
    if contract.canceled:
        paper.stamp(CANCELED)
    paper.title("ОЛДИ-СОТДИ ШАРТНОМАСИ", f"Шартнома №{contract.code}")
    paper.between(PLACE, _day(contract.created_date))
    paper.text(intro_text(contract))

    paper.heading("1. ШАРТНОМА ПРЕДМЕТИ")
    paper.text(subject_text(contract))
    paper.text("1-жадвал", align='right')
    table = contract_table(contract)
    paper.goods(table)
    paper.text(total_text(table), align='center')
    paper.clauses(SUBJECT_CLAUSES)

    sections = contract_sections(contract)
    for section in sections:
        paper.heading(f"{section['number']}. {section['header'] or ''}")
        paper.clauses([(clause['number'], clause['text']) for clause in section['clauses']])

    paper.parties(parties(contract), f"{last_number(sections)}. {parties_heading(contract)}", contract_qr_url(contract))
    return paper.response(document_name(contract, paper.extension))


@one_pdf_at_a_time
def generate_contract_pdf(pk):
    return _write_contract(PdfPaper, pk)


def generate_contract_docx(pk):
    return _write_contract(WordPaper, pk)


def contract_fingerprint(pk):
    """Changes when anything that the PDF says changes. Much faster than making the PDF."""
    return _write_contract(Fingerprint, pk)


# --------------------------------------------------------------------------
# The cancellation, and additional agreements
# --------------------------------------------------------------------------

@one_pdf_at_a_time
def generate_contract_canceled_pdf(pk):
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    seller, client = contract.partner, contract.client_company
    paper = PdfPaper(f"Шартнома №{contract.code}: бекор қилиш", seller and seller.department_name,
                     footer=f"Шартнома №{contract.code}: бекор қилиш", size=11, margin=25)
    paper.title(f"{contract.code} - ШАРТНОМАНИ БЕКОР ҚИЛИШ КЕЛИШУВ БАЁННОМАСИ")
    paper.between(_day(timezone.localtime(contract.updated_at)), "Бухоро шахар")
    paper.text(
        f"{_day(contract.created_date)} даги <b>{esc(contract.code)}</b> - сонли олди-сотди шартномаси бўйича томонлар "
        f"<b>«Сотувчи»</b> деб номланувчи <b>{esc(seller and seller.department_name)}</b> низомига асосан иш юритувчи "
        f"<b>директор {esc(seller and seller.head_of_company)}</b> бир томондан "
        f"<b>«Сотиб олувчи» {esc(contract.get_client_name())}</b>{_acts_through(contract, 'низомига асосан иш юритувчи')} "
        "иккинчи томондан шартномани бекор қилишга келишувга келдилар."
    )
    paper.text("Кўчирилган аванс пулини <b>«Сотиб олувчи»</b>нинг қуйидаги хисоб рақамига кўчирилади:")
    lines = [f"<b>{esc(contract.get_client_name())}</b>"]
    if client:
        lines += [f"Х/Р: {esc(client.account_number)}", f"МФО: {esc(client.mfo)}", f"ИНН: {esc(client.tin_number)}"]
    paper.text('<br/>'.join(lines), align='left')
    paper.parties(parties(contract), qr=contract_qr_url(contract), details=False)
    return paper.response(document_name(contract, paper.extension, suffix='(bekor qilish)'))


def agreement_text(contract, agreement):
    """Everything that an additional agreement says, for its page, its PDF and its Word file."""
    seller = contract.partner
    points = agreement_points(agreement)
    changed = []
    text = {
        "title": [f"{_day(contract.created_date)} ЙИЛДАГИ №{contract.code} ШАРТНОМАГА", f"ҚЎШИМЧА КЕЛИШУВ №{agreement.code}"],
        "date": _day(agreement.created_date),
        "place": "Бухоро шахар",
        "intro": (
            f"<b>{esc(seller and seller.department_name)}</b> (кейинги ўринларда «Сотувчи» деб номланади) номидан Устав асосида фаолият юритувчи директор "
            f"<b>{esc(seller and seller.head_of_company)}</b> бир тарафдан ва <b>{esc(contract.get_client_name())}</b> "
            f"(кейинги ўринларда «Сотиб олувчи» деб номланади){_acts_through(contract, 'устав асосида фаолият юритувчи раҳбар')} "
            "иккинчи тарафдан, мазкур қўшимча келишувни қуйидагилар хақида туздилар:"
        ),
        "heading": "1. ШАРТНОМА МАЗМУНИ.",
        "points": points,
    }
    if agreement.changes_goods:
        columns = contract_columns(contract)
        before = goods_table([Line.of(row) for row in goods_before(contract, agreement)], columns)
        table = goods_table([Line.of(row) for row in agreement_goods(agreement)], columns)
        changed.append("1-жадвалига (маҳсулотлар рўйхати, миқдори ва нархи)")
        text |= {
            "goods_intro": "Шартноманинг 1-бўлимидаги 1-жадвал қуйидаги таҳрирда баён этилсин:",
            "table": table,
            "total": total_text(table),
            "sum_change": "" if before.total == table.total else (
                f"Шартноманинг умумий суммаси {number(before.total)} сўмдан <b>{number(table.total)}</b> сўмга ўзгартирилсин."),
            "points_intro": "Шартноманинг қуйидаги пунктлари янги таҳрирда баён этилсин:" if points else "",
            "closing": (
                "Шартноманинг мазкур қўшимча келишув билан ўзгартирилмаган шартлари ўз кучида қолади.<br/>"
                "Мазкур қўшимча келишув шартноманинг ажралмас қисми ҳисобланади, икки томон имзолаган кундан бошлаб кучга киради "
                "ва бир хил юридик кучга эга бўлган икки нусхада тузилди."
            ),
        }
    if points or not changed:
        numbers = esc(', '.join(point or '' for point, _text in points))
        changed.append(f"{numbers} пунктларига" + ("" if changed else " ва реквизитларига"))
    text["subject"] = (
        f"<b>Мазкур қўшимча келишув</b> {_day(contract.created_date)} йилдаги {esc(contract.code)} шартноманинг "
        f"{' ва '.join(changed)} ўзгартириш киритиш тўғрисида тузилди."
    )
    return text


def _write_agreement(kind, pk, num):
    contract = get_object_or_404(ContractNew, pk=pk, deleted=False)
    agreement = get_object_or_404(Agreement, contract=contract, pk=num, deleted=False)
    seller, text = contract.partner, agreement_text(contract, agreement)
    name = f"Шартнома №{contract.code}, қўшимча келишув №{agreement.code}"
    # the product table needs the width of the page, like in the contract
    paper = kind(name, seller and seller.department_name, footer=name,
                 **({'size': 10, 'margin': 12} if agreement.changes_goods else {'size': 11, 'margin': 25}))
    if contract.canceled:
        paper.stamp(CANCELED)
    paper.title(*text["title"])
    paper.between(text["date"], text["place"])
    paper.text(text["intro"])
    paper.heading(text["heading"])
    paper.text(text["subject"])
    if agreement.changes_goods:
        paper.text(text["goods_intro"])
        paper.text("1-жадвал", align='right')
        paper.goods(text["table"])
        paper.text(text["total"], align='center')
        if text["sum_change"]:
            paper.text(text["sum_change"])
        if text["points_intro"]:
            paper.text(text["points_intro"])
    if text["points"]:
        paper.clauses(text["points"])
    elif not agreement.changes_goods:
        paper.text("...")
    if agreement.changes_goods:
        paper.text(text["closing"])
    paper.parties(parties(contract), parties_heading(contract), agreement_qr_url(contract, agreement))
    return paper.response(document_name(contract, paper.extension, part=agreement.code))


@one_pdf_at_a_time
def generate_agreement_pdf(pk, num):
    return _write_agreement(PdfPaper, pk, num)


def generate_agreement_docx(pk, num):
    return _write_agreement(WordPaper, pk, num)
