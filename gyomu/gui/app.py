"""アプリ本体：計測者バー＋ダッシュボード＋業務タブ（15業務×4タブ）"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox

from ..runner import load_task_list, MeasureStore, LIST_CSV, REQUIRED_PEOPLE
from .dashboard import Dashboard
from .task_tab import TaskTab
from .widgets import setup_style, px, C_SUB, C_DISABLED, FONT_B, FONT_SMALL

GROUP_SIZE = 15


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.metas = load_task_list()
        self.store = MeasureStore()
        self.task_params: dict[str, dict] = {}     # 業務ごとの条件（基準日など）の変更値
        self.task_inputs: dict[str, Path] = {}     # 業務ごとの入力フォルダ（既定以外を指定した場合）
        self.active = None                         # 計測中の画面（同時に2つの計測をさせない）
        self.measure_mode = tk.BooleanVar(value=False)   # 計測モード（OFF の間は計測関連の操作を無効化）

        root.title("業務改善 一括処理システム")
        setup_style(root)
        root.geometry(f"{px(1360)}x{px(860)}")
        root.minsize(px(1000), px(640))
        try:
            root.state("zoomed")      # Windows では最大化して起動
        except tk.TclError:
            pass

        bar = ttk.Frame(root, padding=(10, 6, 10, 0))
        bar.pack(fill="x")
        self.person_lbl = tk.Label(bar, text="計測者", font=FONT_B)
        self.person_lbl.pack(side="left")
        self.person_var = tk.StringVar()
        self.person_entry = ttk.Entry(bar, textvariable=self.person_var, width=18)
        self.person_entry.pack(side="left", padx=6)
        self.person_note = tk.Label(bar, text=f"※ 計測は1業務につき{REQUIRED_PEOPLE}回、チームメンバーを入れ替えて全て別の人が行います"
                                              "（同じ人の記録は最新の1件のみ採用）。", font=FONT_SMALL, fg=C_SUB)
        self.person_note.pack(side="left")

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self.dashboard = Dashboard(self.nb, self)
        self.nb.add(self.dashboard, text="ダッシュボード")
        self.tabs: list[TaskTab] = []
        for i in range(0, len(self.metas), GROUP_SIZE):
            group = self.metas[i:i + GROUP_SIZE]
            tab = TaskTab(self.nb, self, group)
            self.nb.add(tab, text=f"業務 {group[0].task_id}〜{group[-1].task_id}")
            self.tabs.append(tab)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.apply_mode()

    def person(self) -> str:
        return self.person_var.get().strip()

    def set_active(self, screen) -> None:
        """計測中の画面を設定し（None で解除）、全画面の有効／無効を更新する。"""
        self.active = screen
        self.apply_mode()

    def apply_mode(self) -> None:
        """計測モードの ON/OFF と計測中かどうかを、全画面のウィジェットに反映する。"""
        mode = self.measure_mode.get()
        self.person_entry.state(["!disabled"] if (mode and self.active is None) else ["disabled"])
        self.person_lbl.configure(fg="#191919" if mode else C_DISABLED)
        self.person_note.configure(fg=C_SUB if mode else C_DISABLED)
        self.dashboard._update_states()
        for t in self.tabs:
            t._update_states()

    def refresh_all(self):
        self.dashboard.refresh()
        for t in self.tabs:
            t.refresh()

    def show_task(self, task_id: str):
        for t in self.tabs:
            if task_id in t.by_id:
                self.nb.select(t)
                t.select(task_id)
                return

    def on_close(self):
        if self.active is not None:
            if not messagebox.askyesno("終了", "計測中です。記録せずに終了しますか？"):
                return
        self.store.save()
        self.root.destroy()


def launch():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # 高DPI環境で文字がぼやけないようにする
    except Exception:
        pass
    root = tk.Tk()
    if not LIST_CSV.exists():
        messagebox.showerror("起動エラー", f"{LIST_CSV} が見つかりません。")
        root.destroy()
        return
    App(root)
    root.mainloop()
