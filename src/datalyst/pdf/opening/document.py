import pypdfium2

from datalyst.pdf.opening.refusal import Refused


def open_document(path: str, password: str | None) -> pypdfium2.PdfDocument:
    try:
        document = pypdfium2.PdfDocument(path, password=password or None)
        if document.get_formtype():
            # Without it, what was typed into a form is not shown.
            document.init_forms()
        return document
    except pypdfium2.PdfiumError as e:
        if "password" in str(e).lower():
            raise Refused("wrong password" if password else "password") from e
        raise Refused("damaged") from e


def page_numbers_in_range(
    document: pypdfium2.PdfDocument, first: int | None, last: int | None
) -> range:
    page_count = len(document)
    numbers = range(first or 1, min(last or page_count, page_count) + 1)
    if not numbers:
        raise Refused("no such page")
    return numbers
