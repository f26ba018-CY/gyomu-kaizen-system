"""ダッシュボード（メイン画面）：60業務の一括処理と、最初に読む.md に沿った一括計測"""
from __future__ import annotations

import math
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from ..runner import (MeasureSession, run_task, summarize, export_results, OUT_ROOT, DATA_DIR, RESULT_CSV,
                      REQUIRED_PEOPLE, ST_DONE, ST_FAIL)
from .widgets import (KpiTile, OutputPreview, scrolled_tree, scrolled_text, open_path, hours, Tooltip, px,
                      C_CURRENT, C_AFTER, C_TEXT, C_SUB, C_DISABLED, C_SURFACE, C_GRID, C_OK, C_NG, FONT_B, FONT_TITLE, FONT_SMALL)

COLS = ("業務ID", "部署", "業務名", "月間回数", "現行秒/回", "計測1", "計測2", "計測3", "改善後秒/回", "成果物確認",
        "月間削減h", "今回の計測")
WIDTHS = (56, 96, 230, 62, 66, 64, 64, 64, 80, 76, 70, 90)

STEPS = ("手順：① 計測開始（成果物を初期化してからストップウォッチ開始） → ② 入力フォルダ（業務データ）を選んで一括実行 → "
         "③ 一覧で業務を選び、成果物を目視確認して OK／NG → ④ 全業務の判定後に「計測終了・記録」")


class Dashboard(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=10)
        self.app = app
        self.q: queue.Queue = queue.Queue()
        self.session: MeasureSession | None = None
        self.busy = False
        self._build()
        self.refresh()
        self._update_states()

    # ------------------------------------------------------------------ UI
    def _build(self):
        head = ttk.Frame(self)
        head.pack(fill="x")
        tk.Label(head, text="業務改善ダッシュボード", font=FONT_TITLE, fg=C_TEXT).pack(side="left")
        tk.Label(head, text=f"  計測は最初に読む.md の計測方法に準拠：入力選択〜実行〜結果確認までを、別々の{REQUIRED_PEOPLE}名が計測し中央値を採用",
                 font=FONT_SMALL, fg=C_SUB).pack(side="left", pady=(6, 0))

        kpi = ttk.Frame(self)
        kpi.pack(fill="x", pady=(8, 6))
        self.k_done = KpiTile(kpi, "確認済の業務（3名計測・成果物確認済）")
        self.k_cur = KpiTile(kpi, "現行 月間作業時間")
        self.k_after = KpiTile(kpi, "改善後 月間作業時間")
        self.k_red = KpiTile(kpi, "月間削減時間（確認済のみ）")
        for i, k in enumerate((self.k_done, self.k_cur, self.k_after, self.k_red)):
            k.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            kpi.columnconfigure(i, weight=1)

        # ---- 共通：対象と進捗
        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="対象").pack(side="left")
        self.scope = tk.StringVar(value="all")
        self.rb_all = ttk.Radiobutton(top, text="全60業務", value="all", variable=self.scope)
        self.rb_all.pack(side="left", padx=(4, 0))
        self.rb_sel = ttk.Radiobutton(top, text="一覧で選択した業務", value="sel", variable=self.scope)
        self.rb_sel.pack(side="left", padx=(4, 12))
        self.pbar = ttk.Progressbar(top, maximum=60)
        self.pbar.pack(side="left", fill="x", expand=True)
        self.status = ttk.Label(top, text="待機中", width=54)
        self.status.pack(side="left", padx=(8, 0))

        ops = ttk.Frame(self)
        ops.pack(fill="x", pady=(0, 6))
        # ---- 業務処理の実行（計測しない）
        ex = ttk.LabelFrame(ops, text="業務処理の実行", padding=8)
        ex.pack(side="left", fill="y")
        er = ttk.Frame(ex)
        er.pack(fill="x")
        self.btn_exec = ttk.Button(er, text="▶ 一括実行", style="Accent.TButton", command=self.exec_batch)
        self.btn_exec.pack(side="left")
        ttk.Button(er, text="成果物フォルダ", command=lambda: open_path(OUT_ROOT)).pack(side="left", padx=6)
        ttk.Button(er, text="業務改善結果.csv を出力", command=self.export).pack(side="left")
        tk.Label(ex, text="対象業務を処理して成果物を作成します（時間は記録しません）。", font=FONT_SMALL, fg=C_SUB,
                 anchor="w").pack(fill="x", pady=(6, 0))

        ttk.Separator(ops, orient="vertical").pack(side="left", fill="y", padx=10)

        # ---- 計測（計測モードのときだけ操作できる）
        ms = ttk.LabelFrame(ops, text="計測", padding=8)
        ms.pack(side="left", fill="both", expand=True)
        mr = ttk.Frame(ms)
        mr.pack(fill="x")
        self.chk_mode = ttk.Checkbutton(mr, text="計測モード", variable=self.app.measure_mode,
                                        command=self.app.apply_mode)
        self.chk_mode.pack(side="left", padx=(0, 12))
        ttk.Separator(mr, orient="vertical").pack(side="left", fill="y", padx=(0, 12))
        self.btn_start = ttk.Button(mr, text="① 計測開始", style="Accent.TButton", command=self.start_measure)
        self.btn_start.pack(side="left")
        self.btn_run = ttk.Button(mr, text="② 入力フォルダを選んで一括実行", command=self.run_batch)
        self.btn_run.pack(side="left", padx=6)
        self.btn_finish = ttk.Button(mr, text="④ 計測終了・記録", style="Accent.TButton", command=self.finish_measure)
        self.btn_finish.pack(side="left")
        self.btn_cancel = ttk.Button(mr, text="中止", command=self.cancel_measure)
        self.btn_cancel.pack(side="left", padx=6)
        self.timer = tk.Label(mr, text="", font=FONT_B, fg=C_TEXT)
        self.timer.pack(side="left", padx=8)
        self.steps_lbl = tk.Label(ms, text=STEPS, font=FONT_SMALL, fg=C_SUB, anchor="w", justify="left")
        self.steps_lbl.pack(fill="x", pady=(6, 0))

        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.PanedWindow(body, orient="vertical")
        tf, self.tree = scrolled_tree(left, COLS, WIDTHS, height=10)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", self._open_task)
        left.add(tf, weight=3)

        lower = ttk.Notebook(left)
        conf = ttk.Frame(lower, padding=4)
        cbar = ttk.Frame(conf)
        cbar.pack(fill="x")
        self.conf_title = tk.Label(cbar, text="一覧で業務を選ぶと成果物を表示します", font=FONT_B, fg=C_TEXT)
        self.conf_title.pack(side="left")
        self.btn_ng = ttk.Button(cbar, text="✖ NG（不足・誤りあり）", command=lambda: self.judge(False))
        self.btn_ng.pack(side="right")
        self.btn_ok = ttk.Button(cbar, text="✔ OK（成果物を確認した）", style="Accent.TButton",
                                 command=lambda: self.judge(True))
        self.btn_ok.pack(side="right", padx=6)
        self.note_var = tk.StringVar()
        self.note_entry = ttk.Entry(cbar, textvariable=self.note_var, width=28)
        self.note_entry.pack(side="right")
        self.note_lbl = ttk.Label(cbar, text="備考")
        self.note_lbl.pack(side="right", padx=(8, 2))
        ttk.Separator(cbar, orient="vertical").pack(side="right", fill="y", padx=8)
        self.auto_lbl = tk.Label(conf, text="", font=FONT_SMALL, fg=C_SUB, anchor="w", justify="left")
        self.auto_lbl.pack(fill="x")
        self.preview = OutputPreview(conf)
        self.preview.pack(fill="both", expand=True)
        lower.add(conf, text="成果物の目視確認")
        logf = ttk.Frame(lower, padding=4)
        lf, self.log = scrolled_text(logf, height=6, mono=True)
        lf.pack(fill="both", expand=True)
        lower.add(logf, text="ログ")
        left.add(lower, weight=2)
        body.add(left, weight=3)

        right = ttk.Frame(body, padding=(8, 0, 0, 0))
        tk.Label(right, text="部署別 月間作業時間（h）", font=FONT_B, fg=C_TEXT).pack(anchor="w")
        leg = ttk.Frame(right)
        leg.pack(anchor="w", pady=(2, 4))
        for color, label in ((C_CURRENT, "現行"), (C_AFTER, "改善後（確認済の業務のみ反映）")):
            sw = tk.Canvas(leg, width=px(12), height=px(12), highlightthickness=0)
            sw.create_rectangle(0, 0, px(12), px(12), fill=color, outline="")
            sw.pack(side="left")
            tk.Label(leg, text=label, font=FONT_SMALL, fg=C_TEXT).pack(side="left", padx=(3, 12))
        self.chart = tk.Canvas(right, bg=C_SURFACE, highlightthickness=1, highlightbackground="#d9d9d9")
        self.chart.pack(fill="both", expand=True)
        self.chart.bind("<Configure>", lambda e: self.draw_chart())
        self.tip = Tooltip(self.chart)
        body.add(right, weight=1)
        self._body = body
        self._sash_done = False
        body.bind("<Configure>", self._init_sash, add="+")

    def _init_sash(self, e):
        if not self._sash_done and e.width > 200:
            self._sash_done = True
            self._body.sashpos(0, int(e.width * 0.70))

    # ------------------------------------------------------------------ 表示
    def refresh(self):
        app = self.app
        sel = self.tree.selection()
        focus = self.tree.focus()
        self.tree.delete(*self.tree.get_children())
        done = fail = 0
        cur = after = red = 0.0
        for m in app.metas:
            s = summarize(m, app.store)
            smp = [f"{r['seconds']:.1f}" for r in s.used] + [""] * 3
            if s.status == ST_DONE:
                done += 1
            elif s.status == ST_FAIL:
                fail += 1
            cur += m.cur_month_sec
            after += s.after_sec * m.monthly if s.status == ST_DONE else m.cur_month_sec
            red += s.reduction
            st = s.status if (s.status != "未確認" or not s.used) else f"未確認({s.people}/{REQUIRED_PEOPLE})"
            tag = {"確認済": "ok", "不合格": "ng"}.get(s.status, "")
            self.tree.insert("", "end", iid=m.task_id, tags=(tag,), values=(
                m.task_id, m.dept, m.name, m.monthly, f"{m.cur_sec:g}", *smp[:3],
                "" if s.after_sec is None else f"{s.after_sec:.1f}", st,
                f"{s.reduction / 3600:.2f}" if s.status == ST_DONE else "", self._session_state(m.task_id)))
        keep = [i for i in sel if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
        if focus and self.tree.exists(focus):
            self.tree.focus(focus)
        total = len(app.metas)
        self.k_done.set(f"{done} / {total}", f"不合格 {fail} 件・未確認 {total - done - fail} 件",
                        C_OK if done == total else C_TEXT)
        self.k_cur.set(hours(cur), f"{cur:,.0f} 秒 / 月")
        self.k_after.set(hours(after), f"{after:,.0f} 秒 / 月（確認済以外は現行値）")
        rate = red / cur * 100 if cur else 0
        self.k_red.set(hours(red), f"削減率 {rate:.2f}%（{red:,.0f} 秒 / 月）", C_OK if red > 0 else C_TEXT)
        self.draw_chart()

    def _session_state(self, tid):
        s = self.session
        if not s or tid not in s.by_id:
            return ""
        if tid in s.judgement:
            return "目視OK" if s.judgement[tid] else "目視NG"
        if tid in s.runs:
            return "要確認" if s.runs[tid].ok else "要確認(自動NG)"
        return "対象"

    def _update_row_state(self, tid):
        if self.tree.exists(tid):
            self.tree.set(tid, "今回の計測", self._session_state(tid))

    def draw_chart(self):
        c = self.chart
        c.delete("all")
        depts: dict[str, list[float]] = {}
        for m in self.app.metas:
            s = summarize(m, self.app.store)
            d = depts.setdefault(m.dept, [0.0, 0.0])
            d[0] += m.cur_month_sec / 3600
            d[1] += (s.after_sec * m.monthly if s.status == ST_DONE else m.cur_month_sec) / 3600
        if not depts:
            return
        fnt = tkfont.Font(font=FONT_SMALL)
        w, h = max(c.winfo_width(), 200), max(c.winfo_height(), 200)
        left = max(fnt.measure(d) for d in depts) + px(16)
        right, top, bottom = fnt.measure("000.00") + px(12), px(10), fnt.metrics("linespace") + px(10)
        vmax = max(v[0] for v in depts.values()) or 1
        plot_w = max(w - left - right, 50)
        band = (h - top - bottom) / len(depts)
        bar_h = min(px(16), (band - px(12)) / 2)
        step = _nice_step(vmax)
        x_val = 0.0
        while x_val <= vmax + 1e-9:
            x = left + plot_w * x_val / vmax
            c.create_line(x, top, x, h - bottom, fill=C_GRID)
            c.create_text(x, h - bottom + px(12), text=f"{x_val:g}", fill=C_SUB, font=FONT_SMALL)
            x_val += step
        for i, (dept, (cv, av)) in enumerate(depts.items()):
            y0 = top + band * i + (band - bar_h * 2 - px(2)) / 2
            c.create_text(left - px(8), y0 + bar_h + 1, text=dept, anchor="e", fill=C_TEXT, font=FONT_SMALL)
            for j, (val, color, label) in enumerate(((cv, C_CURRENT, "現行"), (av, C_AFTER, "改善後"))):
                yy = y0 + j * (bar_h + px(2))
                x1 = left + max(plot_w * val / vmax, px(2) if val > 0 else 0)
                c.create_rectangle(left, yy, x1, yy + bar_h, fill=color, outline="")
                c.create_text(x1 + px(4), yy + bar_h / 2, text=f"{val:,.2f}", anchor="w", fill=C_TEXT, font=FONT_SMALL)
                hit = c.create_rectangle(left, yy - 1, w - right, yy + bar_h + 1, outline="", fill="")
                text = f"{dept}\n{label}: {val:,.3f} h / 月"
                c.tag_bind(hit, "<Enter>", lambda e, t=text: self.tip.show(e.x_root, e.y_root, t))
                c.tag_bind(hit, "<Leave>", self.tip.hide)
        c.create_line(left, top, left, h - bottom, fill=C_SUB)

    # ------------------------------------------------------------------ 有効／無効の制御
    def _update_states(self):
        """計測モードと進行状況から、各ウィジェットの有効／無効を決める。
        計測モードOFF：計測側のウィジェットはすべて灰色（操作不可）。
        計測中・処理中：実行側のウィジェットは操作不可（成果物の上書きを防ぐ）。"""
        mode = self.app.measure_mode.get()
        s = self.session
        other = self.app.active is not None and self.app.active is not self
        idle = s is None and not self.busy and not other

        def st(w, on):
            w.state(["!disabled"] if on else ["disabled"])

        # 業務処理の実行
        st(self.btn_exec, idle)
        st(self.rb_all, idle)
        st(self.rb_sel, idle)
        # 計測
        st(self.chk_mode, s is None and not self.busy and not other)
        st(self.btn_start, mode and idle)
        st(self.btn_run, mode and s is not None and not self.busy)
        st(self.btn_finish, mode and s is not None and not self.busy and bool(s.runs) and not s.pending())
        st(self.btn_cancel, mode and s is not None and not self.busy)
        tid = self.tree.focus()
        can_judge = bool(mode and s is not None and not self.busy and tid in s.runs)
        for w in (self.btn_ok, self.btn_ng, self.note_entry, self.note_lbl):
            st(w, can_judge)
        self.timer.configure(fg=C_TEXT if mode else C_DISABLED)
        self.steps_lbl.configure(fg=C_SUB if mode else C_DISABLED)

    def _targets(self):
        if self.scope.get() == "sel":
            ids = set(self.tree.selection())
            return [m for m in self.app.metas if m.task_id in ids]
        return list(self.app.metas)

    # ------------------------------------------------------------------ 業務処理の実行（計測しない）
    def exec_batch(self):
        if self.session is not None or self.busy or self.app.active is not None:
            return
        metas = self._targets()
        if not metas:
            messagebox.showinfo("一括実行", "一覧で対象の業務を選択してください。")
            return
        inputs = {m.task_id: self.app.task_inputs.get(m.task_id) for m in metas}
        self._log(f"=== 一括実行：{len(metas)}業務（計測は記録しません） ===")
        self._launch(metas, inputs, lambda m, inp, prm: run_task(m, inp, prm))

    # ------------------------------------------------------------------ 計測
    def start_measure(self):
        if not self.app.measure_mode.get() or self.app.active is not None:
            return
        person = self.app.person()
        if not person:
            messagebox.showwarning("計測者", "画面上部の「計測者」に、計測する人の名前を入力してください。")
            return
        metas = self._targets()
        if not metas:
            messagebox.showinfo("計測", "一覧で対象の業務を選択してください。")
            return
        dup = [m.task_id for m in metas if person in self.app.store.persons(m.task_id)]
        if dup and not messagebox.askyesno(
                "計測者の重複", f"{person} さんは次の業務を計測済みです。\n{', '.join(dup[:20])}{' …' if len(dup) > 20 else ''}\n\n"
                                f"3回の計測は全て別の人が行うルールのため、同じ人の記録は最新の1件だけを採用します。\n"
                                f"今回の記録で置き換えますか？"):
            return
        self.session = MeasureSession(metas, person, "一括")
        self.session.prepare()                 # 成果物を削除して初期状態へ（計測外）
        self.session.start()                   # ---- ここから計測
        self.app.set_active(self)
        self.pbar.configure(maximum=len(metas), value=0)
        self._log(f"=== 計測開始：{person} / {len(metas)}業務（成果物を初期化済み） ===")
        self.status.configure(text="② 入力フォルダを選んで一括実行してください")
        self.refresh()
        self._tick()

    def _tick(self):
        if self.session and self.session.started and self.session.t_end is None:
            self.timer.configure(text=f"⏱ {self.session.elapsed():7.1f} 秒")
            self.after(200, self._tick)

    def run_batch(self, root: str | None = None):
        s = self.session
        if not s or self.busy:
            return
        if root is None:
            root = filedialog.askdirectory(title="入力フォルダ（各業務フォルダが入った「業務データ」）を選択",
                                           initialdir=str(DATA_DIR), mustexist=True)
        if not root:
            return
        root = Path(root)
        if len(s.metas) == 1 and not (root / s.metas[0].folder).is_dir():
            inputs = {s.metas[0].task_id: root}        # 業務フォルダそのものを選んだ場合
        else:
            inputs = {m.task_id: root / m.folder for m in s.metas}
        self._launch(s.metas, inputs, s.run)

    def _launch(self, metas, inputs, runner):
        """バックグラウンドで業務を順に処理する（実行・計測共通）。"""
        self.busy = True
        self.pbar.configure(maximum=len(metas), value=0)
        self._exec_ng = []
        self.app.apply_mode()          # 処理中は業務タブ側の操作も止める
        params = dict(self.app.task_params)

        def worker():
            for i, m in enumerate(metas, 1):
                self.q.put(("status", f"{m.task_id} {m.name} を処理中… ({i}/{len(metas)})"))
                r = runner(m, inputs.get(m.task_id), params.get(m.task_id))
                self.q.put(("log", f"{m.task_id} 自動照合{'OK' if r.ok else 'NG'} 処理 {r.seconds:.4f}秒  {m.name}"))
                if not r.ok:
                    self._exec_ng.append(m.task_id)
                    for msg in r.messages:
                        if msg.startswith("NG"):
                            self.q.put(("log", "    " + msg))
                self.q.put(("row", m.task_id))
                self.q.put(("progress", i))
            self.q.put(("done", len(metas)))

        threading.Thread(target=worker, daemon=True).start()
        self.after(50, self._poll)

    def _poll(self):
        done = None
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self._log(val)
                elif kind == "status":
                    self.status.configure(text=val)
                elif kind == "progress":
                    self.pbar.configure(value=val)
                elif kind == "row":
                    self._update_row_state(val)
                elif kind == "done":
                    done = val
        except queue.Empty:
            pass
        if done is None:
            self.after(60, self._poll)
            return
        self.busy = False
        if self.session is not None:
            self.status.configure(text="③ 一覧で業務を選び、成果物を目視確認して OK／NG を押してください")
            rest = self.session.pending()
            if rest:
                self._select(rest[0])
        else:
            ng = self._exec_ng
            self.status.configure(text=f"一括実行完了：{done}業務（自動照合NG {len(ng)} 件）")
            self._log(f"=== 一括実行完了：NG {len(ng)} 件{'：' + ', '.join(ng) if ng else ''} ===")
            self._on_select()
        self.app.apply_mode()

    def _select(self, tid):
        self.tree.selection_set(tid)
        self.tree.focus(tid)
        self.tree.see(tid)
        self._on_select()

    def _on_select(self, _e=None):
        tid = self.tree.focus()
        if not tid:
            return
        m = next(x for x in self.app.metas if x.task_id == tid)
        s = self.session
        if s and tid in s.runs and not self.busy:
            s.begin_confirm(tid)                  # この業務の目視確認時間を計り始める
            r = s.runs[tid]
            self.auto_lbl.configure(text=("自動照合: " + " / ".join(r.messages[:3])), fg=C_OK if r.ok else C_NG)
            self.conf_title.configure(text=f"{tid} {m.name} の成果物を確認してください")
        else:
            self.auto_lbl.configure(text="", fg=C_SUB)
            self.conf_title.configure(text=f"{tid} {m.name}")
        self.preview.set_dir(m.output_dir)
        self._update_states()

    def judge(self, ok: bool):
        s = self.session
        tid = self.tree.focus()
        if not s or tid not in s.runs or not self.app.measure_mode.get():
            return
        s.judge(tid, ok, self.note_var.get())
        self.note_var.set("")
        self._update_row_state(tid)
        self._log(f"{tid} 目視確認 {'OK' if ok else 'NG'}")
        rest = s.pending()
        if rest:
            self._select(rest[0])
        else:
            self.status.configure(text="④ 全業務の確認が済みました。「計測終了・記録」を押してください")
        self._update_states()

    def finish_measure(self):
        s = self.session
        if not s:
            return
        try:
            recs = s.finish()                     # ---- 計測終了
        except ValueError as e:
            messagebox.showwarning("計測", str(e))
            return
        self.app.store.add_many(recs)
        self.app.store.save()
        total = s.elapsed()
        self._log(f"=== 計測終了：{s.person} 総経過 {total:.1f}秒 / {len(recs)}業務 "
                  f"（1業務あたり共通操作 {recs[0]['common_sec']:.2f}秒を配分） ===")
        self._end_session()
        self.app.refresh_all()
        messagebox.showinfo("計測", f"{s.person} さんの計測を記録しました。\n総経過 {total:.1f} 秒 / {len(recs)} 業務")

    def cancel_measure(self):
        if self.session and messagebox.askyesno("計測", "この計測を中止し、記録しません。よろしいですか？"):
            self._log("計測を中止しました（記録なし）")
            self._end_session()
            self.refresh()

    def _end_session(self):
        self.session = None
        self.timer.configure(text="")
        self.status.configure(text="待機中")
        self.auto_lbl.configure(text="")
        self.app.set_active(None)

    # ------------------------------------------------------------------ その他
    def export(self):
        try:
            path = export_results(self.app.metas, self.app.store, RESULT_CSV)
        except PermissionError:
            messagebox.showerror("出力エラー", f"{RESULT_CSV.name} を書き込めません。Excel等で開いている場合は閉じてください。")
            return
        self._log(f"出力しました: {path}")
        if messagebox.askyesno("業務改善結果", f"{path}\nに出力しました。ファイルを開きますか？"):
            open_path(path)

    def _open_task(self, _e):
        sel = self.tree.focus()
        if sel and self.session is None:
            self.app.show_task(sel)

    def _log(self, s):
        self.log.configure(state="normal")
        self.log.insert("end", s + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")


def _nice_step(vmax: float) -> float:
    raw = vmax / 5
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag
