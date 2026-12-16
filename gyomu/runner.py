"""業務の実行・処理時間の計測・計測記録・業務改善結果.csv の出力。

計測ルール（./最初に読む.md「計測方法」に準拠）
- 業務手順の「1回の処理単位」全体を処理する。
- 一度限りの準備（開発・インストール）は計測しない。
- 毎回必要な「入力ファイルの選択・読み込み・操作・待ち時間・出力保存・結果確認」と
  手作業での確認を計測対象とする
  → 人が「計測開始」を押してから、入力選択・実行・成果物の目視確認を行い、
    判定（OK／NG）を押すまでをストップウォッチで計測する（MeasureSession）。
- 成果物を削除して初期状態に戻し、独立して3回計測する。3回は全て別の人間が行う
  → 計測者名を必須とし、同じ計測者の記録は1件（最新）だけを採用。異なる3名がそろって初めて確定。
- 中央値を採用する。実測は0秒とせず正の秒数で記録する。
- 成果物が不足・誤りの業務は削減時間を計上しない（自動照合NG または 目視判定NG → 不合格）。
- 別部署の手作業が増える場合、その時間も改善後の作業時間に含める（業務ごとの設定値を加算）。
- 採点表の青色セル（計測1〜3秒・成果物確認・証拠・備考）と同じ列順で 業務改善結果.csv を出力する。
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import shutil
import statistics
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from . import core
from .core import Ctx, TaskError, REGISTRY, read_csv
from .procedure import load_procedure, verify
from . import tasks_01_15, tasks_16_30, tasks_31_45, tasks_46_60  # noqa: F401  業務の登録

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "業務データ"
OUT_ROOT = BASE_DIR / "成果物"
LIST_CSV = BASE_DIR / "業務一覧.csv"
RESULT_CSV = BASE_DIR / "業務改善結果.csv"
RECORD_JSON = BASE_DIR / "計測記録.json"
REQUIRED_PEOPLE = 3          # 独立した計測回数（全て別の計測者）
MIN_SECONDS = 0.001          # 実測は0秒にしない

# 採点表（業務一覧・採点表.xlsx の「成果物確認」入力規則）と同じ値
ST_DONE, ST_FAIL, ST_NONE = "確認済", "不合格", "未確認"


# ====================================================================== 業務一覧
@dataclass
class TaskMeta:
    task_id: str
    dept: str
    name: str
    unit: str
    monthly: int
    cur_sec: float
    cur_month_sec: float
    folder: str

    @property
    def default_input(self) -> Path:
        return DATA_DIR / self.folder

    @property
    def output_dir(self) -> Path:
        return OUT_ROOT / self.folder


def _n(s) -> float:
    return float(str(s).replace(",", "").strip() or 0)


def load_task_list(path: Path = LIST_CSV) -> list[TaskMeta]:
    metas = []
    for r in read_csv(path):
        metas.append(TaskMeta(
            r["業務ID"], r["部署"], r["業務名"], r["1回の処理単位"], int(_n(r["月間実施回数"])),
            _n(r["現行平均秒／回"]), _n(r["現行月間秒"]), r.get("フォルダ名") or f"{r['業務ID']}_{r['業務名']}"))
    return metas


# ====================================================================== 実行
@dataclass
class RunResult:
    task_id: str
    seconds: float              # プログラムの処理時間（読み込み〜保存〜自動照合）
    ok: bool                    # 自動照合の結果
    messages: list[str] = field(default_factory=list)
    outputs: list = field(default_factory=list)
    at: str = ""


def reset_output(meta: TaskMeta) -> None:
    """成果物を削除し初期状態に戻す（成果物フォルダ配下のみ削除）。"""
    out = meta.output_dir.resolve()
    if out.exists() and OUT_ROOT.resolve() in out.parents:
        shutil.rmtree(out)


def run_task(meta: TaskMeta, input_dir: Path | None = None, params: dict | None = None,
             reset: bool = True) -> RunResult:
    tdef = REGISTRY.get(meta.task_id)
    if tdef is None:
        return RunResult(meta.task_id, MIN_SECONDS, False, ["NG: 処理が未実装です"])
    inp = Path(input_dir) if input_dir else meta.default_input
    merged = {**tdef.params, **(params or {})}
    if reset:
        reset_output(meta)
    proc = load_procedure(inp)
    if not proc.outputs:
        proc = load_procedure(meta.default_input)

    t0 = time.perf_counter()
    ctx = Ctx(inp, meta.output_dir, merged)
    try:
        meta.output_dir.mkdir(parents=True, exist_ok=True)
        tdef.func(ctx)                                          # 読み込み・処理・保存
        ok, msgs = verify(meta.output_dir, proc, ctx.outputs)   # 完了条件との自動照合
    except TaskError as e:
        ok, msgs = False, [f"NG: {e}"]
    except Exception as e:  # 想定外のエラーも業務単位で捕捉し、一括処理は止めない
        ok, msgs = False, [f"NG: {type(e).__name__}: {e}", traceback.format_exc(limit=3)]
    elapsed = time.perf_counter() - t0

    msgs = ctx.notes + msgs
    if ok:
        msgs.insert(0, "自動照合OK: " + output_summary(meta, ctx.outputs))
    return RunResult(meta.task_id, max(elapsed, 1e-6), ok, msgs, ctx.outputs,
                     dt.datetime.now().isoformat(timespec="seconds"))


def output_summary(meta: TaskMeta, outputs, limit: int = 6) -> str:
    parts = [Path(o.path).relative_to(meta.output_dir).as_posix() + (f"({o.rows}行)" if o.rows is not None else "")
             for o in outputs[:limit]]
    more = f" ほか{len(outputs) - limit}件" if len(outputs) > limit else ""
    return " / ".join(parts) + more


# ====================================================================== 計測セッション
class MeasureSession:
    """人による1回の計測（最初に読む.md「計測方法」）。

    単独計測（業務タブ）：対象1業務。計測開始〜判定までの経過時間 ＝ その業務の実測秒。
    一括計測（ダッシュボード）：対象N業務を1回の操作でまとめて処理。経過時間を次のとおり配分する。
        業務i の実測秒 ＝ 処理時間i ＋ 目視確認時間i ＋ 共通操作時間 ÷ N
        共通操作時間 ＝ 総経過時間 − Σ処理時間 − Σ目視確認時間（開始・入力選択・待ち・終了操作など）
      → 各業務の合計は総経過時間に一致し、同じ作業を二重計上しない。

    初期化（成果物の削除）は prepare() で計測開始前に行い、計測時間に含めない。
    """

    def __init__(self, metas: list[TaskMeta], person: str, mode: str):
        if not person.strip():
            raise ValueError("計測者名を入力してください")
        self.metas = list(metas)
        self.by_id = {m.task_id: m for m in self.metas}
        self.person = person.strip()
        self.mode = mode
        self.t0: float | None = None
        self.t_end: float | None = None
        self.input_dirs: dict[str, str] = {}
        self.runs: dict[str, RunResult] = {}
        self.proc_sec: dict[str, float] = {}
        self.confirm_sec: dict[str, float] = {}
        self.judgement: dict[str, bool] = {}
        self.notes: dict[str, str] = {}
        self._confirm_task: str | None = None
        self._confirm_t: float | None = None
        self.lock = threading.RLock()
        self.session_id = dt.datetime.now().strftime("%Y%m%d%H%M%S%f")

    # ---- 計測前（計測時間に含めない）
    def prepare(self) -> None:
        for m in self.metas:
            reset_output(m)

    def start(self) -> None:
        self.t0 = time.perf_counter()

    @property
    def started(self) -> bool:
        return self.t0 is not None

    def elapsed(self) -> float:
        if self.t0 is None:
            return 0.0
        return (self.t_end or time.perf_counter()) - self.t0

    # ---- 計測中
    def run(self, meta: TaskMeta, input_dir: Path | None, params: dict | None) -> RunResult:
        # 同じ計測の中で再実行した場合も、処理時間は累計する（やり直しも作業時間）
        r = run_task(meta, input_dir, params)
        with self.lock:
            self.runs[meta.task_id] = r
            self.proc_sec[meta.task_id] = self.proc_sec.get(meta.task_id, 0.0) + r.seconds
            self.input_dirs[meta.task_id] = str(input_dir or meta.default_input)
            self.judgement.pop(meta.task_id, None)
        return r

    def begin_confirm(self, task_id: str) -> None:
        """目視確認の対象を切り替える（直前の対象の確認時間を確定する）。"""
        self._close_confirm()
        self._confirm_task = task_id
        self._confirm_t = time.perf_counter()

    def _close_confirm(self) -> None:
        if self._confirm_task is not None and self._confirm_t is not None:
            d = time.perf_counter() - self._confirm_t
            self.confirm_sec[self._confirm_task] = self.confirm_sec.get(self._confirm_task, 0.0) + d
        self._confirm_task = None
        self._confirm_t = None

    def judge(self, task_id: str, ok: bool, note: str = "") -> None:
        """目視確認の判定（OK＝成果物を確認済み／NG＝不足・誤りあり）。"""
        if task_id not in self.runs:
            raise ValueError(f"{task_id} はまだ実行していません")
        if self._confirm_task == task_id:
            self._close_confirm()
            self._confirm_task, self._confirm_t = task_id, time.perf_counter()   # 続けて見直す場合に備える
        self.judgement[task_id] = ok
        self.notes[task_id] = note.strip()

    def pending(self) -> list[str]:
        return [m.task_id for m in self.metas if m.task_id not in self.judgement]

    # ---- 計測終了
    def finish(self) -> list[dict]:
        if self.t0 is None:
            raise ValueError("計測を開始していません")
        if self.pending():
            raise ValueError("目視確認（OK／NG）が済んでいない業務があります: " + ", ".join(self.pending()))
        self._close_confirm()
        self.t_end = time.perf_counter()
        total = self.t_end - self.t0
        n = len(self.metas)
        if n == 1:
            # 単独計測：経過時間そのものが実測値
            tid = self.metas[0].task_id
            proc = self.proc_sec.get(tid, 0.0)
            conf = self.confirm_sec.get(tid, 0.0)
            common_each = max(total - proc - conf, 0.0)
        else:
            common = max(total - sum(self.proc_sec.values()) - sum(self.confirm_sec.values()), 0.0)
            common_each = common / n
        now = dt.datetime.now().isoformat(timespec="seconds")
        records = []
        for m in self.metas:
            tid = m.task_id
            proc = self.proc_sec.get(tid, 0.0)
            conf = self.confirm_sec.get(tid, 0.0)
            sec = max(proc + conf + common_each, MIN_SECONDS)
            r = self.runs[tid]
            records.append({
                "task_id": tid, "person": self.person, "seconds": round(sec, 3),
                "proc_sec": round(proc, 6), "confirm_sec": round(conf, 3), "common_sec": round(common_each, 3),
                "session_total_sec": round(total, 3), "session_tasks": n, "session_id": self.session_id,
                "mode": self.mode, "auto_ok": r.ok, "human_ok": self.judgement[tid],
                "auto_msg": (r.messages[0] if r.messages else ""), "note": self.notes.get(tid, ""),
                "input": self.input_dirs.get(tid, ""), "at": now})
        return records


# ====================================================================== 計測記録
class MeasureStore:
    """計測記録（計測記録.json）。業務ごとの記録と、別部署の追加手作業秒の設定を保持する。"""

    def __init__(self, path: Path = RECORD_JSON):
        self.path = path
        self.lock = threading.RLock()
        self.records: dict[str, list[dict]] = {}
        self.extra_sec: dict[str, float] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.records = data.get("records", {})
                self.extra_sec = {k: float(v) for k, v in data.get("other_dept_sec", {}).items()}
            except (ValueError, OSError, AttributeError):
                pass

    def add_many(self, recs: list[dict]) -> None:
        with self.lock:
            for r in recs:
                self.records.setdefault(r["task_id"], []).append(r)

    def all(self, task_id: str) -> list[dict]:
        with self.lock:
            return list(self.records.get(task_id, []))

    def persons(self, task_id: str) -> set[str]:
        return {r["person"] for r in self.all(task_id)}

    def delete(self, task_id: str, index: int) -> None:
        with self.lock:
            lst = self.records.get(task_id, [])
            if 0 <= index < len(lst):
                lst.pop(index)

    def clear(self, task_id: str | None = None) -> None:
        with self.lock:
            if task_id:
                self.records.pop(task_id, None)
            else:
                self.records.clear()

    def set_extra(self, task_id: str, sec: float) -> None:
        with self.lock:
            if sec > 0:
                self.extra_sec[task_id] = sec
            else:
                self.extra_sec.pop(task_id, None)

    def save(self) -> None:
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"records": self.records, "other_dept_sec": self.extra_sec},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)


# ====================================================================== 集計
@dataclass
class Summary:
    meta: TaskMeta
    used: list[dict]            # 採用した計測（計測者ごとに最新1件、古い順、最大3件）
    status: str                 # 確認済 / 不合格 / 未確認
    median: float | None        # 実測中央値
    extra: float                # 別部署の追加手作業秒
    after_sec: float | None     # 改善後秒／回 ＝ 中央値＋別部署追加
    reduction: float            # 月間削減秒（確認済のみ計上）
    rate: float | None
    note: str

    @property
    def people(self) -> int:
        return len(self.used)


def select_measurements(recs: list[dict], n: int = REQUIRED_PEOPLE) -> list[dict]:
    """同じ計測者は最新の1件のみ。異なる計測者の記録を最新から n 件、古い順で返す。"""
    latest: dict[str, dict] = {}
    for r in recs:
        latest[r["person"]] = r
    chosen = sorted(latest.values(), key=lambda r: r["at"])[-n:]
    return chosen


def summarize(meta: TaskMeta, store: MeasureStore) -> Summary:
    used = select_measurements(store.all(meta.task_id))
    extra = store.extra_sec.get(meta.task_id, 0.0)
    if not used:
        return Summary(meta, [], ST_NONE, None, extra, None, 0.0, None, "未計測")
    secs = [r["seconds"] for r in used]
    med = statistics.median(secs)
    after = med + extra
    notes = []
    failed = [r for r in used if not (r["auto_ok"] and r["human_ok"])]
    if failed:
        status = ST_FAIL
        why = "・".join(f"{r['person']}:" + ("自動照合NG" if not r["auto_ok"] else "目視NG") for r in failed)
        notes.append(f"成果物の不足・誤り（{why}）のため削減時間を計上しない")
    elif len(used) < REQUIRED_PEOPLE:
        status = ST_NONE
        notes.append(f"計測 {len(used)}/{REQUIRED_PEOPLE} 名（別の計測者による計測が必要）")
    else:
        status = ST_DONE
    if status == ST_DONE:
        reduction = (meta.cur_sec - after) * meta.monthly
        rate = reduction / meta.cur_month_sec * 100 if meta.cur_month_sec else None
    else:
        reduction, rate = 0.0, None
    return Summary(meta, used, status, med, extra, after, reduction, rate, " / ".join(notes))


def evidence_text(s: Summary) -> str:
    """採点表「証拠・備考」欄に記入する内容。"""
    if not s.used:
        return "未計測"
    parts = [f"成果物: 成果物/{s.meta.folder}/"]
    last = s.used[-1]
    if last.get("auto_msg"):
        parts.append(last["auto_msg"])
    for i, r in enumerate(s.used, 1):
        how = "単独" if r["mode"] == "単独" else f"一括{r['session_tasks']}業務"
        parts.append(f"計測{i}: {r['person']} {r['seconds']:.3f}秒（{how}・{r['at'][:16]}・"
                     f"処理{r['proc_sec']:.3f}+確認{r['confirm_sec']:.1f}+操作{r['common_sec']:.1f}・"
                     f"自動{'OK' if r['auto_ok'] else 'NG'}・目視{'OK' if r['human_ok'] else 'NG'}"
                     + (f"・{r['note']}" if r.get("note") else "") + "）")
    if s.extra:
        parts.append(f"別部署の追加手作業 {s.extra:g}秒/回を改善後に加算")
    if s.note:
        parts.append(s.note)
    parts.append("実行方法: python main.py（README.md 参照）")
    return " / ".join(parts)


# 先頭15列は 業務一覧・採点表.xlsx「業務一覧・採点」シートと同じ列順
RESULT_HEADER = ["業務ID", "部署", "業務名", "1回の処理単位", "月間回数", "現行秒／回", "現行月間秒",
                 "計測1秒", "計測2秒", "計測3秒", "改善後秒／回", "成果物確認", "月間削減秒", "証拠・備考", "フォルダ名",
                 "計測者1", "計測者2", "計測者3", "実測中央値秒", "別部署追加秒／回", "改善後月間秒", "月間削減時間h", "削減率％"]


def _s(v, digits=3):
    if v is None or v == "":
        return ""
    s = f"{v:.{digits}f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def export_results(metas: list[TaskMeta], store: MeasureStore, path: Path = RESULT_CSV) -> Path:
    rows = []
    cur_total = red_total = 0.0
    for m in metas:
        s = summarize(m, store)
        samples = [_s(r["seconds"]) for r in s.used] + [""] * 3
        persons = [r["person"] for r in s.used] + [""] * 3
        after_month = s.after_sec * m.monthly if s.after_sec is not None else None
        rows.append([m.task_id, m.dept, m.name, m.unit, m.monthly, _s(m.cur_sec), _s(m.cur_month_sec), *samples[:3],
                     _s(s.after_sec), s.status, _s(s.reduction), evidence_text(s), m.folder,
                     *persons[:3], _s(s.median), _s(s.extra), _s(after_month), _s(s.reduction / 3600, 2), _s(s.rate, 2)])
        cur_total += m.cur_month_sec
        red_total += s.reduction
    done = sum(1 for r in rows if r[11] == ST_DONE)
    rows.append(["合計", "", f"確認済 {done} / {len(metas)} 業務", "", sum(m.monthly for m in metas), "",
                 _s(cur_total), "", "", "", "", "", _s(red_total), "月間削減秒は確認済の業務のみ合計", "",
                 "", "", "", "", "", "", _s(red_total / 3600, 2), _s(red_total / cur_total * 100 if cur_total else 0, 2)])
    with open(path, "w", encoding=core.OUTPUT_ENCODING, newline="") as f:
        w = csv.writer(f)
        w.writerow(RESULT_HEADER)
        w.writerows(rows)
    return path
