"""業務手順.md を読み、完了条件（成果物ファイルと CSV 列）を取り出して検証する。"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import read_text


@dataclass
class OutputSpec:
    name: str
    columns: list[str] | None = None   # CSV の場合の列定義


@dataclass
class Procedure:
    text: str = ""
    outputs: list[OutputSpec] = field(default_factory=list)


def load_procedure(folder: Path) -> Procedure:
    p = Path(folder) / "業務手順.md"
    if not p.exists():
        return Procedure()
    text = read_text(p)
    outputs = []
    m = re.search(r"##\s*完了条件(.*?)(?:\n##\s|\Z)", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            mm = re.match(r"\s*-\s*`([^`]+)`(?:（CSV列：(.*?)）)?", line)
            if mm:
                cols = [c.strip() for c in mm.group(2).split("/")] if mm.group(2) else None
                outputs.append(OutputSpec(mm.group(1), cols))
    return Procedure(text, outputs)


def verify(out_dir: Path, proc: Procedure, produced: list) -> tuple[bool, list[str]]:
    """成果物の存在・CSVヘッダーを手順書と照合する。戻り値：(合否, メッセージ)"""
    msgs: list[str] = []
    ok = True
    for spec in proc.outputs:
        p = out_dir / spec.name
        if not p.exists():
            if spec.columns is None:      # 入力データ依存のファイル名（例：N001.html）は警告に留める
                msgs.append(f"警告: 手順書記載のファイルが未作成 {spec.name}")
                continue
            ok = False
            msgs.append(f"NG: 成果物がありません {spec.name}")
            continue
        if spec.columns is not None:
            with open(p, encoding="utf-8-sig", newline="") as f:
                header = next(csv.reader(f), [])
            if header != spec.columns:
                ok = False
                msgs.append(f"NG: {spec.name} の列が手順書と不一致 {header} ≠ {spec.columns}")
    for o in produced:
        if not Path(o.path).exists() or Path(o.path).stat().st_size == 0:
            ok = False
            msgs.append(f"NG: 空またはない成果物 {Path(o.path).name}")
    if not produced:
        ok = False
        msgs.append("NG: 成果物が1つも作成されていません")
    return ok, msgs
