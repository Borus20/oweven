"""The Excel file of a group."""

import re
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .cards import Cards
from .money import decimals

CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _put(sheet, row: int, column: int, value: object, currency: str | None = None) -> None:
    if currency:
        places = decimals(currency)
        cell = sheet.cell(row, column, Decimal(value).scaleb(-places))
        cell.number_format = "#,##0" + ("." + "0" * places if places else "")
        return
    if isinstance(value, str):
        cell = sheet.cell(row, column)
        cell.value = CONTROL.sub("", value)
        # a description that starts with "=" stays a description
        cell.data_type = "s"
        return
    sheet.cell(row, column, value)


def workbook(cards: Cards) -> bytes:
    say, names = cards.say, cards.names

    def head(sheet, titles: list[str]) -> None:
        for column, title in enumerate(titles, 1):
            _put(sheet, 1, column, title)
            cell = sheet.cell(1, column)
            cell.font = Font(bold=True)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        sheet.freeze_panes = "A2"
        sheet.sheet_view.rightToLeft = cards.chat.language == "ar"

    book = Workbook()
    sheet = book.active
    sheet.title = say.texts["sheet_expenses"]
    plain = say.texts
    head(sheet, [plain["when"], plain["what"], plain["payer"], plain["amount"], plain["currency"], *names.values()])
    columns = {person: i for i, person in enumerate(names, 6)}
    row = 1
    for row, entry in enumerate(reversed(cards.store.entries(cards.chat.id)), 2):
        when = datetime.fromtimestamp(entry.created, timezone.utc).replace(tzinfo=None)
        _put(sheet, row, 1, when)
        sheet.cell(row, 1).number_format = "yyyy-mm-dd hh:mm"
        _put(sheet, row, 2, entry.what or plain["payment_word" if entry.kind == "payment" else "expense"])
        _put(sheet, row, 3, names[entry.payer])
        _put(sheet, row, 4, entry.amount, entry.currency)
        _put(sheet, row, 5, entry.currency)
        for person, share in entry.shares().items():
            _put(sheet, row, columns[person], share, entry.currency)
    sheet.auto_filter.ref = f"A1:{get_column_letter(5 + len(names))}{row}"
    for column, width in enumerate([17, 32, 16, 13, 10, *[13] * len(names)], 1):
        sheet.column_dimensions[get_column_letter(column)].width = width

    sheet = book.create_sheet(plain["sheet_balance"])
    head(sheet, [plain["person"], plain["balance"], plain["currency"]])
    row = 2
    for currency, balance in cards.store.balances(cards.chat.id).items():
        for person, value in sorted(balance.items(), key=lambda x: -x[1]):
            _put(sheet, row, 1, names[person])
            _put(sheet, row, 2, value, currency)
            _put(sheet, row, 3, currency)
            row += 1
    for column, width in enumerate([24, 16, 10], 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    out = BytesIO()
    book.save(out)
    return out.getvalue()
