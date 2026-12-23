"""PDFs of the kinds people have: drawn tables, reports without lines, tables that
go on over pages, scans, and sideways or protected pages."""

import io
import random

import pypdfium2
from reportlab.lib import colors, pdfencrypt
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

STYLES = getSampleStyleSheet()
PROSE = (
    "The company had a good year. Revenue grew in all regions, and costs were held "
    "at the level of the year before. The board expects the same for next year. "
)
SALES = [
    ["Region", "Units", "Revenue"],
    ["North", "1,200", "$45,300.50"],
    ["South", "950", "$38,100.00"],
    ["East", "1,430", "$(2,250.75)"],
]


def drawn(rows=SALES, spans=(), title="Sales by region", encrypt=None) -> bytes:
    out = io.BytesIO()
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.black), *spans]
    options = {"encrypt": pdfencrypt.StandardEncryption(encrypt)} if encrypt else {}
    SimpleDocTemplate(out, pagesize=A4, **options).build(
        [
            Paragraph(PROSE * 2, STYLES["Normal"]),
            Paragraph(title, STYLES["Heading2"]),
            Table(rows, style=style),
            Spacer(1, 12),
            Paragraph(PROSE, STYLES["Normal"]),
        ]
    )
    return out.getvalue()


def long_table(rows=120, lines=True, repeat=1) -> bytes:
    out = io.BytesIO()
    data = [["Invoice", "Customer", "Amount"]]
    data += [
        [f"INV-{i:04}", f"Customer {i}", f"{i * 1000 + 0.5:,.2f}"]
        for i in range(1, rows + 1)
    ]
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.black)] if lines else []
    style.append(("ALIGN", (2, 0), (2, -1), "RIGHT"))
    SimpleDocTemplate(out, pagesize=A4).build(
        [Table(data, repeatRows=repeat, style=style, colWidths=[90, 160, 90])]
    )
    return out.getvalue()


def _statement(c, top=700) -> None:
    c.setFont("Helvetica-Bold", 12)
    c.drawString(72, top + 40, "Consolidated balance sheet")
    c.setFont("Helvetica", 9)
    c.drawCentredString(430, top + 16, "As at 31 March")
    c.drawRightString(340, top, "Note")
    c.drawRightString(420, top, "2026")
    c.drawRightString(500, top, "2025")
    rows = [
        ("Current assets:", "", "", ""),
        ("Cash and cash equivalents", "4", "$ 12,450", "$ 9,870"),
        ("Trade receivables, net of", "", "", ""),
        ("allowance for doubtful accounts", "5", "8,120", "7,340"),
        ("Inventories", "", "3,300", "–"),
        ("Total current assets", "", "23,870", "17,210"),
        ("Non-current assets:", "", "", ""),
        ("Property and equipment . . . . . . . .", "6", "1,04,500", "98,200"),
        ("Accumulated depreciation", "6", "(21,340)", "(18,900)"),
        ("Total assets", "", "107,030", "96,510"),
    ]
    y = top - 18
    for label, note, now, before in rows:
        c.drawString(72, y, label)
        c.drawRightString(340, y, note)
        c.drawRightString(420, y, now)
        c.drawRightString(500, y, before)
        y -= 14


def statement(turn=0) -> bytes:
    """A financial statement: no lines at all, only white space."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    if turn:
        # A wide page printed sideways on an upright sheet.
        width, height = A4
        if turn == 90:
            c.translate(width, 0)
            c.rotate(90)
        else:
            c.translate(0, height)
            c.rotate(270)
        _statement(c, top=landscape(A4)[1] - 120)
    else:
        _statement(c)
        text = c.beginText(72, 480)
        for start in range(0, 280, 70):
            text.textLine((PROSE * 2)[start : start + 70])
        c.drawText(text)
    c.save()
    return out.getvalue()


def reports() -> bytes:
    """Two tables without lines, under headings, each with its own unit."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    y = 760
    for title, unit, rows in (
        (
            "Profit and loss",
            "(\u20ac in thousands)",
            [
                ("", "2025", "2026"),
                ("Revenue", "1,200", "1,450"),
                ("Margin", "33%", "37%"),
                ("Costs", "(800)", "(910)"),
            ],
        ),
        (
            "Staff by city",
            "",
            [
                ("City", "Manager", "Staff"),
                ("Delhi", "Asha Rao", "42"),
                ("Pune", "Vikram Shah", "18"),
                ("Oslo", "Kari Dahl", "7"),
            ],
        ),
    ):
        c.setFont("Helvetica-Bold", 13)
        c.drawString(72, y, title)
        c.setFont("Helvetica", 9)
        if unit:
            y -= 14
            c.drawRightString(400, y, unit)
        for row in rows:
            y -= 14
            c.drawString(72, y, row[0])
            c.drawRightString(290, y, row[1])
            c.drawRightString(400, y, row[2])
        y -= 24
    c.save()
    return out.getvalue()


def two_columns() -> bytes:
    """An article set in two columns: no table."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    c.setFont("Helvetica", 9)
    words = (PROSE * 8).split()
    y = 750
    for i in range(0, 200, 10):
        c.drawString(60, y, " ".join(words[i : i + 8])[:46])
        c.drawString(320, y, " ".join(words[i + 9 : i + 17])[:46])
        y -= 12
    c.save()
    return out.getvalue()


def picture_of(pdf: bytes, page: int = 0, scale: float = 2):
    return pypdfium2.PdfDocument(pdf)[page].render(scale=scale).to_pil().convert("RGB")


def scanned(*pdfs: bytes) -> bytes:
    """Each page as a picture, the way a scanner saves it."""
    pictures = [picture_of(pdf) for pdf in pdfs]
    out = io.BytesIO()
    pictures[0].save(out, "PDF", save_all=True, append_images=pictures[1:])
    return out.getvalue()


def joined(*pdfs: bytes) -> bytes:
    whole = pypdfium2.PdfDocument.new()
    for pdf in pdfs:
        whole.import_pages(pypdfium2.PdfDocument(pdf))
    out = io.BytesIO()
    whole.save(out)
    return out.getvalue()


def written(*pages, header="") -> bytes:
    """Pages of texts at their places: (x, y from the top, text), or with "r" last
    to end at x."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    for number, page in enumerate(pages, 1):
        c.setFont("Helvetica", 9)
        if header:
            c.drawString(60, A4[1] - 25, header)
            c.drawRightString(530, A4[1] - 25, "14 March 2026")
            c.drawCentredString(300, 25, f"Page {number} of {len(pages)}")
        for x, y, text, *right in page:
            draw = c.drawRightString if right else c.drawString
            draw(x, A4[1] - y, text)
        c.showPage()
    c.save()
    return out.getvalue()


def lines_of(texts, x=72, top=80, step=13) -> list[tuple]:
    return [(x, top + i * step, text) for i, text in enumerate(texts)]


def tilted(pdf: bytes, degrees: float) -> bytes:
    """A scan of the page, put crooked or the wrong way round on the glass."""
    picture = pypdfium2.PdfDocument(pdf)[0].render(scale=200 / 72).to_pil()
    picture = picture.convert("RGB").rotate(
        degrees, expand=degrees % 90 == 0, fillcolor="white", resample=3
    )
    out = io.BytesIO()
    picture.save(out, "PDF", resolution=200)
    return out.getvalue()


def with_picture(pdf: bytes) -> bytes:
    """A page of text with a table pasted into it as a picture."""
    from reportlab.lib.utils import ImageReader

    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    for x, y, text in lines_of([PROSE[:90]] * 5):
        c.drawString(x, A4[1] - y, text)
    picture = pypdfium2.PdfDocument(pdf)[0].render(scale=200 / 72).to_pil()
    width, height = picture.size
    picture = picture.crop((0, 0, width, height // 2))
    c.drawImage(ImageReader(picture), 60, 250, 470, 332)
    c.save()
    return out.getvalue()


def watermarked() -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    c.saveState()
    c.translate(60, 560)
    c.rotate(45)
    c.setFont("Helvetica-Bold", 60)
    c.setFillGray(0.85)
    c.drawString(0, 0, "DRAFT COPY")
    c.restoreState()
    c.setFont("Helvetica", 9)
    for i in range(10):
        c.drawString(72, 760 - 18 * i, f"Item {i}" if i else "Item")
        c.drawRightString(300, 760 - 18 * i, f"{i * 37:,}" if i else "Units")
    c.save()
    return out.getvalue()


def typed_form(values: dict[str, str]) -> bytes:
    """A form with fields that were filled in on a computer."""
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    for i, (name, value) in enumerate(values.items()):
        y = 760 - 30 * i
        c.drawString(72, y, name)
        c.acroForm.textfield(
            name=name, x=200, y=y - 5, width=200, height=18, value=value, borderWidth=0
        )
    c.save()
    return out.getvalue()


def recognised() -> bytes:
    """A scan with the letters another program recognised, hidden and misplaced."""
    from reportlab.lib.utils import ImageReader

    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4)
    c.drawImage(ImageReader(picture_of(drawn())), 0, 0, *A4)
    text = c.beginText()
    text.setTextRenderMode(3)
    text.setFont("Helvetica", 9)
    words = pypdfium2.PdfDocument(drawn())[0].get_textpage().get_text_range().split()
    for i, word in enumerate(words):
        text.setTextOrigin(72 + 90 * (i % 4), 730 - 15 * (i // 4))
        text.textOut(word)
    c.drawText(text)
    c.save()
    return out.getvalue()


def ledger(size: float = 8, rows: int = 24, lines: bool = True) -> tuple[bytes, list]:
    """Rows close together, with digits right under each other."""
    pick = random.Random(7)
    data = [
        [
            f"{pick.randint(100000, 999999)}",
            pick.choice(["Copper wire", "Steel bolts", "Paint", "Cable ties"]),
            *(f"{pick.uniform(1000, 99999):,.2f}" for _ in range(3)),
        ]
        for _ in range(rows)
    ]
    out = io.BytesIO()
    table = Table(
        [["Account", "Name", "Opening", "Debit", "Closing"], *data],
        colWidths=[80, 110, 90, 90, 90],
        rowHeights=1.75 * size,
        style=[
            ("FONTSIZE", (0, 0), (-1, -1), size),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            *([("GRID", (0, 0), (-1, -1), 0.5, colors.black)] if lines else []),
        ],
    )
    SimpleDocTemplate(out, pagesize=A4).build([table])
    return out.getvalue(), data


def damaged(pdf: bytes, how: str) -> bytes:
    """The page as a phone or a poor scanner gives it."""
    import cv2
    import numpy as np
    from PIL import Image

    page = pypdfium2.PdfDocument(pdf)[0].render(scale=200 / 72).to_pil()
    image = np.asarray(page.convert("RGB")).copy()
    height, width = image.shape[:2]
    if how == "curled":
        y, x = np.mgrid[:height, :width].astype(np.float32)
        y += 34 * np.sin(x / width * 3.1)
        image = cv2.remap(image, x, y, cv2.INTER_LINEAR, borderValue=(255,) * 3)
    elif how == "speckled":
        speckle = np.random.default_rng(1).normal(15, 32, image.shape)
        image = np.clip(image * 0.85 + speckle, 0, 255).astype(np.uint8)
    elif how == "thin":  # the back of the sheet shows through
        back = cv2.GaussianBlur(image[:, ::-1], (0, 0), 2)
        image = np.clip(image - (255.0 - back) * 0.16, 0, 255).astype(np.uint8)
    elif how == "blurred":
        image = cv2.GaussianBlur(image, (0, 0), 1.7)
    out = io.BytesIO()
    Image.fromarray(image).save(out, "PDF", resolution=200)
    return out.getvalue()
