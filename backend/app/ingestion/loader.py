"""Safe CSV loading: encoding, delimiter and header detection, malformed-row handling.

Uploaded content is only ever *parsed as data* by pandas. Nothing in it is evaluated.
"""
from __future__ import annotations

import codecs
import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.core.config import Settings
from app.core.errors import UploadError

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".txt"}
CANDIDATE_DELIMITERS = [",", ";", "\t", "|"]
SNIFF_BYTES = 256 * 1024
_NUM = re.compile(r"^\s*[-+]?(\d+[.,]?\d*|\.\d+)([eE][-+]?\d+)?\s*$")


@dataclass
class LoadReport:
    filename: str
    size_bytes: int
    encoding: str = "utf-8"
    delimiter: str = ","
    has_header: bool = True
    header_note: str = ""
    bad_lines: int = 0
    bad_line_examples: list[str] = field(default_factory=list)
    truncated: bool = False
    max_rows: int = 0
    renamed_columns: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def detect_encoding(sample: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    if b"\x00" in sample and not (sample.startswith(codecs.BOM_UTF16_LE) or sample.startswith(codecs.BOM_UTF16_BE)):
        raise UploadError(
            "This does not look like a text file",
            "The file contains binary (NUL) bytes, so it is probably not a CSV (it may be an Excel, zip or image file).",
            "Export the data as CSV (UTF-8) and upload again.",
        )
    if sample.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", warnings
    if sample.startswith(codecs.BOM_UTF16_LE) or sample.startswith(codecs.BOM_UTF16_BE):
        return "utf-16", warnings
    try:
        codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
        return "utf-8", warnings
    except UnicodeDecodeError:
        pass
    try:
        sample.decode("cp1252")
        warnings.append("The file is not valid UTF-8; it was read as Windows-1252. Accented characters may differ from the source.")
        return "cp1252", warnings
    except UnicodeDecodeError:
        warnings.append("The file encoding could not be determined; it was read as Latin-1.")
        return "latin-1", warnings


def detect_delimiter(text: str) -> str:
    lines = [ln for ln in text.splitlines()[:60] if ln.strip()]
    if not lines:
        return ","
    best, best_score = ",", 0.0
    for d in CANDIDATE_DELIMITERS:
        counts = [ln.count(d) for ln in lines]
        mode = max(set(counts), key=counts.count)
        if mode == 0:
            continue
        score = (counts.count(mode) / len(counts)) * (1 + min(mode, 20) / 20)
        if score > best_score:
            best, best_score = d, score
    return best


def _is_num(v: str) -> bool:
    return bool(_NUM.match(v))


def detect_header(rows: list[list[str]]) -> tuple[bool, str]:
    if len(rows) < 2:
        return True, ""
    first, rest = rows[0], rows[1:6]
    numeric_first = sum(_is_num(c) for c in first if c.strip())
    nonblank = sum(1 for c in first if c.strip())
    if nonblank == 0:
        return False, "The first row is empty."
    if numeric_first / nonblank >= 0.5:
        # first row looks like data: header absent if the same columns are numeric below too
        match = sum(1 for j, c in enumerate(first) if _is_num(c) and all(j < len(r) and _is_num(r[j]) for r in rest))
        if match >= 1:
            return False, "The first row looks like data (numeric values), so no header row was assumed."
    return True, ""


def _dedupe_names(cols: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for c in cols:
        if c in seen:
            seen[c] += 1
            out.append(f"{c}.{seen[c]}")
        else:
            seen[c] = 0
            out.append(c)
    return out


def load_csv(path: Path, filename: str, settings: Settings) -> tuple[pd.DataFrame, LoadReport]:
    size = path.stat().st_size
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise UploadError(
            f"Unsupported file type '{ext or 'none'}'",
            "Only CSV, TSV and TXT delimited files are supported right now.",
            "Export your data as CSV and upload again (Excel, Parquet and SQL support are planned extension points).",
        )
    if size == 0:
        raise UploadError("The file is empty", "The uploaded file has 0 bytes.", "Check that the export finished and try again.")
    report = LoadReport(filename=filename, size_bytes=size, max_rows=settings.max_rows)

    with open(path, "rb") as fh:
        head = fh.read(SNIFF_BYTES)
    encoding, warns = detect_encoding(head)
    report.encoding = encoding
    report.warnings.extend(warns)
    text = head.decode(encoding, errors="replace")
    if not text.strip():
        raise UploadError("The file contains no data", "It only contains whitespace.", "Check the export and try again.")

    delim = detect_delimiter(text)
    report.delimiter = delim
    sample_rows = list(csv.reader(io.StringIO("\n".join(text.splitlines()[:8])), delimiter=delim))
    has_header, note = detect_header(sample_rows)
    report.has_header, report.header_note = has_header, note
    if not has_header:
        report.warnings.append(note + " Columns were named col_1, col_2, …")

    kwargs: dict[str, Any] = dict(
        sep=delim, encoding=encoding, header=0 if has_header else None,
        nrows=settings.max_rows + 1, low_memory=False,
    )
    bad: list[str] = []

    def on_bad(line: list[str]):
        bad.append(delim.join(line)[:120])
        return None

    try:
        try:
            df = pd.read_csv(path, **kwargs)
        except UnicodeDecodeError:
            kwargs["encoding"] = "latin-1"
            report.encoding = "latin-1"
            report.warnings.append("Invalid characters were found later in the file; it was re-read as Latin-1.")
            df = pd.read_csv(path, **kwargs)
        except pd.errors.ParserError:
            kwargs.pop("low_memory", None)
            df = pd.read_csv(path, engine="python", on_bad_lines=on_bad, **kwargs)
            report.bad_lines = len(bad)
            report.bad_line_examples = bad[:5]
            report.warnings.append(f"{len(bad)} malformed row(s) with an unexpected number of fields were skipped.")
    except pd.errors.EmptyDataError:
        raise UploadError("The file contains no data", "No rows or columns could be read.", "Check that the file has a header and at least one data row.")
    except (pd.errors.ParserError, ValueError, csv.Error) as exc:
        raise UploadError("The CSV could not be parsed", f"{type(exc).__name__}: {str(exc)[:300]}",
                          "Check for unbalanced quotes or an inconsistent number of fields per row.")

    if not has_header:
        df.columns = [f"col_{i + 1}" for i in range(df.shape[1])]
    if df.shape[1] == 0 or df.shape[0] == 0:
        raise UploadError("The dataset has no data rows", "A header was found but there are no data rows after it.", "Check that the export contains records.")
    if df.shape[1] > settings.max_columns:
        raise UploadError(f"Too many columns ({df.shape[1]})", f"The limit is {settings.max_columns} columns.", "Select a subset of columns before uploading.")
    if len(df) > settings.max_rows:
        df = df.iloc[: settings.max_rows].copy()
        report.truncated = True
        report.warnings.append(f"The file has more than {settings.max_rows:,} rows; only the first {settings.max_rows:,} were loaded.")

    new_cols, renamed = [], {}
    for i, c in enumerate(df.columns):
        name = str(c).strip()
        if not name:
            name = f"unnamed_{i + 1}"
        if name.lower().startswith("unnamed:"):
            name = "unnamed_" + name.split(":")[-1].strip()
        if name != str(c):
            renamed[str(c)] = name
        new_cols.append(name)
    df.columns = _dedupe_names(new_cols)
    report.renamed_columns = renamed
    if renamed:
        report.warnings.append(f"{len(renamed)} column name(s) were blank or padded and were normalised.")
    if df.shape[1] == 1:
        report.warnings.append("The dataset has a single column. Relationship, correlation and anomaly analyses need at least two usable columns and will be skipped.")
    df.index = pd.RangeIndex(len(df))
    return df, report
