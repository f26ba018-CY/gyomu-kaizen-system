"""GUI 共通部品"""
from __future__ import annotations

import csv
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

# 配色（検証済みカテゴリカル配色のスロット1・2、テキスト色）
C_CURRENT = "#257de0"   # 現行
C_AFTER = "#f47230"     # 改善後
C_TEXT = "#191919"
C_SUB = "#666666"
C_SURFACE = "#ffffff"
C_BG = "#f4f5f7"
C_GRID = "#e6e6e6"
C_OK = "#0a7d1e"
C_NG = "#c62828"
C_DISABLED = "#a8a8a8"   # 無効（灰色）表示

FONT = ("Yu Gothic UI", 10)
FONT_B = ("Yu Gothic UI", 10, "bold")
FONT_TITLE = ("Yu Gothic UI", 15, "bold")
FONT_KPI = ("Yu Gothic UI", 18, "bold")
FONT_SMALL = ("Yu Gothic UI", 9)
FONT_MONO = ("BIZ UDGothic", 10)
SCALE = 1.0   # 画面DPI倍率（96dpi=1.0）。setup_style で設定


def px(v: float) -> int:
    return int(round(v * SCALE))


def setup_style(root: tk.Tk) -> None:
    import tkinter.font as tkfont
    global SCALE
    SCALE = max(1.0, root.winfo_fpixels("1i") / 96.0)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=FONT[0], size=FONT[1])
        except tk.TclError:
            pass
    st = ttk.Style(root)
    if "vista" in st.theme_names():
        st.theme_use("vista")
    elif "clam" in st.theme_names():
        st.theme_use("clam")
    st.configure("Treeview", rowheight=px(22), font=FONT)
    st.configure("Treeview.Heading", font=FONT_B)
    st.configure("TNotebook.Tab", padding=(14, 6), font=FONT_B)
    st.configure("Card.TFrame", background=C_SURFACE, relief="solid", borderwidth=1)
    st.configure("Bg.TFrame", background=C_BG)
    st.configure("Accent.TButton", font=FONT_B, padding=(12, 6))
    st.configure("TButton", padding=(8, 4))


def open_path(p: Path) -> None:
    p = Path(p)
    if not p.exists():
        p.mkdir(parents=True, exist_ok=True)
    if sys.platform.startswith("win"):
        os.startfile(str(p))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


def hours(sec: float) -> str:
    return f"{sec / 3600:,.2f} h"


class KpiTile(tk.Frame):
    def __init__(self, master, label: str):
        super().__init__(master, bg=C_SURFACE, highlightbackground="#d9d9d9", highlightthickness=1, padx=14, pady=8)
        tk.Label(self, text=label, font=FONT_SMALL, fg=C_SUB, bg=C_SURFACE).pack(anchor="w")
        self.value = tk.Label(self, text="－", font=FONT_KPI, fg=C_TEXT, bg=C_SURFACE)
        self.value.pack(anchor="w")
        self.sub = tk.Label(self, text="", font=FONT_SMALL, fg=C_SUB, bg=C_SURFACE)
        self.sub.pack(anchor="w")

    def set(self, value: str, sub: str = "", color: str = C_TEXT):
        self.value.configure(text=value, fg=color)
        self.sub.configure(text=sub)


def scrolled_tree(master, columns, widths, height=10, anchors=None, stretch=None):
    frame = ttk.Frame(master)
    tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
    for i, (c, w) in enumerate(zip(columns, widths)):
        tree.heading(c, text=c)
        anchor = (anchors[i] if anchors else ("w" if w > 90 else "center"))
        tree.column(c, width=px(w), minwidth=px(40), anchor=anchor, stretch=(w > 150) if stretch is None else stretch)
    vs = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    hs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vs.grid(row=0, column=1, sticky="ns")
    hs.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    tree.tag_configure("ok", foreground=C_TEXT)
    tree.tag_configure("ng", foreground=C_NG)
    tree.tag_configure("odd", background="#fafafa")
    return frame, tree


def scrolled_text(master, height=10, mono=False):
    frame = ttk.Frame(master)
    txt = tk.Text(frame, height=height, wrap="none", font=FONT_MONO if mono else FONT, relief="flat",
                  bg=C_SURFACE, padx=8, pady=6)
    vs = ttk.Scrollbar(frame, orient="vertical", command=txt.yview)
    hs = ttk.Scrollbar(frame, orient="horizontal", command=txt.xview)
    txt.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
    txt.grid(row=0, column=0, sticky="nsew")
    vs.grid(row=0, column=1, sticky="ns")
    hs.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    return frame, txt


def set_text(txt: tk.Text, content: str) -> None:
    txt.configure(state="normal")
    txt.delete("1.0", "end")
    txt.insert("1.0", content)
    txt.configure(state="disabled")


def load_csv_preview(path: Path, limit: int = 1000):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return [], []
    return rows[0], rows[1:limit + 1]


class Tooltip:
    """Canvas 上のマーク用ツールチップ。"""

    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.tip = None

    def show(self, x, y, text):
        self.hide()
        self.tip = tw = tk.Toplevel(self.canvas)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x + 14}+{y + 10}")
        tk.Label(tw, text=text, justify="left", bg=C_SURFACE, fg=C_TEXT, font=FONT_SMALL, relief="solid",
                 borderwidth=1, padx=8, pady=4).pack()

    def hide(self, *_):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class OutputPreview(ttk.Frame):
    """成果物プレビュー（CSVは表、それ以外はテキスト）。目視確認に使う。"""

    def __init__(self, master, on_open_folder=None):
        super().__init__(master)
        import tkinter.font as tkfont
        self._font = tkfont.Font(font=FONT)
        self.out_dir: Path | None = None
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Label(bar, text="成果物").pack(side="left")
        self.combo = ttk.Combobox(bar, state="readonly", width=34)
        self.combo.pack(side="left", padx=4)
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.show())
        ttk.Button(bar, text="フォルダを開く", command=lambda: self.out_dir and open_path(self.out_dir)).pack(side="right")
        self.info = ttk.Label(bar, text="", foreground=C_SUB)
        self.info.pack(side="left", padx=8)
        self.holder = ttk.Frame(self)
        self.holder.pack(fill="both", expand=True, pady=(4, 0))

    def set_dir(self, out_dir: Path | None):
        self.out_dir = Path(out_dir) if out_dir else None
        files = []
        if self.out_dir and self.out_dir.exists():
            files = sorted(p.relative_to(self.out_dir).as_posix() for p in self.out_dir.rglob("*") if p.is_file())
        self.combo.configure(values=files)
        if files:
            self.combo.current(0)
        else:
            self.combo.set("")
        self.show()

    def show(self):
        for w in self.holder.winfo_children():
            w.destroy()
        name = self.combo.get()
        if not name or not self.out_dir:
            self.info.configure(text="成果物はまだありません")
            return
        p = self.out_dir / name
        if p.suffix.lower() == ".csv":
            header, rows = load_csv_preview(p)
            widths = []
            for i, h in enumerate(header):
                sample = [h] + [r[i].split("\n")[0] + ("⏎…" if "\n" in r[i] else "") for r in rows[:80] if i < len(r)]
                widths.append(min(460, max(70, max(self._font.measure(x) for x in sample) / SCALE + 24)))
            f, tree = scrolled_tree(self.holder, header, widths, anchors=["w"] * len(header), stretch=False)
            for i, r in enumerate(rows):
                tree.insert("", "end", values=[c.replace("\n", "⏎") for c in r], tags=("odd",) if i % 2 else ())
            f.pack(fill="both", expand=True)
            self.info.configure(text=f"{len(rows)} 行 × {len(header)} 列")
        else:
            f, txt = scrolled_text(self.holder, mono=True)
            f.pack(fill="both", expand=True)
            try:
                set_text(txt, p.read_text(encoding="utf-8-sig"))
            except UnicodeDecodeError:
                set_text(txt, p.read_text(encoding="cp932", errors="replace"))
            self.info.configure(text=f"{p.stat().st_size} バイト")
