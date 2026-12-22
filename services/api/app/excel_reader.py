"""Excel records keep worksheet coordinates; never evaluate workbook formulas."""

import io
import re
import zipfile
from dataclasses import dataclass, field

from openpyxl.utils import get_column_letter, range_boundaries

MAX_BYTES = 12 * 1024 * 1024
MAX_CELLS = 1500000


@dataclass
class Sheet:
    name: str
    rows: dict
    error: str = ""
    inherited: dict = field(default_factory=dict)

    def effective(self, i):
        return {**self.inherited.get(i, {}), **self.rows.get(i, {})}


def merged_ranges(book, sheet, legacy):
    if legacy:
        for r1, r2, c1, c2 in sheet.merged_cells:
            yield c1 + 1, r1 + 1, c2, r2
    else:
        # Streaming worksheets omit merge metadata. Read only the range references.
        from defusedxml.ElementTree import iterparse

        with book._archive.open(sheet._worksheet_path) as xml:
            for _, node in iterparse(xml):
                if node.tag.endswith("}mergeCell"):
                    yield range_boundaries(node.attrib["ref"])
                node.clear()


def inherited_labels(rows, ranges):
    inherited = {}
    remaining = MAX_CELLS
    for col, start, end_col, end in ranges:
        if col != end_col or start >= end:
            continue
        letter = get_column_letter(col)
        value = rows.get(start, {}).get(letter)
        if not value:
            continue
        remaining -= end - start
        if remaining < 0:
            raise ValueError("合并范围过大")
        for i in range(start + 1, end + 1):
            if i in rows and letter not in rows[i]:
                inherited.setdefault(i, {})[letter] = value
    return inherited


def display(value, fmt):
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and int(value) == value:
        value = int(value)
        if re.fullmatch("0+", fmt or ""):
            return str(value).zfill(min(len(fmt), 255))
    return str(value).replace("\0", "")


def read_excel(raw, filename):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("文件为空或超过 12 MB")
    sheets = []
    legacy = filename.lower().endswith(".xls")
    if legacy:
        import xlrd

        book = xlrd.open_workbook(file_contents=raw, formatting_info=True, on_demand=True)
        names = book.sheet_names()
    else:
        from openpyxl import load_workbook

        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(e.file_size for e in z.infolist()) > 48 * 1024 * 1024:
                raise ValueError("工作簿解压后过大，请分文件导入")
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        names = [s.title for s in book.worksheets]
    try:
        remaining = MAX_CELLS
        for name in names:
            rows = {}
            try:
                if legacy:
                    sheet = book.sheet_by_name(name)

                    def cells(i, sheet=sheet):
                        for c in sheet.row(i):
                            fmt = book.format_map.get(book.xf_list[c.xf_index or 0].format_key)
                            yield c.value, getattr(fmt, "format_str", "")

                    records = (cells(i) for i in range(sheet.nrows))
                else:
                    sheet = book[name]
                    sheet.reset_dimensions()
                    records = (((c.value, c.number_format) for c in row) for row in sheet.rows)
                for i, record in enumerate(records, 1):
                    values = {}
                    remaining -= 1
                    for j, (v, fmt) in enumerate(record, 1):
                        remaining -= 1
                        if remaining < 0:
                            raise ValueError()
                        text = display(v, fmt)
                        if text.strip():
                            values[get_column_letter(j)] = text
                    if values:
                        rows[i] = values
                    if remaining < 0:
                        raise ValueError()
                inherited = inherited_labels(rows, merged_ranges(book, sheet, legacy))
                sheets.append(Sheet(name, rows, inherited=inherited))
            except Exception:
                sheets.append(Sheet(name, {}, "读取失败或超出单元格限制，请拆分后重试"))
    finally:
        book.release_resources() if legacy else book.close()
    return sheets
