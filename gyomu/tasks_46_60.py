"""業務 B46〜B60（総務人事部・情報システム部・ファイル変換系）"""
from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from decimal import Decimal

from .core import (TaskError, Ctx, task, num, to_int, nfkc, parse_date, ymd, natural_key, read_text, read_csv,
                   group_sum)
from .tasks_01_15 import _fill, _date_values


@task("B46")
def b46(c: Ctx):
    tpl = c.text("連絡文テンプレート.txt").replace("\r\n", "\n").rstrip("\n")
    rows = [[r["社員ID"], _fill(tpl, _date_values(r))] for r in c.csv("人事変更.csv")]
    c.write_csv("人事連絡.csv", ["社員ID", "連絡文"], rows)


@task("B47")
def b47(c: Ctx):
    rows = []
    for r in c.csv("事務用品在庫.csv"):
        stock, std = num(r["現在庫"]), num(r["基準在庫"])
        if stock < std:
            rows.append([r["品目ID"], r["品名"], std - stock])
    c.write_csv("補充一覧.csv", ["品目ID", "品名", "補充数量"], rows)


@task("B48")
def b48(c: Ctx):
    rows = []
    for r in c.csv("端末台帳.csv"):
        reasons = []
        if re.sub(r"\s", "", nfkc(r["OS"])).lower() == "windows10":
            reasons.append("OS更新")
        if r["社内必須パッチ"] in ("未適用", "確認中"):
            reasons.append("パッチ確認")
        if reasons:
            rows.append([r["端末ID"], r["部署"], "・".join(reasons)])
    c.write_csv("更新対象.csv", ["端末ID", "部署", "理由"], rows)


@task("B49")
def b49(c: Ctx):
    order = {"高": 0, "中": 1, "低": 2}
    rows = [r for r in c.csv("問い合わせ.csv")
            if r["状態"] != "完了" and (r["優先度"] == "高" or r["分類"] == "障害")]
    rows.sort(key=lambda r: (order.get(r["優先度"], 9), natural_key(r["受付ID"])))
    header = ["受付ID", "部署", "分類", "状態", "優先度"]
    c.write_csv("優先対応.csv", header, [[r[h] for h in header] for r in rows])


@task("B50")
def b50(c: Ctx):
    retired = {r["社員ID"] for r in c.csv("社員台帳.csv") if r["在籍状態"] == "退職"}
    rows = [[r["社員ID"], r["システム"], r["アカウント状態"]] for r in c.csv("アカウント.csv")
            if r["社員ID"] in retired and r["アカウント状態"] == "有効"]
    rows.sort(key=lambda x: (natural_key(x[0]), x[1]))
    c.write_csv("停止確認.csv", ["社員ID", "システム", "アカウント状態"], rows)


def _kv_lines(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*([^:：]+?)\s*[:：]\s*(.*?)\s*$", line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2)
    return out


@task("B51")
def b51(c: Ctx):
    folder = c.path("受信メール")
    rows = []
    for p in sorted(folder.glob("*.txt"), key=lambda x: natural_key(x.name)):
        kv = _kv_lines(read_text(p))
        m = re.match(r"(.+?)(?:様)?から", kv.get("件名", ""))
        if not m:
            raise TaskError(f"{p.name}: 件名から会社名を読み取れません")
        missing = [k for k in ("受付番号", "商品", "数量", "希望納期", "依頼区分") if k not in kv]
        if missing:
            raise TaskError(f"{p.name}: 項目がありません {missing}")
        rows.append([kv["受付番号"], m.group(1).strip(), kv["商品"], num(kv["数量"]),
                     ymd(parse_date(kv["希望納期"])), kv["依頼区分"]])
    rows.sort(key=lambda x: natural_key(x[0]))
    c.write_csv("受付台帳.csv", ["受付番号", "会社名", "商品", "数量", "希望納期", "依頼区分"], rows)


@task("B52")
def b52(c: Ctx):
    tpl_path = c.path("納品明細テンプレート.html")
    raw = tpl_path.read_bytes()
    tpl = raw.decode("utf-8-sig")
    for r in c.csv("納品予定.csv"):
        vals = {k: html.escape(v, quote=False) for k, v in _date_values(r).items()}
        c.write_text(f"{r['納品番号']}.html", _fill(tpl, vals))


@task("B53")
def b53(c: Ctx):
    data = json.loads(c.text("受注データ.json"))
    rows = []
    for o in data.get("orders", []):
        for it in o.get("items", []):
            rows.append([o["order_id"], o["customer"], it["line_no"], it["product_code"], it["qty"]])
    c.write_csv("制作明細.csv", ["受注ID", "顧客", "行番号", "商品コード", "数量"], rows)


@task("B54")
def b54(c: Ctx):
    header = ["案件ID", "班", "工程", "日付", "作業分"]
    allrows = []
    for p in sorted(c.path("日報").glob("*.csv"), key=lambda x: natural_key(x.name)):
        allrows.extend(read_csv(p))
    allrows.sort(key=lambda r: (natural_key(r["案件ID"]), r["日付"], r["班"]))
    c.write_csv("統合日報.csv", header, [[r[h] for h in header] for r in allrows])
    acc = group_sum(allrows, ["班", "工程"], lambda r: num(r["作業分"]))
    c.write_csv("班別工程集計.csv", ["班", "工程", "合計作業分"], [[k[0], k[1], v[1]] for k, v in sorted(acc.items())])


@task("B55")
def b55(c: Ctx):
    detail = []
    for line in c.text("検品機.log").splitlines():
        kv = dict(m.groups() for m in re.finditer(r"(\w+)=([^|]*?)\s*(?=\||$)", line))
        if kv.get("result", "").upper() == "FAIL":
            detail.append([kv.get("machine", ""), kv.get("id", ""), kv.get("reason", "")])
    c.write_csv("不良明細.csv", ["機械ID", "記録ID", "理由"], detail)
    acc = defaultdict(int)
    for m, _, reason in detail:
        acc[(m, reason)] += 1
    c.write_csv("不良集計.csv", ["機械ID", "理由", "件数"], [[k[0], k[1], v] for k, v in sorted(acc.items())])


@task("B56")
def b56(c: Ctx):
    src = c.path("元伝票")
    for r in c.csv("変更対象.csv"):
        f = src / r["旧ファイル名"]
        if not f.exists():
            raise TaskError(f"元伝票がありません: {r['旧ファイル名']}")
        c.copy_file(f, f"{r['便']}/{r['配送ID']}.txt")


@task("B57")
def b57(c: Ctx):
    root = ET.fromstring(c.text("仕入請求.xml"))
    rows = []
    for inv in root.iter("invoice"):
        def get(k):
            v = inv.get(k)
            if v is None:
                e = inv.find(k)
                v = e.text if e is not None and e.text else ""
            return v.strip()
        rows.append([get("id"), get("vendor"), parse_date(get("date")).strftime("%Y%m%d"), num(get("amount"))])
    c.write_csv("会計取込.csv", ["伝票番号", "仕入先", "請求日", "金額"], rows)


@task("B58")
def b58(c: Ctx):
    people = {}
    files = sorted(c.inp.glob("回答票*.txt"), key=lambda x: natural_key(x.name))
    if not files:
        raise TaskError("回答票*.txt が見つかりません")
    for p in files:
        for block in re.split(r"\n\s*\n", read_text(p).replace("\r\n", "\n")):
            kv = _kv_lines(block)
            if "社員番号" not in kv:
                continue
            people[kv["社員番号"]] = [kv["社員番号"], kv.get("氏名", ""), kv.get("所属", ""), kv.get("健康診断希望", "")]
    rows = sorted(people.values(), key=lambda x: natural_key(x[0]))
    c.write_csv("希望名簿.csv", ["社員番号", "氏名", "所属", "希望時間"], rows)
    acc = defaultdict(int)
    for r in rows:
        acc[(r[2], r[3])] += 1
    c.write_csv("部署別人数.csv", ["所属", "希望時間", "人数"], [[k[0], k[1], v] for k, v in sorted(acc.items())])


@task("B59", 容量不足率未満=10)
def b59(c: Ctx):
    th = num(c.params["容量不足率未満"])
    mon = {}
    for m in json.loads(c.text("監視結果.json")):
        mon[m["device"]] = num(m["used_gb"])
    rows = []
    for r in c.csv("端末一覧.csv"):
        cap = num(r["容量GB"])
        if r["端末ID"] not in mon:
            rows.append([r["端末ID"], r["部署"], "", "未取得"])
            continue
        free = cap - mon[r["端末ID"]]
        if free * 100 < cap * th:
            rows.append([r["端末ID"], r["部署"], free, "容量不足"])
    c.write_csv("監視一覧.csv", ["端末ID", "部署", "空き容量GB", "区分"], rows)


@task("B60", 基準日="2026-11-30", 要確認日数以上=3)
def b60(c: Ctx):
    base = parse_date(c.params["基準日"])
    lim = int(c.params["要確認日数以上"])
    last = {}
    for r in c.csv("バックアップ記録.tsv"):
        last.setdefault(r["対象"], None)
        if r["結果"] == "成功":
            d = parse_date(r["実行日"])
            if last[r["対象"]] is None or d > last[r["対象"]]:
                last[r["対象"]] = d
    rows = []
    for k, d in last.items():
        if d is None:
            rows.append([k, "", "", "成功なし"])
        else:
            days = (base - d).days
            rows.append([k, ymd(d), days, "要確認" if days >= lim else "正常"])
    c.write_csv("バックアップ状況.csv", ["対象", "最終成功日", "経過日数", "区分"], rows)
