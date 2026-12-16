"""業務 B31〜B45（経理部・総務人事部）"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from .core import (TaskError, Ctx, task, num, to_int, floor_dec, parse_date, ymd, join_ids, natural_key,
                   parse_minutes, add_months_end, group_sum)


@task("B31")
def b31(c: Ctx):
    acc = group_sum(c.csv("請求明細.csv"), ["顧客", "税率％"], lambda r: num(r["税抜額"]))
    rows = []
    for (cust, rate), (_, net) in sorted(acc.items(), key=lambda kv: (kv[0][0], num(kv[0][1]))):
        tax = floor_dec(net * num(rate) / 100)   # 税率別合計に税率を掛けて1円未満切捨て
        rows.append([cust, num(rate), net, tax, net + tax])
    c.write_csv("税率別請求.csv", ["顧客", "税率％", "税抜合計", "税額", "税込合計"], rows)


@task("B32")
def b32(c: Ctx):
    paid = defaultdict(Decimal)
    for r in c.xlsx("業務データ.xlsx", "入金"):
        paid[r["請求ID"]] += num(r["入金金額"])
    rows = []
    for r in c.xlsx("業務データ.xlsx", "請求"):
        amt, p = num(r["請求金額"]), paid.get(r["請求ID"], Decimal(0))
        diff = amt - p
        if p == 0:
            st = "未入金"
        elif diff == 0:
            st = "消込済"
        elif diff > 0:
            st = "一部入金"
        else:
            st = "過入金"
        rows.append([r["請求ID"], r["顧客"], amt, p, diff, st])
    c.write_csv("消込結果.csv", ["請求ID", "顧客", "請求額", "入金合計", "差額", "状態"], rows)


@task("B33", 基準日="2026-11-25")
def b33(c: Ctx):
    base = parse_date(c.params["基準日"])
    target = [r for r in c.csv("売掛明細.csv") if r["状態"] == "未入金" and parse_date(r["入金期限"]) < base]
    acc = group_sum(target, "顧客", lambda r: num(r["金額"]))
    c.write_csv("期限超過集計.csv", ["顧客", "件数", "合計金額"], [[k, *v] for k, v in sorted(acc.items())])


@task("B34", 会議費上限=2000)
def b34(c: Ctx):
    cap = num(c.params["会議費上限"])
    rows = []
    for r in c.csv("経費申請.csv"):
        reasons = []
        if r["領収書"] == "なし":
            reasons.append("領収書なし")
        if r["費目"] == "会議費" and num(r["金額"]) >= cap:
            reasons.append("会議費上限確認")
        if reasons:
            rows.append([r["申請ID"], r["社員"], num(r["金額"]), "・".join(reasons)])
    c.write_csv("要確認.csv", ["申請ID", "社員", "金額", "理由"], rows)


@task("B35")
def b35(c: Ctx):
    g = defaultdict(list)
    for r in c.csv("仕入請求.csv"):
        g[(r["仕入先"], ymd(parse_date(r["請求日"])), num(r["請求額"]))].append(r["伝票ID"])
    rows = [[k[0], k[1], k[2], len(v), join_ids(v)] for k, v in sorted(g.items()) if len(v) >= 2]
    c.write_csv("二重請求候補.csv", ["仕入先", "請求日", "請求額", "件数", "伝票ID一覧"], rows)


@task("B36")
def b36(c: Ctx):
    acc = group_sum(c.csv("経費明細.csv"), ["部署", "費目"], lambda r: num(r["金額"]))
    c.write_csv("部署別経費.csv", ["部署", "費目", "金額合計"], [[k[0], k[1], v[1]] for k, v in sorted(acc.items())])


@task("B37")
def b37(c: Ctx):
    acc = defaultdict(Decimal)
    for r in c.csv("仕入明細.csv"):
        cond = r["支払条件"]
        if "翌々月末" in cond:
            months = 2
        elif "翌月末" in cond:
            months = 1
        else:
            raise TaskError(f"未対応の支払条件: {cond}（{r['伝票ID']}）")
        pay = add_months_end(parse_date(r["請求日"]), months)  # 月末締め → 締め月の翌月末／翌々月末
        acc[(r["仕入先"], ymd(pay))] += num(r["金額"])
    c.write_csv("支払予定.csv", ["仕入先", "支払予定日", "支払金額"], [[k[0], k[1], v] for k, v in sorted(acc.items())])


@task("B38")
def b38(c: Ctx):
    inv = {r["請求ID"]: num(r["請求額"]) for r in c.xlsx("業務データ.xlsx", "請求書台帳")}
    acc = {r["請求ID"]: num(r["登録額"]) for r in c.xlsx("業務データ.xlsx", "会計登録")}
    rows = []
    for k in sorted(set(inv) | set(acc), key=natural_key):
        if k in inv and k in acc:
            if inv[k] != acc[k]:
                rows.append([k, inv[k], acc[k], "金額不一致"])
        elif k in inv:
            rows.append([k, inv[k], "", "会計未登録"])
        else:
            rows.append([k, "", acc[k], "請求書なし"])
    c.write_csv("突合エラー.csv", ["請求ID", "請求額", "登録額", "理由"], rows)


@task("B39")
def b39(c: Ctx):
    rows = []
    for r in c.csv("契約一覧.csv"):
        if r["料金区分"] == "定額":
            m = num(r["単価"])
        elif r["料金区分"] == "従量":
            m = num(r["単価"]) * num(r["当月利用数"])
        else:
            raise TaskError(f"未対応の料金区分: {r['料金区分']}（{r['契約ID']}）")
        rows.append([r["契約ID"], r["取引先"], m])
    c.write_csv("月額費用.csv", ["契約ID", "取引先", "月額"], rows)


@task("B40")
def b40(c: Ctx):
    acc = group_sum(c.csv("精算明細.csv"), ["社員", "支払方法"], lambda r: num(r["金額"]))
    c.write_csv("精算集計.csv", ["社員", "支払方法", "件数", "合計額"], [[k[0], k[1], *v] for k, v in sorted(acc.items())])


@task("B41")
def b41(c: Ctx):
    data = c.csv("研修受講状況.csv")
    g = {d: [] for d in sorted(dict.fromkeys(r["部署"] for r in data))}   # 0人の部署も出力
    for r in data:
        if r["状態"] == "未受講":
            g[r["部署"]].append(r["社員ID"])
    c.write_csv("未受講一覧.csv", ["部署", "件数", "社員ID一覧"], [[d, len(v), join_ids(v)] for d, v in g.items()])


@task("B42", 所定分=480)
def b42(c: Ctx):
    std = int(c.params["所定分"])
    acc = {}
    for r in c.xlsx("業務データ.xlsx", "勤怠"):
        work = parse_minutes(r["退勤"]) - parse_minutes(r["出勤"]) - to_int(r["休憩分"])
        a = acc.setdefault(r["社員ID"], [0, 0])
        a[0] += work
        a[1] += max(0, work - std)   # 日ごとに残業分を計算してから合計
    c.write_csv("勤怠集計.csv", ["社員ID", "実働合計分", "残業合計分"],
                [[k, *v] for k, v in sorted(acc.items(), key=lambda kv: natural_key(kv[0]))])


@task("B43", 要確認日数以下=3)
def b43(c: Ctx):
    th = num(c.params["要確認日数以下"])
    rows = []
    for r in c.csv("有休台帳.csv"):
        rest = num(r["付与日数"]) - num(r["取得日数"])
        rows.append([r["社員ID"], r["部署"], rest, "要確認" if rest <= th else "通常"])
    c.write_csv("有休残日数.csv", ["社員ID", "部署", "残日数", "区分"], rows)


@task("B44")
def b44(c: Ctx):
    acc = group_sum(c.xlsx("業務データ.xlsx", "備品台帳"), ["部署", "品目", "状態"])
    c.write_csv("備品集計.csv", ["部署", "品目", "状態", "数量"], [[*k, v[0]] for k, v in sorted(acc.items())])


@task("B45")
def b45(c: Ctx):
    g = defaultdict(list)
    for r in c.csv("会議室予約.csv"):
        d = ymd(parse_date(r["日付"]))
        g[(r["会議室"], d)].append((r["予約ID"], parse_minutes(r["開始"]), parse_minutes(r["終了"])))
    rows = []
    for (room, d), items in g.items():
        items.sort(key=lambda x: natural_key(x[0]))
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a[1] < b[2] and b[1] < a[2]:   # 終了＝次の開始 は重複なし
                    rows.append([a[0], b[0], room, d])
    rows.sort(key=lambda x: (natural_key(x[0]), natural_key(x[1])))
    c.write_csv("予約重複.csv", ["予約ID1", "予約ID2", "会議室", "日付"], rows)
