"""業務 B01〜B15（営業部・制作管理部）"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

from .core import (TaskError, Ctx, task, num, to_int, fmt, round_half_up, floor_dec, ceil_div, parse_date,
                   parse_param_date, ymd, join_ids, natural_key, require, group_sum)


@task("B01")
def b01(c: Ctx):
    req = c.xlsx("業務データ.xlsx", "見積依頼")
    price = {r["商品コード"]: r for r in c.xlsx("業務データ.xlsx", "商品単価")}
    rows = []
    for r in req:
        p = price.get(r["商品コード"])
        if p is None:
            raise TaskError(f"単価表にない商品コード: {r['商品コード']}（{r['見積番号']}）")
        qty, unit, disc = num(r["数量"]), num(p["税抜単価"]), num(r["値引率％"])
        net = floor_dec(qty * unit * (100 - disc) / 100)       # 税抜額：小数点以下切捨て
        tax = floor_dec(Decimal(net) * 10 / 100)                # 消費税：10％切捨て
        rows.append([r["見積番号"], r["顧客"], p["品名"], qty, net, tax, net + tax])
    c.write_csv("見積明細.csv", ["見積番号", "顧客", "品名", "数量", "税抜額", "税額", "税込額"], rows)


@task("B02", 基準日="2026-11-30", 経過日数以上=7)
def b02(c: Ctx):
    base = parse_date(c.params["基準日"])
    limit = int(c.params["経過日数以上"])
    rows = []
    for r in c.csv("見積台帳.csv"):
        if r["状態"] != "回答待ち":
            continue
        days = (base - parse_date(r["提出日"])).days
        if days >= limit:
            rows.append([r["見積番号"], r["顧客"], days, num(r["税抜額"])])
    rows.sort(key=lambda x: (-x[2], natural_key(x[0])))
    c.write_csv("督促一覧.csv", ["見積番号", "顧客", "経過日数", "税抜額"], rows)


def _fill(template: str, values: dict) -> str:
    def rep(m):
        key = m.group(1).strip()
        if key not in values:
            raise TaskError(f"テンプレートの {{{key}}} に対応する値がありません")
        return values[key]
    return re.sub(r"\{([^{}]+)\}", rep, template)


def _date_values(rec: dict) -> dict:
    """日付らしい値は YYYY-MM-DD に正規化する。"""
    out = {}
    for k, v in rec.items():
        if "日" in k and v:
            try:
                v = ymd(parse_date(v))
            except TaskError:
                pass
        out[k] = v
    return out


@task("B03")
def b03(c: Ctx):
    cust = {r["顧客ID"]: r for r in c.csv("顧客台帳.csv")}
    tpl = c.text("メール文面.txt").replace("\r\n", "\n")
    m = re.match(r"\s*件名[：:](.*?)\n本文[：:](.*)\Z", tpl, re.S)
    if not m:
        raise TaskError("メール文面.txt は『件名：』『本文：』の形式である必要があります")
    subj_t, body_t = m.group(1).strip(), m.group(2).rstrip("\n")
    rows = []
    for r in c.csv("納品予定.csv"):
        cu = cust.get(r["顧客ID"])
        if cu is None:
            raise TaskError(f"顧客台帳にない顧客ID: {r['顧客ID']}")
        vals = _date_values({**cu, **r})
        rows.append([cu["メール"], _fill(subj_t, vals), _fill(body_t, vals)])
    c.write_csv("メール下書き.csv", ["宛先", "件名", "本文"], rows)


@task("B04")
def b04(c: Ctx):
    acc = group_sum(c.xlsx("業務データ.xlsx", "活動記録"), ["担当", "活動種別"], lambda r: num(r["所要分"]))
    rows = [[k[0], k[1], v[0], v[1]] for k, v in sorted(acc.items())]
    c.write_csv("活動集計.csv", ["担当", "活動種別", "件数", "合計分"], rows)


@task("B05")
def b05(c: Ctx):
    groups = defaultdict(list)
    for r in c.csv("顧客一覧.csv"):
        tel = re.sub(r"[-－‐−‑ 　\t]", "", r["電話番号"])  # 半角・全角ハイフンと空白を除去
        if tel:
            groups[tel].append(r["登録ID"])
    rows = [[tel, len(ids), join_ids(ids)] for tel, ids in sorted(groups.items()) if len(ids) >= 2]
    c.write_csv("重複候補.csv", ["電話番号", "件数", "登録ID一覧"], rows)


@task("B06")
def b06(c: Ctx):
    rule = {r["品名"]: r["制作班"] for r in c.csv("担当ルール.csv")}
    teams = {t: [] for t in dict.fromkeys(rule.values())}
    for r in c.csv("制作依頼.csv"):
        if r["優先度"] == "保留":
            continue
        team = rule.get(r["品名"])
        if team is None:
            raise TaskError(f"担当ルールにない品名: {r['品名']}（{r['依頼ID']}）")
        teams[team].append(r)
    header = ["依頼ID", "顧客", "品名", "優先度", "希望日"]
    for team, items in teams.items():
        items.sort(key=lambda r: (0 if r["優先度"] == "至急" else 1, parse_date(r["希望日"]), natural_key(r["依頼ID"])))
        c.write_csv(f"{team}.csv", header, [[r[h] for h in header] for r in items])


@task("B07")
def b07(c: Ctx):
    acc = {}
    for r in c.csv("見積結果.csv"):
        if r["結果"] == "検討中":
            continue
        a = acc.setdefault(r["顧客"], [0, 0, Decimal(0)])
        a[0] += 1
        if r["結果"] == "受注":
            a[1] += 1
            a[2] += num(r["税抜額"])
    rows = [[k, a[0], a[1], round_half_up(Decimal(a[1]) * 100 / a[0], 1), a[2]] for k, a in sorted(acc.items()) if a[0] > 0]
    c.write_csv("受注率.csv", ["顧客", "確定件数", "受注件数", "受注率％", "受注税抜額"], rows)


@task("B08")
def b08(c: Ctx):
    rows = []
    for r in c.csv("ファイル管理表.csv"):
        d = parse_date(r["書類日付"]).strftime("%Y%m%d")
        new = f"{d}_{r['会社名']}_{r['種別']}_{to_int(r['連番']):03d}.pdf"
        rows.append([r["旧ファイル名"], new])
    c.write_csv("変更対応表.csv", ["旧ファイル名", "新ファイル名"], rows)


@task("B09", 経過日数=7)
def b09(c: Ctx):
    days = int(c.params["経過日数"])
    rows = []
    for r in c.csv("顧客接点.csv"):
        if r["フォロー要否"] != "要":
            continue
        d = parse_date(r["接点日"]) + dt.timedelta(days=days)
        if d.weekday() == 5:
            d += dt.timedelta(days=2)
        elif d.weekday() == 6:
            d += dt.timedelta(days=1)
        rows.append([r["接点ID"], r["顧客"], r["担当"], ymd(d)])
    c.write_csv("フォロー予定.csv", ["接点ID", "顧客", "担当", "予定日"], rows)


@task("B10", 箱あたり数量=500)
def b10(c: Ctx):
    per_box = int(c.params["箱あたり数量"])
    fee = {r["品名"]: r for r in c.csv("配送基本料.csv")}
    rows = []
    for r in c.csv("案件.csv"):
        f = fee.get(r["品名"])
        col = f"{r['便種']}基本料"
        if f is None or col not in f:
            raise TaskError(f"配送基本料が見つかりません: {r['品名']} / {r['便種']}")
        boxes = ceil_div(to_int(r["数量"]), per_box)
        rows.append([r["案件ID"], boxes, boxes * num(f[col])])
    c.write_csv("配送費.csv", ["案件ID", "箱数", "配送費"], rows)


@task("B11", 基準日="2026-11-25")
def b11(c: Ctx):
    base = parse_date(c.params["基準日"])
    rows = []
    for r in c.csv("案件進捗.csv"):
        if r["状態"] == "完了":
            continue
        due = parse_date(r["納期"])
        if due < base:
            rows.append([r["案件ID"], r["顧客"], r["品名"], r["状態"], (base - due).days])
    rows.sort(key=lambda x: (-x[4], natural_key(x[0])))
    c.write_csv("遅延一覧.csv", ["案件ID", "顧客", "品名", "状態", "遅延日数"], rows)


@task("B12")
def b12(c: Ctx):
    acc = {}
    for r in c.csv("制作指示.csv"):
        n = num(r["部数"])
        a = acc.setdefault(r["品名"], [Decimal(0), Decimal(0)])
        a[0] += n
        a[1] += n * (2 if "両" in r["印刷面"] else 1)
    c.write_csv("品名別面数.csv", ["品名", "合計部数", "印刷面数"], [[k, *v] for k, v in sorted(acc.items())])


@task("B13", 無料回数=2, 超過単価=3000)
def b13(c: Ctx):
    free, unit = int(c.params["無料回数"]), int(c.params["超過単価"])
    rows = []
    for r in c.csv("校正台帳.csv"):
        n = to_int(r["修正回数"])
        if r["校正状態"] == "校了" or n < 2:
            continue
        rows.append([r["案件ID"], r["顧客"], r["校正状態"], n, max(0, n - free) * unit])
    c.write_csv("超過確認.csv", ["案件ID", "顧客", "校正状態", "修正回数", "追加料金"], rows)


@task("B14")
def b14(c: Ctx):
    cap = {r["制作班"]: num(r["本日残容量分"]) for r in c.xlsx("業務データ.xlsx", "班別残容量")}
    acc = {k: [0, Decimal(0)] for k in cap}
    for r in c.xlsx("業務データ.xlsx", "制作予定"):
        if r["状態"] == "完了":
            continue
        a = acc.setdefault(r["制作班"], [0, Decimal(0)])
        a[0] += 1
        a[1] += num(r["予定作業分"])
    rows = []
    for k in sorted(acc, key=natural_key):
        cnt, mins = acc[k]
        cp = cap.get(k, Decimal(0))
        rows.append([k, cnt, mins, cp, max(Decimal(0), mins - cp)])
    c.write_csv("班別残工数.csv", ["制作班", "未完了件数", "残工数分", "本日残容量分", "超過分"], rows)


def _missing_items(c: Ctx, src: str, items: list[str], id_col: str, out: str):
    rows = []
    data = c.csv(src)
    require(data, items, src)
    for r in data:
        lack = [i for i in items if r[i] == "なし"]
        if lack:
            rows.append([r[id_col], r["顧客"], "・".join(lack)])
    c.write_csv(out, [id_col, "顧客", "不足項目"], rows)


@task("B15")
def b15(c: Ctx):
    _missing_items(c, "入稿状況.csv", ["原稿", "ロゴ", "仕様書"], "案件ID", "不足一覧.csv")
