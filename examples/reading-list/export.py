"""選択した本のタイトルを一覧の順に出力する。"""

import json
import sys
from pathlib import Path

books = json.loads(Path(__file__).with_name("books.json").read_text(encoding="utf-8"))
selected = set(map(int, sys.argv[1:]))
for book in books:
    if book["id"] in selected:
        print(book["title"])
