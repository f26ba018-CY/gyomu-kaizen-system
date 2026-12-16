"""業務タブ：15業務ずつの単独操作・単独計測画面"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from ..core import REGISTRY
from ..procedure import load_procedure
from ..runner import MeasureSession, run_task, summarize, select_measurements, REQUIRED_PEOPLE, ST_DONE, ST_FAIL
from .widgets import (OutputPreview, px, scrolled_tree, scrolled_text, set_text, C_SUB, C_OK, C_NG, C_TEXT, C_DISABLED,
                      FONT, FONT_B, FONT_TITLE, FONT_SMALL)

STEPS = ("計測手順：① 計測開始（成果物を初期化してからストップウォッチ開始） → 入力フォルダを確認・選択 → ② 実行 → "
         "成果物プレビューで結果を目視確認 → ③ OK／NG を押すと計測終了・記録")


class TaskTab(ttk.Frame):
    def __init__(self, master, app, metas):
        super().__init__(master, padding=10)
        self.app = app
        self.metas = metas
        self.by_id = {m.task_id: m for m in metas}
        self.current = None
        self.param_vars: dict[str, tk.StringVar] = {}
        self.session: MeasureSession | None = None
        self._build()
        self.refresh()
        if metas:
            self.select(metas[0].task_id)
        self._update_states()

    # ------------------------------------------------------------------ UI
    def _build(self):
        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True)

        left = ttk.Frame(pw)
        tk.Label(left, text=f"{self.metas[0].task_id}〜{self.metas[-1].task_id}", font=FONT_B, fg=C_TEXT).pack(anchor="w")
        lf, self.list = scrolled_tree(left, ("ID", "業務名", "計測", "確認"), (44, 190, 46, 60), height=15)
        lf.pack(fill="both", expand=True, pady=(4, 6))
        self.list.bind("<<TreeviewSelect>>", lambda e: self.select(self.list.focus()))
        pw.add(left, weight=1)

        right = ttk.Frame(pw, padding=(10, 0, 0, 0))
        pw.add(right, weight=4)
        self._pw = pw
        self._sash_done = False
        pw.bind("<Configure>", self._init_sash, add="+")

        self.title = tk.Label(right, text="", font=FONT_TITLE, fg=C_TEXT, anchor="w")
        self.title.pack(fill="x")
        self.subtitle = tk.Label(right, text="", font=FONT_SMALL, fg=C_SUB, anchor="w")
        self.subtitle.pack(fill="x")

        io = ttk.LabelFrame(right, text="入力と条件", padding=8)
        io.pack(fill="x", pady=(6, 4))
        ttk.Label(io, text="入力フォルダ").grid(row=0, column=0, sticky="w")
        self.input_var = tk.StringVar()
        ttk.Entry(io, textvariable=self.input_var).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(io, text="参照…", command=self.browse).grid(row=0, column=2)
        ttk.Button(io, text="既定に戻す", command=self.reset_input).grid(row=0, column=3, padx=(4, 0))
        io.columnconfigure(1, weight=1)
        self.param_frame = ttk.Frame(io)
        self.param_frame.grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ops = ttk.Frame(right)
        ops.pack(fill="x", pady=4)
        # ---- 業務処理の実行（計測しない）
        exf = ttk.LabelFrame(ops, text="業務処理の実行", padding=8)
        exf.pack(side="left", fill="y")
        self.btn_exec = ttk.Button(exf, text="▶ 実行", style="Accent.TButton", command=self.test_run)
        self.btn_exec.pack(anchor="w")
        tk.Label(exf, text="成果物を作成します\n（時間は記録しません）", font=FONT_SMALL, fg=C_SUB,
                 justify="left").pack(anchor="w", pady=(6, 0))

        ttk.Separator(ops, orient="vertical").pack(side="left", fill="y", padx=10)

        # ---- 計測（計測モードのときだけ操作できる）
        mbox = ttk.LabelFrame(ops, text="計測（1回分・計測者は画面上部で指定）", padding=8)
        mbox.pack(side="left", fill="both", expand=True)
        r1 = ttk.Frame(mbox)
        r1.pack(fill="x")
        self.chk_mode = ttk.Checkbutton(r1, text="計測モード", variable=self.app.measure_mode,
                                        command=self.app.apply_mode)
        self.chk_mode.pack(side="left", padx=(0, 12))
        ttk.Separator(r1, orient="vertical").pack(side="left", fill="y", padx=(0, 12))
        self.btn_start = ttk.Button(r1, text="① 計測開始", style="Accent.TButton", command=self.start_measure)
        self.btn_start.pack(side="left")
        self.btn_run = ttk.Button(r1, text="② 実行", command=self.run_in_session)
        self.btn_run.pack(side="left", padx=6)
        self.btn_ok = ttk.Button(r1, text="③ OK（成果物を確認した）", style="Accent.TButton",
                                 command=lambda: self.judge(True))
        self.btn_ok.pack(side="left")
        self.btn_ng = ttk.Button(r1, text="NG（不足・誤りあり）", command=lambda: self.judge(False))
        self.btn_ng.pack(side="left", padx=6)
        self.btn_cancel = ttk.Button(r1, text="中止", command=self.cancel)
        self.btn_cancel.pack(side="left")
        self.timer = tk.Label(r1, text="", font=FONT_B, fg=C_TEXT)
        self.timer.pack(side="left", padx=10)
        r2 = ttk.Frame(mbox)
        r2.pack(fill="x", pady=(6, 0))
        self.note_lbl = ttk.Label(r2, text="備考")
        self.note_lbl.pack(side="left")
        self.note_var = tk.StringVar()
        self.note_entry = ttk.Entry(r2, textvariable=self.note_var)
        self.note_entry.pack(side="left", fill="x", expand=True, padx=4)
        r3 = ttk.Frame(mbox)
        r3.pack(fill="x", pady=(6, 0))
        self.extra_lbl = ttk.Label(r3, text="別部署の追加手作業")
        self.extra_lbl.pack(side="left")
        self.extra_var = tk.StringVar(value="0")
        self.extra_entry = ttk.Entry(r3, textvariable=self.extra_var, width=8)
        self.extra_entry.pack(side="left", padx=4)
        self.extra_desc = ttk.Label(r3, text="秒／回（他部署に手作業が増える場合に入力。改善後の作業時間に加算）")
        self.extra_desc.pack(side="left")
        self.btn_extra = ttk.Button(r3, text="保存", command=self.save_extra)
        self.btn_extra.pack(side="left", padx=6)
        self.steps_lbl = tk.Label(mbox, text=STEPS, font=FONT_SMALL, fg=C_SUB, anchor="w")
        self.steps_lbl.pack(fill="x", pady=(4, 0))

        self.result = tk.Label(right, text="", font=FONT, anchor="w", justify="left", wraplength=px(900))
        self.result.pack(fill="x", pady=(2, 4))

        tabs = ttk.Notebook(right)
        tabs.pack(fill="both", expand=True)
        pv = ttk.Frame(tabs, padding=4)
        self.preview = OutputPreview(pv)
        self.preview.pack(fill="both", expand=True)
        tabs.add(pv, text="成果物プレビュー")

        proc = ttk.Frame(tabs, padding=4)
        pf, self.proc_text = scrolled_text(proc, height=12)
        self.proc_text.configure(wrap="word")
        pf.pack(fill="both", expand=True)
        tabs.add(proc, text="業務手順")

        hist = ttk.Frame(tabs, padding=4)
        hf, self.hist_tree = scrolled_tree(
            hist, ("#", "採用", "計測者", "実測秒", "処理秒", "確認秒", "操作秒", "自動照合", "目視", "方式", "日時", "備考"),
            (36, 44, 90, 70, 66, 62, 62, 62, 48, 80, 140, 240), height=8)
        hf.pack(fill="both", expand=True)
        hb = ttk.Frame(hist)
        hb.pack(fill="x", pady=(4, 0))
        self.hist_sum = ttk.Label(hb, text="")
        self.hist_sum.pack(side="left")
        self.btn_del = ttk.Button(hb, text="選択した記録を削除", command=self.delete_record)
        self.btn_del.pack(side="right")
        tabs.add(hist, text="計測記録")

    def _init_sash(self, e):
        if not self._sash_done and e.width > 200:
            self._sash_done = True
            self._pw.sashpos(0, px(380))

    # ------------------------------------------------------------------ 表示
    def refresh(self):
        for m in self.metas:
            s = summarize(m, self.app.store)
            tag = {"確認済": "ok", "不合格": "ng"}.get(s.status, "")
            vals = (m.task_id, m.name, f"{s.people}/{REQUIRED_PEOPLE}", s.status)
            if self.list.exists(m.task_id):
                self.list.item(m.task_id, values=vals, tags=(tag,))
            else:
                self.list.insert("", "end", iid=m.task_id, values=vals, tags=(tag,))
        if self.current:
            self._show_history()

    def select(self, task_id, force=False):
        if not task_id or task_id not in self.by_id:
            return
        if task_id == self.current and not force:
            return
        if self.session is not None:
            self.list.selection_set(self.current)
            self.list.focus(self.current)
            messagebox.showinfo("計測中", "計測中は業務を切り替えられません。")
            return
        self._save_params()
        self.current = task_id
        m = self.by_id[task_id]
        if self.list.selection() != (task_id,):
            self.list.selection_set(task_id)
            self.list.focus(task_id)
            self.list.see(task_id)
        self.title.configure(text=f"{m.task_id}  {m.name}")
        self.subtitle.configure(text=f"{m.dept}　／　処理単位：{m.unit}　／　月間 {m.monthly} 回　／　"
                                     f"現行 {m.cur_sec:g} 秒/回（月 {m.cur_month_sec:,.0f} 秒）")
        self.input_var.set(str(self.app.task_inputs.get(task_id) or m.default_input))
        self.extra_var.set(f"{self.app.store.extra_sec.get(task_id, 0):g}")
        for w in self.param_frame.winfo_children():
            w.destroy()
        self.param_vars = {}
        defaults = REGISTRY[task_id].params if task_id in REGISTRY else {}
        saved = self.app.task_params.get(task_id, {})
        if defaults:
            ttk.Label(self.param_frame, text="条件：").pack(side="left")
        else:
            ttk.Label(self.param_frame, text="条件：なし（手順書の固定ルールで処理）", foreground=C_SUB).pack(side="left")
        for k, v in defaults.items():
            var = tk.StringVar(value=str(saved.get(k, v)))
            ttk.Label(self.param_frame, text=k).pack(side="left", padx=(8, 2))
            ttk.Entry(self.param_frame, textvariable=var, width=12).pack(side="left")
            self.param_vars[k] = var
        set_text(self.proc_text, load_procedure(Path(self.input_var.get())).text or load_procedure(m.default_input).text)
        self.result.configure(text="")
        self.preview.set_dir(m.output_dir)
        self._show_history()

    def _save_params(self):
        if not self.current:
            return
        if self.param_vars:
            self.app.task_params[self.current] = {k: v.get().strip() for k, v in self.param_vars.items()}
        m = self.by_id[self.current]
        inp = Path(self.input_var.get().strip()) if self.input_var.get().strip() else None
        if inp and inp.resolve() != m.default_input.resolve():
            self.app.task_inputs[self.current] = inp
        else:
            self.app.task_inputs.pop(self.current, None)

    def _show_history(self):
        self.hist_tree.delete(*self.hist_tree.get_children())
        recs = self.app.store.all(self.current)
        used_ids = {id(r) for r in select_measurements(recs)}
        for i in range(len(recs) - 1, -1, -1):
            r = recs[i]
            ok = r["auto_ok"] and r["human_ok"]
            self.hist_tree.insert("", "end", iid=str(i), tags=("ok" if ok else "ng",), values=(
                i + 1, "○" if id(r) in used_ids else "", r["person"], f"{r['seconds']:.3f}", f"{r['proc_sec']:.4f}",
                f"{r['confirm_sec']:.1f}", f"{r['common_sec']:.1f}", "OK" if r["auto_ok"] else "NG",
                "OK" if r["human_ok"] else "NG",
                "単独" if r["mode"] == "単独" else f"一括{r['session_tasks']}業務", r["at"].replace("T", " "),
                r.get("note", "")))
        s = summarize(self.by_id[self.current], self.app.store)
        if not s.used:
            self.hist_sum.configure(text=f"未計測（別々の{REQUIRED_PEOPLE}名による計測が必要）", foreground=C_TEXT)
        else:
            txt = (f"採用 {s.people}/{REQUIRED_PEOPLE} 名（{'・'.join(r['person'] for r in s.used)}）　"
                   f"中央値 {s.median:.3f} 秒" + (f" ＋ 別部署 {s.extra:g} 秒" if s.extra else "") +
                   f"　→ 改善後 {s.after_sec:.3f} 秒/回　成果物確認：{s.status}")
            if s.status == ST_DONE:
                txt += f"　月間削減 {s.reduction:,.1f} 秒（{s.reduction / 3600:.2f} h）"
            self.hist_sum.configure(text=txt, foreground=C_OK if s.status == ST_DONE else (C_NG if s.status == ST_FAIL else C_TEXT))

    # ------------------------------------------------------------------ 計測
    def _params(self):
        self._save_params()
        return self.app.task_params.get(self.current)

    def _update_states(self):
        """計測モードと進行状況から、各ウィジェットの有効／無効を決める。
        計測モードOFF：計測側のウィジェットはすべて灰色（操作不可）。
        計測中：実行側の操作・業務の切り替えは不可（成果物の上書きを防ぐ）。"""
        mode = self.app.measure_mode.get()
        s = self.session
        other = (self.app.active is not None and self.app.active is not self) or self.app.dashboard.busy
        idle = s is None and not other
        ran = s is not None and self.current in s.runs

        def st(w, on):
            w.state(["!disabled"] if on else ["disabled"])

        st(self.btn_exec, idle)
        st(self.chk_mode, idle)
        st(self.btn_start, mode and idle)
        st(self.btn_run, mode and s is not None)
        st(self.btn_ok, mode and ran)
        st(self.btn_ng, mode and ran)
        st(self.btn_cancel, mode and s is not None)
        for w in (self.note_lbl, self.note_entry):
            st(w, mode and s is not None)
        for w in (self.extra_lbl, self.extra_entry, self.extra_desc, self.btn_extra, self.btn_del):
            st(w, mode and idle)
        self.timer.configure(fg=C_TEXT if mode else C_DISABLED)
        self.steps_lbl.configure(fg=C_SUB if mode else C_DISABLED)

    def start_measure(self):
        if not self.app.measure_mode.get() or self.app.active is not None:
            return
        person = self.app.person()
        if not person:
            messagebox.showwarning("計測者", "画面上部の「計測者」に、計測する人の名前を入力してください。")
            return
        m = self.by_id[self.current]
        if person in self.app.store.persons(m.task_id) and not messagebox.askyesno(
                "計測者の重複", f"{person} さんは {m.task_id} を計測済みです。\n3回の計測は全て別の人が行うルールのため、"
                                f"同じ人の記録は最新の1件だけを採用します。\n今回の記録で置き換えますか？"):
            return
        self.session = MeasureSession([m], person, "単独")
        self.session.prepare()           # 成果物を削除して初期状態へ（計測外）
        self.preview.set_dir(m.output_dir)
        self.session.start()             # ---- ここから計測
        self.app.set_active(self)
        self.result.configure(text=f"計測中（{person}）：入力フォルダを確認して「② 実行」を押してください。", fg=C_TEXT)
        self._tick()

    def _tick(self):
        if self.session is not None:
            self.timer.configure(text=f"⏱ {self.session.elapsed():6.1f} 秒")
            self.after(100, self._tick)

    def run_in_session(self):
        if self.session is None:
            return
        inp = Path(self.input_var.get().strip())
        if not inp.is_dir():
            messagebox.showerror("入力フォルダ", f"入力フォルダが存在しません:\n{inp}")
            return
        m = self.by_id[self.current]
        r = self.session.run(m, inp, self._params())
        self.session.begin_confirm(m.task_id)          # ここから成果物の目視確認
        self._show_run(r, "成果物プレビューで結果を確認し、③ OK／NG を押してください。")
        self._update_states()

    def judge(self, ok: bool):
        s = self.session
        if s is None or self.current not in s.runs or not self.app.measure_mode.get():
            return
        if ok and not s.runs[self.current].ok and not messagebox.askyesno(
                "確認", "自動照合がNGです。それでも成果物をOKと判定しますか？"):
            return
        s.judge(self.current, ok, self.note_var.get())
        recs = s.finish()                               # ---- 計測終了
        self.app.store.add_many(recs)
        self.app.store.save()
        r = recs[0]
        self._end()
        self.note_var.set("")
        self.result.configure(
            text=f"記録しました：{r['person']}　実測 {r['seconds']:.2f} 秒（処理 {r['proc_sec']:.3f}・確認 {r['confirm_sec']:.1f}・"
                 f"操作 {r['common_sec']:.1f}）　自動照合 {'OK' if r['auto_ok'] else 'NG'}／目視 {'OK' if ok else 'NG'}",
            fg=C_OK if (ok and r["auto_ok"]) else C_NG)
        self.app.refresh_all()

    def cancel(self):
        if self.session and messagebox.askyesno("計測", "この計測を中止し、記録しません。よろしいですか？"):
            self._end()
            self.result.configure(text="計測を中止しました（記録なし）。", fg=C_TEXT)

    def _end(self):
        self.session = None
        self.timer.configure(text="")
        self.app.set_active(None)

    def _show_run(self, r, extra=""):
        color = C_OK if r.ok else C_NG
        self.result.configure(text=("✔ " if r.ok else "✖ ") + f"処理 {r.seconds:.4f} 秒　{extra}\n" +
                                   "\n".join(r.messages[:5]), fg=color)
        self.preview.set_dir(self.by_id[self.current].output_dir)

    def test_run(self):
        """業務処理の実行（計測しない）。"""
        if self.session is not None or self.app.active is not None:
            return
        inp = Path(self.input_var.get().strip())
        if not inp.is_dir():
            messagebox.showerror("入力フォルダ", f"入力フォルダが存在しません:\n{inp}")
            return
        r = run_task(self.by_id[self.current], inp, self._params())
        self._show_run(r, "（業務処理の実行：時間は記録していません）")

    # ------------------------------------------------------------------ その他
    def save_extra(self):
        try:
            v = float(self.extra_var.get() or 0)
            if v < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("入力エラー", "別部署の追加手作業は 0 以上の秒数で入力してください。")
            return
        self.app.store.set_extra(self.current, v)
        self.app.store.save()
        self.app.refresh_all()

    def browse(self):
        d = filedialog.askdirectory(initialdir=self.input_var.get() or str(self.by_id[self.current].default_input),
                                    title="入力フォルダを選択")
        if d:
            self.input_var.set(d)
            self._save_params()

    def reset_input(self):
        self.input_var.set(str(self.by_id[self.current].default_input))
        self._save_params()

    def delete_record(self):
        sel = self.hist_tree.selection()
        if not sel:
            return
        if messagebox.askyesno("計測記録", f"選択した {len(sel)} 件の計測記録を削除しますか？"):
            for i in sorted((int(x) for x in sel), reverse=True):
                self.app.store.delete(self.current, i)
            self.app.store.save()
            self.app.refresh_all()
