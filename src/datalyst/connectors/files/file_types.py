CSV_SUFFIXES = frozenset({".csv", ".tsv", ".txt"})
EXCEL_SUFFIXES = frozenset({".xlsx", ".xlsm"})
PARQUET_SUFFIXES = frozenset({".parquet", ".parq", ".pq"})
# Tables read from a PDF, once a person has checked them.
CHECKED_SUFFIX = ".pdf.json"


def supported_suffixes() -> frozenset[str]:
    return CSV_SUFFIXES | EXCEL_SUFFIXES | PARQUET_SUFFIXES
