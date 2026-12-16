"""業務 B16〜B30（制作管理部・印刷加工部・配送部）"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from decimal import Decimal

from .core import (TaskError, Ctx, task, num, to_int, round_half_up, ceil_div, parse_date, ymd, join_ids,
                   natural_key, next_business_day, parse_minutes, group_sum)
from .tasks_01_15 import _missing_items


@task("B16")
def b16(c: Ctx):
    rows = []
    for r in c.csv("受注部数.csv"):
        q, rate = to_int(r["受注部数"]), num(r["予備率％"])
        spare = math.ceil(Decimal(q) * rate / 100)  # 端数切上げ
        rows.append([r["案件ID"], r["品名"], q, spare, q + spare])
    c.write_csv("製造指示.csv", ["案件ID", "品名", "受注部数", "予備部数", "製造指示部数"], rows)


@task("B17")
def b17(c: Ctx):
    latest = {}
    for r in c.csv("版管理.csv"):
        v = to_int(r["版番号"])
        if r["案件ID"] not in latest or v > latest[r["案件ID"]][0]:
            latest[r["案件ID"]] = (v, r)
    rows = []
    for p in c.csv("案件.csv"):
        if p["案件ID"] not in latest:
            c.note(f"版管理に記録がない案件: {p['案件ID']}")
            continue
        v, r = latest[p["案件ID"]]
        rows.append([p["案件ID"], p["顧客"], v, r["ファイル名"], r["承認状態"]])
    c.write_csv("最新版一覧.csv", ["案件ID", "顧客", "最新版番号", "ファイル名", "承認状態"], rows)


@task("B18", 基準日="2026-11-13")
def b18(c: Ctx):
    target = next_business_day(parse_date(c.params["基準日"]))
    data = c.csv("引渡し予定.csv")
    factories = {f: [] for f in sorted(dict.fromkeys(r["工場"] for r in data), key=lambda x: (x != "本社", x))}
    for r in data:
        if parse_date(r["予定日"]) == target:
            factories[r["工場"]].append([r["案件ID"], r["品名"], ymd(target)])
    for f, rows in factories.items():
        rows.sort(key=lambda x: natural_key(x[0]))
        c.write_csv(f"{f}.csv", ["案件ID", "品名", "予定日"], rows)
    c.note(f"翌営業日: {ymd(target)}")


@task("B19", 超過率以上=20)
def b19(c: Ctx):
    th = num(c.params["超過率以上"])
    rows = []
    for r in c.csv("制作実績.csv"):
        plan, over = num(r["予定分"]), num(r["超過分"])
        if plan <= 0:
            continue
        rate = over * 100 / plan                     # 判定は丸め前
        if rate >= th:
            rows.append([r["案件ID"], r["品名"], plan, plan + over, round_half_up(rate, 1)])
    c.write_csv("超過案件.csv", ["案件ID", "品名", "予定分", "実績分", "超過率％"], rows)


@task("B20", 基準日="2026-11-30", 経過日数以上=3)
def b20(c: Ctx):
    base = parse_date(c.params["基準日"])
    lim = int(c.params["経過日数以上"])
    g = defaultdict(list)
    for r in c.csv("進捗台帳.csv"):
        if r["状態"] != "完了" and (base - parse_date(r["最終更新日"])).days >= lim:
            g[r["ボール保持者"]].append(r["案件ID"])
    rows = [[k, len(v), join_ids(v)] for k, v in sorted(g.items())]
    c.write_csv("滞留通知.csv", ["ボール保持者", "件数", "案件ID一覧"], rows)


@task("B21", 試し刷り枚数=10)
def b21(c: Ctx):
    extra = int(c.params["試し刷り枚数"])
    acc = defaultdict(int)
    for r in c.csv("印刷指示.csv"):
        acc[r["用紙種別"]] += ceil_div(to_int(r["必要面数"]), to_int(r["1枚の面付数"])) + extra
    c.write_csv("用紙集計.csv", ["用紙種別", "合計必要枚数"], [[k, v] for k, v in sorted(acc.items())])


@task("B22")
def b22(c: Ctx):
    rows = []
    for r in c.csv("用紙在庫.csv"):
        stock, point, lot = to_int(r["現在庫"]), to_int(r["発注点"]), to_int(r["発注ロット"])
        if stock < point:
            rows.append([r["用紙ID"], r["種類"], stock, ceil_div(point - stock, lot) * lot])
    c.write_csv("発注候補.csv", ["用紙ID", "種類", "現在庫", "発注数量"], rows)


@task("B23")
def b23(c: Ctx):
    acc = {}
    for r in c.csv("検品実績.csv"):
        a = acc.setdefault(r["機械ID"], [Decimal(0), Decimal(0)])
        a[0] += num(r["検査枚数"])
        a[1] += num(r["不良枚数"])
    rows = [[k, a[0], a[1], round_half_up(a[1] * 100 / a[0], 1) if a[0] else ""] for k, a in sorted(acc.items())]
    c.write_csv("不良率.csv", ["機械ID", "検査枚数", "不良枚数", "不良率％"], rows)


@task("B24", 基準日="2026-11-30", 対象日数=7)
def b24(c: Ctx):
    base = parse_date(c.params["基準日"])
    end = base + dt.timedelta(days=int(c.params["対象日数"]))
    rows = []
    for r in c.csv("点検台帳.csv"):
        nxt = parse_date(r["最終点検日"]) + dt.timedelta(days=to_int(r["点検間隔日"]))
        if nxt <= end:
            rows.append([r["設備ID"], ymd(nxt), "期限超過" if nxt < base else "点検予定"])
    rows.sort(key=lambda x: (x[1], natural_key(x[0])))
    c.write_csv("点検期限.csv", ["設備ID", "次回点検日", "区分"], rows)


@task("B25")
def b25(c: Ctx):
    acc = group_sum(c.csv("停止記録.csv"), ["機械ID", "停止理由"],
                    lambda r: parse_minutes(r["終了"]) - parse_minutes(r["開始"]))
    rows = [[k[0], k[1], v[1]] for k, v in sorted(acc.items())]
    c.write_csv("停止集計.csv", ["機械ID", "停止理由", "合計停止分"], rows)


@task("B26", 再印刷単位=50)
def b26(c: Ctx):
    unit = int(c.params["再印刷単位"])
    rows = []
    for r in c.csv("完成検品.csv"):
        ng = to_int(r["不良部数"])
        if ng >= 1:
            rows.append([r["案件ID"], r["品名"], ng, ceil_div(ng, unit) * unit])
    c.write_csv("再印刷指示.csv", ["案件ID", "品名", "不足部数", "再印刷部数"], rows)


@task("B27")
def b27(c: Ctx):
    area = {r["市"]: r["便"] for r in c.csv("配送エリア.csv")}
    bins = {b: [] for b in dict.fromkeys(area.values())}
    for r in c.csv("配送指示.csv"):
        b = area.get(r["市"])
        if b is None:
            raise TaskError(f"配送エリアにない市: {r['市']}（{r['配送ID']}）")
        bins[b].append([r["配送ID"], r["顧客"], r["市"], num(r["箱数"])])
    for b, rows in bins.items():
        rows.sort(key=lambda x: natural_key(x[0]))
        name = b if b.endswith("便") else b + "便"
        c.write_csv(f"{name}.csv", ["配送ID", "顧客", "市", "箱数"], rows)


@task("B28", 基準日="2026-11-25")
def b28(c: Ctx):
    base = parse_date(c.params["基準日"])
    action = {"持戻り": "連絡後再配送", "未配達": "再配送"}
    rows = []
    for r in c.csv("配送履歴.csv"):
        d = parse_date(r["配送予定日"])
        if d <= base and r["状態"] != "配達済":
            rows.append([r["配送ID"], r["顧客"], ymd(d), action.get(r["状態"], "再配送")])
    c.write_csv("再配送一覧.csv", ["配送ID", "顧客", "配送予定日", "対応"], rows)


@task("B29")
def b29(c: Ctx):
    rows = []
    for r in c.csv("荷物.csv"):
        boxes, w = num(r["箱数"]), num(r["1箱重量kg"])
        fare = 600 if w <= 10 else 900 if w <= 20 else 1300
        rows.append([r["配送ID"], boxes * w, boxes * fare])
    c.write_csv("運賃.csv", ["配送ID", "合計重量kg", "運賃"], rows)


@task("B30")
def b30(c: Ctx):
    _missing_items(c, "配送準備.csv", ["納品書", "配送ラベル"], "配送ID", "不足書類.csv")
