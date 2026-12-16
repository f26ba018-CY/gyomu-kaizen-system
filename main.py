"""業務改善 一括処理システム 起動スクリプト

  python main.py                 … GUI（ダッシュボード＋業務タブ）を起動。計測はGUIで行う
  python main.py --check         … GUIなしで全60業務を処理し、成果物を自動照合する（動作確認。計測は記録しない）
  python main.py --check B01 B05 … 指定業務のみ動作確認
  python main.py --export        … 計測記録.json から 業務改善結果.csv を出力する

※ 処理時間の計測は「最初に読む.md」の計測方法に従い、人がGUIで操作して行う
  （入力選択・実行・結果確認まで。チームメンバーを入れ替えて別々の3名で計測）。
"""
from __future__ import annotations

import argparse
import sys


def run_check(ids: list[str]) -> int:
    from gyomu.runner import load_task_list, run_task

    metas = [m for m in load_task_list() if not ids or m.task_id in ids]
    ng = 0
    for m in metas:
        r = run_task(m)
        ng += 0 if r.ok else 1
        print(f"{m.task_id} {'OK' if r.ok else 'NG'} 処理 {r.seconds:.4f}秒  {m.name}")
        for msg in r.messages[(0 if not r.ok else 1):]:
            if not r.ok or msg.startswith("警告"):
                print("    ", msg)
    print(f"\n動作確認：NG {ng} 件 / {len(metas)} 件（計測は記録していません）")
    return 1 if ng else 0


def run_export() -> int:
    from gyomu.runner import load_task_list, MeasureStore, export_results

    path = export_results(load_task_list(), MeasureStore())
    print(f"出力: {path}")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="業務改善 一括処理システム")
    ap.add_argument("--check", "--cli", action="store_true", help="GUIなしで処理と自動照合を行う（計測は記録しない）")
    ap.add_argument("--export", action="store_true", help="計測記録から 業務改善結果.csv を出力する")
    ap.add_argument("ids", nargs="*", help="業務ID（省略時は全業務）")
    a = ap.parse_args()
    if a.check:
        return run_check(a.ids)
    if a.export:
        return run_export()
    from gyomu.gui.app import launch
    launch()
    return 0


if __name__ == "__main__":
    sys.exit(main())
