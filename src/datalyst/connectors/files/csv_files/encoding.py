import codecs
from pathlib import Path

from datalyst.core.exceptions import ConfigurationError

CHUNK_SIZE = 1024 * 1024
UTF16_MARKS = (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)


def in_utf8(source: Path, scratch: Path, filename: str) -> Path:
    """The file itself, or a copy in UTF-8 when it is in Excel's "Unicode text"
    (UTF-16) or in the older Windows encoding."""
    encoding = _encoding(source, filename)
    if encoding == "utf-8":
        return source
    copy = scratch / "utf8.csv"
    with (
        source.open(encoding=encoding, errors="replace", newline="") as old,
        copy.open("w", encoding="utf-8", newline="") as new,
    ):
        while chunk := old.read(CHUNK_SIZE):
            new.write(chunk)
    return copy


def _encoding(source: Path, filename: str) -> str:
    with source.open("rb") as file:
        start = file.read(CHUNK_SIZE)
    if start.startswith(UTF16_MARKS):
        return "utf-16"
    if _is_utf8(source):
        return "utf-8"
    if b"\x00" in start:
        raise ConfigurationError(
            f"'{filename}' is not a text file. Upload a CSV, Excel or Parquet file."
        )
    return "cp1252"


def _is_utf8(source: Path) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        with source.open("rb") as file:
            while chunk := file.read(CHUNK_SIZE):
                decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    return True
