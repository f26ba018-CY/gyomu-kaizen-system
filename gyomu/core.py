"""業務処理の共通基盤：入出力コンテキスト、値変換、業務登録。"""
from __future__ import annotations

import csv
import datetime as dt
import math
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from pathlib import Path
from typing import Callable

from .xlsx_reader import XlsxBook

# 出力CSVの文字コード。UTF-8（BOM付き：Excelでそのまま開ける。配布データと同形式）
OUTPUT_ENCODING = "utf-8-sig"


class TaskError(Exception):
    """入力データ不備など、利用者に伝えるべき業務エラー。"""


# ====================================================================== 値変換
def nfkc(s) -> str:
    return unicodedata.normalize("NFKC", str(s if s is not None else "")).strip()


def num(s) -> Decimal:
    """数値文字列 → Decimal（全角数字・桁区切り・単位付き '250部' に対応）。"""
    t = nfkc(s).replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    if not m:
        raise TaskError(f"数値として読めない値です: {s!r}")
    return Decimal(m.group(0))


def to_int(s) -> int:
    return int(num(s))


def fmt(v) -> str:
    """数値を桁区切りなし・不要な小数点なしの文字列にする。"""
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        v = Decimal(repr(v))
    if isinstance(v, Decimal):
        if v == v.to_integral_value():
            return str(int(v))
        return format(v.normalize(), "f")
    return str(v)


def round_half_up(v, digits: int = 1) -> str:
    """四捨五入（銀行丸めではない）して小数第digits位まで表示。"""
    q = Decimal(1).scaleb(-digits)
    return str(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))


def floor_dec(v) -> int:
    return int(math.floor(Decimal(v)))


def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def parse_date(s) -> dt.date:
    t = nfkc(s)
    for pat in (r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", r"^(\d{4})(\d{2})(\d{2})$"):
        m = re.search(pat, t)
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    raise TaskError(f"日付として読めない値です: {s!r}")


def parse_param_date(s, default_year: int | None = None) -> dt.date:
    t = nfkc(s)
    m = re.search(r"^(\d{1,2})[-/月](\d{1,2})日?$", t)
    if m and default_year:
        return dt.date(default_year, int(m.group(1)), int(m.group(2)))
    return parse_date(t)


def ymd(d: dt.date) -> str:
    return d.strftime("%Y-%m-%d")


def parse_minutes(s) -> int:
    """'09:15' / '9:15' / '09:15:00' → 0時からの分。"""
    t = nfkc(s)
    m = re.search(r"(\d{1,2}):(\d{2})", t)
    if not m:
        raise TaskError(f"時刻として読めない値です: {s!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


def next_business_day(d: dt.date) -> dt.date:
    d = d + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def month_end(year: int, month: int) -> dt.date:
    if month == 12:
        return dt.date(year, 12, 31)
    return dt.date(year, month + 1, 1) - dt.timedelta(days=1)


def add_months_end(d: dt.date, months: int) -> dt.date:
    m = d.month - 1 + months
    return month_end(d.year + m // 12, m % 12 + 1)


def join_ids(ids) -> str:
    return ";".join(sorted(ids, key=natural_key))


def natural_key(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", str(s))]


# ====================================================================== 入出力
@dataclass
class OutputInfo:
    path: Path
    header: list[str] | None = None
    rows: int | None = None


class Ctx:
    """1回の業務処理における入出力の窓口。入力は読み取り専用で扱う。"""

    def __init__(self, input_dir: Path, output_dir: Path, params: dict | None = None):
        self.inp = Path(input_dir)
        self.out = Path(output_dir)
        self.params = dict(params or {})
        self.outputs: list[OutputInfo] = []
        self.notes: list[str] = []

    # ---------------- 入力
    def path(self, name: str) -> Path:
        p = self.inp / name
        if not p.exists():
            raise TaskError(f"入力ファイルがありません: {p}")
        return p

    def text(self, name: str) -> str:
        return read_text(self.path(name))

    def csv(self, name: str, delimiter: str | None = None) -> list[dict]:
        return read_csv(self.path(name), delimiter)

    def xlsx(self, name: str, sheet: str) -> list[dict]:
        book = XlsxBook(self.path(name))
        return book.records(sheet)[1]

    # ---------------- 出力
    def write_csv(self, name: str, header: list[str], rows: list[list]) -> None:
        p = self.out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding=OUTPUT_ENCODING, newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            for r in rows:
                w.writerow([fmt(x) for x in r])
        self.outputs.append(OutputInfo(p, list(header), len(rows)))

    def write_text(self, name: str, content: str, encoding: str = "utf-8") -> None:
        p = self.out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding=encoding, newline="") as f:
            f.write(content)
        self.outputs.append(OutputInfo(p))

    def copy_file(self, src: Path, name: str) -> None:
        p = self.out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(Path(src).read_bytes())  # 内容は一切変更しない（バイト単位コピー）
        self.outputs.append(OutputInfo(p))

    def note(self, msg: str) -> None:
        self.notes.append(msg)


def read_text(p: Path) -> str:
    raw = Path(p).read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise TaskError(f"文字コードを判別できません: {p}")


def read_csv(p: Path, delimiter: str | None = None) -> list[dict]:
    text = read_text(p)
    if delimiter is None:
        delimiter = "\t" if str(p).lower().endswith(".tsv") else ","
    reader = csv.reader(text.splitlines(), delimiter=delimiter)
    rows = [r for r in reader]
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    out = []
    for r in rows[1:]:
        r = r + [""] * (len(header) - len(r))
        out.append({h: r[i].strip() for i, h in enumerate(header) if h})
    return out


def require(rows: list[dict], cols: list[str], source: str) -> None:
    if not rows:
        return
    missing = [c for c in cols if c not in rows[0]]
    if missing:
        raise TaskError(f"{source} に必要な列がありません: {', '.join(missing)}")


# ====================================================================== 登録
@dataclass
class TaskDef:
    task_id: str
    func: Callable[[Ctx], None]
    params: dict = field(default_factory=dict)  # 基準日など、画面から変更できる条件


REGISTRY: dict[str, TaskDef] = {}


def task(task_id: str, **params):
    def deco(func):
        REGISTRY[task_id] = TaskDef(task_id, func, params)
        return func

    return deco


def group_sum(rows, keys, value_fn=None):
    """keys で集計し {key: [件数, 合計]} を返す（挿入順を維持）。"""
    acc: dict = {}
    for r in rows:
        k = tuple(r[x] for x in keys) if isinstance(keys, (list, tuple)) else r[keys]
        a = acc.setdefault(k, [0, Decimal(0)])
        a[0] += 1
        if value_fn is not None:
            a[1] += value_fn(r)
    return acc
