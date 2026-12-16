"""標準ライブラリのみで .xlsx を読み込む軽量リーダー。

openpyxl 等の外部ライブラリに依存しないため、現場PCへの追加インストールが不要。
- 共有文字列 / インライン文字列 / 数式結果文字列 / 数値 / 真偽値 に対応
- 日付・時刻書式の数値セル（Excelシリアル値）は文字列 YYYY-MM-DD / HH:MM に変換
"""
from __future__ import annotations

import datetime as _dt
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

# 組込み書式IDのうち日付・時刻のもの
_BUILTIN_DATE_FMT = set(range(14, 23)) | set(range(45, 48)) | {27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 50, 51, 52, 53, 54, 55, 56, 57, 58}


def _q(tag: str) -> str:
    return f"{{{_NS_MAIN}}}{tag}"


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref.upper())
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _fmt_number(text: str) -> str:
    try:
        f = float(text)
    except ValueError:
        return text
    if f.is_integer():
        return str(int(f))
    return repr(f)


def _serial_to_str(value: float) -> str:
    base = _dt.datetime(1899, 12, 30)
    if 0 <= value < 1:  # 時刻のみ
        total = round(value * 86400)
        return f"{total // 3600:02d}:{(total % 3600) // 60:02d}"
    dt = base + _dt.timedelta(days=value)
    if abs(value - round(value)) < 1e-9:
        return dt.strftime("%Y-%m-%d")
    dt = base + _dt.timedelta(seconds=round(value * 86400))
    return dt.strftime("%Y-%m-%d %H:%M")


class XlsxBook:
    def __init__(self, path):
        self.path = str(path)
        with zipfile.ZipFile(self.path) as z:
            names = set(z.namelist())
            self._shared = self._load_shared(z, names)
            self._date_styles = self._load_date_styles(z, names)
            self._sheets = self._load_sheet_map(z)
            self._raw = {name: z.read(target) for name, target in self._sheets.items() if target in names}

    # ------------------------------------------------------------------ load
    @staticmethod
    def _load_shared(z, names):
        if "xl/sharedStrings.xml" not in names:
            return []
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        out = []
        for si in root.findall(_q("si")):
            # 本文は si 直下の t、またはリッチテキスト r 内の t。ルビ(rPh)は除外。
            parts = []
            for child in si:
                if child.tag == _q("t"):
                    parts.append(child.text or "")
                elif child.tag == _q("r"):
                    parts.extend(t.text or "" for t in child.findall(_q("t")))
            out.append("".join(parts))
        return out

    @staticmethod
    def _load_date_styles(z, names):
        if "xl/styles.xml" not in names:
            return set()
        root = ET.fromstring(z.read("xl/styles.xml"))
        custom_date = set()
        numfmts = root.find(_q("numFmts"))
        if numfmts is not None:
            for nf in numfmts.findall(_q("numFmt")):
                code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", nf.get("formatCode", "")).lower()
                if re.search(r"[ymdhs]", code):
                    custom_date.add(int(nf.get("numFmtId")))
        result = set()
        xfs = root.find(_q("cellXfs"))
        if xfs is not None:
            for i, xf in enumerate(xfs.findall(_q("xf"))):
                fid = int(xf.get("numFmtId", "0"))
                if fid in _BUILTIN_DATE_FMT or fid in custom_date:
                    result.add(i)
        return result

    @staticmethod
    def _load_sheet_map(z):
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rmap = {r.get("Id"): r.get("Target") for r in rels.findall(f"{{{_NS_PKG_REL}}}Relationship")}
        out = {}
        sheets = wb.find(_q("sheets"))
        for s in sheets.findall(_q("sheet")):
            target = rmap.get(s.get(f"{{{_NS_REL}}}id"), "")
            if target.startswith("/"):
                target = target[1:]
            else:
                target = posixpath.normpath(posixpath.join("xl", target))
            out[s.get("name")] = target
        return out

    # ------------------------------------------------------------------ api
    @property
    def sheet_names(self):
        return list(self._sheets.keys())

    def rows(self, sheet: str | None = None) -> list[list[str]]:
        if sheet is None:
            sheet = self.sheet_names[0]
        if sheet not in self._raw:
            raise KeyError(f"シート「{sheet}」が見つかりません（存在: {', '.join(self.sheet_names)}）")
        root = ET.fromstring(self._raw[sheet])
        data = root.find(_q("sheetData"))
        result: list[list[str]] = []
        if data is None:
            return result
        for row in data.findall(_q("row")):
            rnum = int(row.get("r", len(result) + 1))
            while len(result) < rnum - 1:
                result.append([])
            cells: list[str] = []
            for c in row.findall(_q("c")):
                ref = c.get("r")
                idx = _col_index(ref) if ref else len(cells)
                while len(cells) < idx:
                    cells.append("")
                cells.append(self._cell_value(c))
            result.append(cells)
        return result

    def _cell_value(self, c) -> str:
        t = c.get("t", "n")
        v = c.find(_q("v"))
        if t == "s":
            return self._shared[int(v.text)] if v is not None and v.text else ""
        if t == "inlineStr":
            is_ = c.find(_q("is"))
            return "".join(x.text or "" for x in is_.iter(_q("t"))) if is_ is not None else ""
        if v is None or v.text is None:
            return ""
        if t in ("str", "e"):
            return v.text
        if t == "b":
            return "TRUE" if v.text == "1" else "FALSE"
        if t == "d":
            return v.text[:10]
        style = int(c.get("s", "0"))
        if style in self._date_styles:
            try:
                return _serial_to_str(float(v.text))
            except ValueError:
                return v.text
        return _fmt_number(v.text)

    def records(self, sheet: str | None = None) -> tuple[list[str], list[dict]]:
        rows = [r for r in self.rows(sheet)]
        while rows and not any(x.strip() for x in rows[0]):
            rows.pop(0)
        if not rows:
            return [], []
        header = [h.strip() for h in rows[0]]
        recs = []
        for r in rows[1:]:
            if not any(str(x).strip() for x in r):
                continue
            r = list(r) + [""] * (len(header) - len(r))
            recs.append({h: str(r[i]).strip() for i, h in enumerate(header) if h})
        return header, recs
