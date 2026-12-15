"""索引・検証・レポートを、決まった順に一度で回す。CIが走らない置き場（ローカルのフォルダなど）で使う。

使い方:
  python3 tools/check.py                             # project/ の索引とレポートを作り直し、検証する
  python3 tools/check.py --root examples/sample-project
  python3 tools/check.py --check                     # 書かずに、生成物が入力と一致するかだけ確かめる（CIと同じ）
  python3 tools/check.py --strict                    # 警告もエラーとして扱う

順番：
  1. build_index  決定記録から decisions/index.csv を作り直す（--check なら一致を確かめる）
  2. validate     記録が互いに矛盾していないか、書かないものがないかを確かめる
  3. report       report/report.json と report.html を作り直す（--check なら一致を確かめる）

途中で失敗したら、そこで止める。検証に通らないときは、レポートを書かない。
終了コードは、すべて通れば0、どこかで止まれば1。
"""
import argparse
import pathlib
import sys

import build_index
import report
import validate
from common import DEFAULT_ROOT


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=pathlib.Path, default=DEFAULT_ROOT)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    root = ["--root", str(args.root)]
    check = ["--check"] if args.check else []
    steps = [
        ("索引", build_index.main, root + check),
        ("検証", validate.main, root + (["--strict"] if args.strict else [])),
        ("レポート", report.main, root + check),
    ]
    for name, run, step_args in steps:
        if run(step_args) != 0:
            print(f"止めた：{name}で失敗した。上のメッセージを直してから、もう一度回す。", file=sys.stderr)
            return 1
    print("すべて通った。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
