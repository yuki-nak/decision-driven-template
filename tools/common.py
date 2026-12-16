"""ツールに共通の読み書き。標準ライブラリだけを使う。

プロジェクトのディレクトリ（既定は project/）は、次のファイルを持つ。

  decisions/dr-NNNN.md   決定記録（1件1ファイル。正本）
  decisions/index.csv    決定記録の一覧（生成物。tools/build_index.py）
  tasks.csv              決定から派生したタスクと、その実行結果（正本）。期限は問い（決定記録の due）に置く
  wbs.csv                成果物WBS（正本）。決定記録の affects は、この番号で書く
  plan.json              期限、ゲート、スプリント、QCDの制約、費用の上限（正本）
  costs.csv              費用の実績。外部の仕組み（会計、経費精算）の月ごとの合計を写す（正本。任意）
  gates/<ゲートID>.md     ゲートのまとめ（下書きは tools/gate.py）
  judgments.json         レポートの判断の欄（LLMが提案し、人間が確認する）
  report/report.json     レポートのデータ（生成物。tools/report.py）
  report/report.html     レポートの表示（生成物。tools/report.py）
"""
import csv
import hashlib
import io
import json
import pathlib
import re
import sys

# 出力をUTF-8にする（Windowsでパイプに流すと、既定はUTF-8でないため）
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

REPO = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO / "project"

DECISION_COLUMNS = [
    "id", "title", "wbs", "category", "status", "owner", "due", "decided_at",
    "decided_by", "recorded_by", "evidence", "supersedes", "affects",
    "ai_recommended", "followed_recommendation", "dialogue_before", "verify_at",
]
TASK_COLUMNS = ["id", "title", "dr", "status", "result", "result_ref", "ref"]
TASK_OPTIONAL = ["sprint"]  # なくても読める列。スプリントを使うときに足す
COST_COLUMNS = ["month", "item", "kind", "amount", "ref"]
COST_PER = ("month", "total")  # 費用の上限の単位：月額 ／ 総額
COST_KIND = ("capex", "opex")  # 設備投資（一度きりの支出） ／ 運用費（継続する支出）
WBS_COLUMNS = ["wbs", "title", "status", "questions", "file"]

DECISION_STATUS = ("open", "decided", "superseded")
CATEGORY = ("management", "design", "evaluation")
TASK_STATUS = ("todo", "doing", "done", "dropped")
WBS_STATUS = ("confirmed", "partial", "todo", "deferred")
GATE_STATUS = ("未", "通過", "範囲を絞って通過", "通過しない")
SPRINT_STATUS = ("未", "達成", "一部達成", "未達成")

# 値の末尾の「  # 注記」を取り除く項目（テンプレートの注記）。題などの文章はそのまま残す
_COMMENT_OK = set(DECISION_COLUMNS) - {"title"}


class InputError(Exception):
    """入力が読めない、または形が違う。"""


def frontmatter(path):
    """決定記録の先頭の --- で囲まれた部分を、辞書で返す。なければ、またはUTF-8で読めなければ None。
    先頭のBOM（エディタが付けることがある）は無視する。"""
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return None
    if not lines or lines[0] != "---":
        return None
    data = {}
    for line in lines[1:]:
        if line == "---":
            return data
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        if key in _COMMENT_OK:
            # 「値  # 注記」の注記と、値が空で「  # 注記」だけのものを取り除く
            value = "" if re.match(r"\s*#", value) else re.split(r"\s{2,}#", value)[0]
        data[key] = value.strip().strip('"')
    return None  # 閉じの --- がない


def list_value(value):
    """[A, B] や "A B" を ["A", "B"] にする。"""
    return [v for v in re.split(r"[\s,]+", value.strip().strip("[]")) if v]


def load_decision_files(root):
    """(ファイル名, frontmatter) の一覧を、ファイル名の順に返す。読むのは dr-NNNN.md だけ。
    それ以外の名前（同期の競合などでできた写し）は、正本ではないので読まない。"""
    return [(p.name, frontmatter(p)) for p in sorted((root / "decisions").glob("dr-*.md"))
            if re.fullmatch(r"dr-\d{4}\.md", p.name)]


def decision_row(fm, filename):
    row = {c: fm.get(c, "") for c in DECISION_COLUMNS}
    row["affects"] = " ".join(list_value(row["affects"]))
    row["file"] = filename
    return row


def csv_text(columns, rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return "﻿" + buf.getvalue()  # BOM付き。Excelでそのまま開ける


def read_csv(path, columns):
    path = pathlib.Path(path)
    if not path.exists():
        raise InputError(f"{path}: ファイルがない")
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            missing = [c for c in columns if c not in (reader.fieldnames or [])]
            if missing:
                raise InputError(f"{path}: 列が足りない（{', '.join(missing)}）")
            rows = []
            for n, r in enumerate(reader, start=2):
                if None in r:
                    raise InputError(f"{path}: {n}行目の列が多い（見出しは {len(reader.fieldnames)} 列）")
                rows.append({k: (v or "").strip() for k, v in r.items()})
            return rows
    except UnicodeDecodeError:
        raise InputError(f"{path}: UTF-8で読めない。表計算ソフトで保存したときは、"
                         "「CSV UTF-8」の形式で保存し直す") from None


def read_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise InputError(f"{path}: 読めない（{e}）")


def file_id(path):
    """入力の識別子（sha256の先頭12桁）。改行コードの違いは無視する。"""
    data = pathlib.Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:12]


def write_text(path, text):
    """改行をLFに揃えて、UTF-8で書く。OSによって生成物のバイト列が変わらないようにする。"""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def wbs_key(w):
    return [int(p) if p.isdigit() else p for p in w.split(".")]


def sprints_of(plan):
    """plan.json のスプリントの一覧。なければ空。"""
    return [s for s in plan.get("sprints") or [] if isinstance(s, dict)]


def sprint_at(date, sprints):
    """日付（YYYY-MM-DD）が期間（両端を含む）に入るスプリントのID。なければ空。"""
    if not date:
        return ""
    for s in sprints:
        if s.get("start", "") <= date <= s.get("end", "") and s.get("start") and s.get("end"):
            return s.get("id", "")
    return ""


def decision_sprint(d, sprints):
    """決定が属するスプリント。確定・覆されたものは decided_at、未決の問いは due で決まる。"""
    date = d.get("due", "") if d.get("status") == "open" else d.get("decided_at", "")
    return sprint_at(date, sprints)


def read_costs(root):
    """costs.csv の行。ファイルがなければ None（未記録）。"""
    path = pathlib.Path(root) / "costs.csv"
    return read_csv(path, COST_COLUMNS) if path.exists() else None


def cost_limit(plan):
    """plan.json の費用の上限。{"per": "month"|"total", "amount": 数, "kind": "capex"|"opex"|""} か、なければ None。
    kind を書けば、その種類の費用だけを上限と比べる（空ならすべて）。"""
    lim = plan.get("cost_limit") or {}
    if lim.get("per") in COST_PER and isinstance(lim.get("amount"), (int, float)) \
            and not isinstance(lim.get("amount"), bool) and lim.get("kind", "") in COST_KIND + ("",):
        return {"per": lim["per"], "amount": lim["amount"], "kind": lim.get("kind", "")}
    return None
