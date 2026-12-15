"""段落の読取り、型検査、外部アンカー照合。Python 3.10+、外部コマンドは実行しない。"""

import argparse
import json
import re
import shlex
import sys
from pathlib import Path

# relation -> permitted target types, or an external namespace prefixed with /
SCHEMA = {
    "req": {"src": "/premise"},
    "bound": {"src": "/premise"},
    "assume": {"src": "/premise /repo /scratchpad"},
    "fact": {"src": "/repo /scratchpad", "answers": "ask"},
    "ask": {"needs": "assume"},
    "reject": {"conflicts": "req bound", "from": "fact"},
    "decide": {
        "meets": "req",
        "guards": "bound",
        "resolves": "cost",
        "needs": "assume",
        "from": "fact",
        "src": "/repo",
    },
    "cost": {"caused": "decide", "conflicts": "req bound", "from": "fact"},
    "accept": {"accepts": "cost", "src": "/premise"},
    "check": {"tests": "req bound /premise responsibility", "src": "/verify /repo"},
    "manual": {
        "tests": "req bound /premise responsibility ask assume",
        "src": "/premise /repo",
    },
}
REQUIRED = {
    "req": "src",
    "bound": "src",
    "fact": "src",
    "reject": "conflicts",
    "decide": "meets/guards/resolves",
    "cost": "caused",
    "accept": "accepts src",
    "check": "tests src",
    "manual": "tests/src",
}
DUTIES = {"meets", "guards", "resolves"}
ID = r"[a-zA-Z][a-zA-Z0-9_-]*"
AC = r"(?:BHV|DLV)-[1-9][0-9]*"


def markdown_blocks(raw, errors):
    lines = raw.splitlines()
    start, fence, hidden = None, None, set()
    for i, line in enumerate(lines + [""]):
        if fence:
            hidden.add(i)
            if re.fullmatch(r"\s*" + fence[0] + "{%d,}" % len(fence) + r"\s*", line):
                fence = None
            elif i == len(lines):
                errors.append(f"L{start + 1} コードフェンスが閉じていない")
                yield start, lines[start:], hidden
            continue
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        boundary = marker or re.match(r"^\s*(?:[-+*]|\d+[.)]|#{1,6})\s+", line)
        if start is not None and (
            not line.strip() or boundary or re.match(r"^\s*#{1,6}\s+", lines[start])
        ):
            yield start, lines[start:i], hidden
            start, hidden = None, set()
        if not line.strip():
            continue
        if start is None:
            start = i
        if marker:
            fence = marker[1]
            hidden.add(i)


def table_parts(line):
    """宣言とエスケープされた縦棒を残し、セルごとの本文と宣言を返す。"""
    cells = []
    at = 0
    for mark in re.finditer(r"@\{[^{}]*\}|\\.|\|", line):
        if mark[0] == "|":
            cells.append(line[at : mark.start()])
            at = mark.end()
    cells.append(line[at:])
    if not cells[0].strip():
        cells.pop(0)
    if cells and not cells[-1].strip():
        cells.pop()
    for col, cell in enumerate(cells, 1):
        # 一つのセルに別々の文がある場合も、各宣言は直前の本文にだけ属する。
        start = 0
        for tag in re.finditer(r"@\{[^{}]+\}", cell):
            if "@{" in cell[tag.end() :]:
                yield col, cell[start : tag.end()].strip()
                start = tag.end()
        if cell[start:].strip():
            yield col, cell[start:].strip()


def units(raw, errors):
    for start, lines, hidden in markdown_blocks(raw, errors):
        s = "\n".join(lines)
        visible = "\n".join(
            "x" * len(t) if i in hidden else t for i, t in enumerate(lines, start)
        )
        if (
            not hidden
            and len(lines) > 1
            and "|" in lines[1]
            and re.fullmatch(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*", lines[1])
        ):
            for row, line in enumerate(lines):
                if row == 1:
                    continue
                for col, part in table_parts(line):
                    yield start + row, part, part, col
        else:
            yield start, s, visible, None


def parse(raw):
    blocks, nodes, errors = [], {}, []
    for start, s, visible, col in units(raw, errors):
        line = start + 1
        b = {"text": s, "line": line, "end": line + s.count("\n")}
        if col is not None:
            b["cell"] = col
        blocks.append(b)
        if "@{" not in visible:
            continue
        tag = re.fullmatch(r"(.+?)\s*@\{([^{}]+)\}\s*", visible, re.S)
        if not tag or "@{" in tag[1] or not tag[1].strip() or tag[1].startswith("#"):
            errors.append(f"L{line} 段落末に定義を一つ置く")
            continue
        b["text"] = s[: tag.end(1)].rstrip()
        body = tag[2].replace(r"\|", "|") if col is not None else tag[2]
        words = [x.split() for x in body.split("|")]
        if len(words[0]) != 2 or not re.fullmatch(ID, words[0][1]):
            errors.append(f"L{line} 定義の形式")
            continue
        kind, key = words[0]
        if kind not in SCHEMA or key in nodes:
            errors.append(f"L{line} 未知の型またはID重複 {kind} {key}")
            continue
        b["id"] = key
        node = nodes[key] = dict(b, kind=kind, links=[])
        for pair in words[1:]:
            if len(pair) != 2 or pair[0] not in SCHEMA[kind] or pair in node["links"]:
                errors.append(f"L{line} {key} 不正または重複した関係 {pair}")
            else:
                node["links"].append(pair)
    if not nodes:
        errors.append("定義がない")
    return blocks, nodes, errors


def anchors(raw):
    items = {}
    fence = None
    for i, line in enumerate(raw.splitlines(), 1):
        if re.match(r"^\s*(```|~~~)", line):
            mark = line.strip()[:3]
            if not fence:
                fence = mark
            elif mark == fence:
                fence = None
            continue
        m = re.match(rf"^\s*[-*] +({AC}):\s*(.+)", line)
        if m and not fence:
            if m[1] in items:
                raise ValueError("受入条件の重複 " + m[1])
            items[m[1]] = {"line": i, "title": m[2]}
    if not items:
        raise ValueError("受入条件を読み取れない")
    return items


def checks(raw):
    """対応するシェルの小さな部分集合から check の先頭引数だけを展開する。"""
    items = {}
    loop = None
    function = False
    for i, line in enumerate(raw.splitlines(), 1):
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        if function:
            if t == "}":
                function = False
            continue
        if re.fullmatch(r"\w+\(\)\s*\{(?:\s*#.*)?", t):
            function = True
            continue
        if t.startswith("for "):
            m = re.fullmatch(r"for (\w+) in (.+);\s*do", t)
            if not m or loop:
                raise ValueError(f"L{i} 未対応のループ")
            seq = re.fullmatch(r"\$\(seq (\d+) (\d+)\)", m[2])
            if seq:
                a, b = map(int, seq.groups())
                if b < a or b - a > 10000:
                    raise ValueError(f"L{i} seq 範囲")
                values = list(map(str, range(a, b + 1)))
            elif re.fullmatch(r"\d+(?: +\d+)*", m[2]):
                values = m[2].split()
            else:
                raise ValueError(f"L{i} 未対応の反復値")
            loop = m[1], values
            continue
        if t == "done":
            if not loop:
                raise ValueError(f"L{i} done")
            loop = None
            continue
        if not re.match(r"check\s", t):
            if re.search(r"(?:^|[;&|]\s*|\bthen\s+)check\s", t):
                raise ValueError(f"L{i} 複合コマンド内の check")
            continue
        args = shlex.split(t, comments=True)
        if len(args) < 3:
            raise ValueError(f"L{i} check の引数不足")
        label = args[1]
        labels = [label]
        if "$" in label and not t.split(None, 1)[1].startswith("'"):
            if not loop:
                raise ValueError(f"L{i} 動的な検査名")
            var, values = loop
            labels = [
                re.sub(r"\$(?:\{" + var + r"\}|" + var + r"\b)", v, label)
                for v in values
            ]
            if any("$" in s for s in labels):
                raise ValueError(f"L{i} 未知の変数")
        for title in labels:
            m = re.match(rf"^({AC})(?=:|$)", title)
            if m:
                items.setdefault(m[1], []).append({"line": i, "title": title})
    if loop or function or not items:
        raise ValueError("検査一覧を確定できない")
    return items


TEMP_UNAVAILABLE = "一時領域なし（実在照合スキップ）"


def scratchpad_unavailable(root):
    # 未設定は設定ミス、消去済みのルートだけを未照合扱いにする。
    if root is None:
        return False
    root = Path(root)
    if not root.exists():
        return not root.is_symlink()
    return root.is_dir() and not any(root.iterdir())


def valid_reference(name):
    path, sep, span = name.partition("#")
    if (
        not path
        or Path(path).is_absolute()
        or any(part in ("", ".", "..") for part in path.split("/"))
    ):
        return False
    if not sep:
        return True
    match = re.fullmatch(r"L(\d+)(?:-L(\d+))?", span)
    return bool(match and 1 <= int(match[1]) <= int(match[2] or match[1]))


def file_exists(root, name):
    path, _, lines = name.partition("#")
    base = Path(root).resolve()
    p = (base / path).resolve()
    if Path(path).is_absolute() or not p.is_relative_to(base) or not p.is_file():
        return False
    return "#" not in name or valid_lines(lines, len(p.read_bytes().splitlines()))


def valid_lines(s, size):
    m = re.fullmatch(r"L(\d+)(?:-L(\d+))?", s)
    return bool(m and 1 <= int(m[1]) <= int(m[2] or m[1]) <= size)


def analyze(raw, premise=None, verify=None, roots=None):
    blocks, nodes, errors = parse(raw)
    issues = []
    data = dict(
        blocks=blocks,
        nodes=nodes,
        errors=errors,
        issues=issues,
        edges=[],
        sources=[],
        duties={},
        waiting=[],
        open=[],
        assumptions={},
        untouched=[],
        noCheck=[],
        unverified=[],
    )
    external = premise is not None and verify is not None
    ac = anchors(premise) if external else {}
    vc = checks(verify) if external else {}
    data.update(external=external, premise=ac, verify=vc)
    used = set()
    linked = set()
    valid = {k: [] for k in nodes}
    skip_temp = external and scratchpad_unavailable((roots or {}).get("scratchpad"))

    def issue(k, code, detail):
        issues.append(dict(id=k, code=code, detail=detail))

    def targets(k, role):
        return [b for r, b in valid[k] if r == role]

    def incoming(k, role):
        return [a for a in nodes if k in targets(a, role)]

    def error(k, msg):
        errors.append(f"L{nodes[k]['line']} {k} {msg}")

    for k, n in nodes.items():
        kind = n["kind"]
        for role, b in n["links"]:
            allowed = SCHEMA[kind][role].split()
            if role == "src":
                skipped = False
                ns, _, name = b.partition("/")
                ok = bool(name and "/" + ns in allowed)
                if ns in ("premise", "verify"):
                    if ns == "premise" and re.fullmatch(r"L\d+(?:-L\d+)?", name):
                        ok &= not external or valid_lines(
                            name, len(premise.splitlines())
                        )
                    else:
                        ok &= bool(re.fullmatch(AC, name))
                        ok &= not external or name in (ac if ns == "premise" else vc)
                        if ok and ns == "premise":
                            used.add(name)
                elif ok and external:
                    skipped = ns == "scratchpad" and skip_temp
                    if skipped:
                        ok = valid_reference(name)
                    else:
                        ok = bool(
                            roots and ns in roots and file_exists(roots[ns], name)
                        )
                data["sources"].append(
                    dict(
                        id=k,
                        src=b,
                        status=(
                            "不正"
                            if not ok
                            else TEMP_UNAVAILABLE
                            if skipped
                            else "実在"
                            if external
                            else "未照合"
                        ),
                    )
                )
                if not ok:
                    error(k, "出典の型または参照先 " + b)
                    continue
            elif role == "tests" and b.startswith("premise/"):
                name = b[8:]
                if (
                    "/premise" not in allowed
                    or not re.fullmatch(AC, name)
                    or (external and name not in ac)
                ):
                    error(k, "検証対象の受入条件 " + b)
                    continue
                used.add(name)
                data["edges"].append([k, role, b])
            elif role == "tests" and "." in b:
                # 責務の実在は全定義の型検査後に調べる。
                continue
            elif b not in nodes or nodes[b]["kind"] not in allowed:
                error(k, f"参照切れまたは型違反 {role} {b}")
                continue
            else:
                data["edges"].append([k, role, b])
                if role in DUTIES:
                    data["duties"][f"{k}.{role}.{b}"] = []
            valid[k].append([role, b])

    for k, n in nodes.items():
        for r, b in n["links"]:
            if r != "tests" or "." not in b:
                continue
            if b not in data["duties"]:
                error(k, "定義されていない責務 " + b)
                continue
            valid[k].append([r, b])
            data["edges"].append([k, r, b])
        kind = n["kind"]
        for choice in REQUIRED.get(kind, "").split():
            if not any(targets(k, r) for r in choice.split("/")):
                issue(k, "不足", choice)
        if kind == "cost" and len(targets(k, "caused")) > 1:
            error(k, "発生元は一つ")
        if kind == "check":
            ids = [s[7:] for s in targets(k, "src") if s.startswith("verify/")]
            if not ids:
                issue(k, "検査先なし", "verify/ID")
                continue
            if targets(k, "tests"):
                linked.update(ids)
        if kind in ("manual", "check"):
            for b in targets(k, "tests"):
                if b in data["duties"]:
                    data["duties"][b].append(k)

    for k, n in nodes.items():
        kind = n["kind"]
        if kind == "cost":
            solved = incoming(k, "resolves")
            accepted = [a for a in incoming(k, "accepts") if targets(a, "src")]
            if solved and accepted:
                error(k, "解消と受容が重複")
            if not solved and not accepted:
                data["waiting"].append(k)
                issue(k, "要判断", "解消・受容の記載なし")
        if kind in ("req", "bound", "ask"):
            role = {"req": "meets", "bound": "guards", "ask": "answers"}[kind]
            answers = incoming(k, role)
            if kind == "ask":
                answers = [a for a in answers if targets(a, "src")]
            if not answers:
                data["open"].append(k)
                issue(k, "未解決", role)
        if kind == "assume":
            data["assumptions"][k] = incoming(k, "needs")
            issue(k, "確認待ち", "依存元 " + ", ".join(incoming(k, "needs")))
        if kind == "ask" and not incoming(k, "tests"):
            issue(k, "確認手順なし", "tests")
        if kind == "decide":
            for cost in targets(k, "resolves"):
                if k in targets(cost, "caused"):
                    error(k, "自分の代償を自己解消 " + cost)
    # 解消先の代償を介して、自分の決定へ戻る循環を検出する。
    seen = set()

    def walk(k, path):
        if k in path:
            error(k, "解消の循環 " + " → ".join(path[path.index(k) :] + [k]))
        elif k not in seen:
            seen.add(k)
            for cost in targets(k, "resolves"):
                for parent in targets(cost, "caused"):
                    if parent != k:
                        walk(parent, path + [k])

    for k in nodes:
        if nodes[k]["kind"] == "decide":
            walk(k, [])
    for key, v in data["duties"].items():
        if not v:
            issue(key.split(".")[0], "責務の検証未接続", key)
    if external:
        data["untouched"] = [i for i in ac if i not in used]
        data["noCheck"] = [i for i in ac if i not in vc]
        data["unverified"] = [i for i in ac if i in used and i not in linked]
        data["orphanChecks"] = [i for i in vc if i not in ac]
    return data


def load_config(config):
    settings = json.loads(config.read_text())
    project = settings.pop("project", {})
    return {k: config.parent / v for k, v in settings.items()}, project


def run(config):
    paths, _ = load_config(config)
    return analyze(
        "\n".join(
            paths[k].read_text()
            for k in ("manuscript", "requirements", "validation")
            if k in paths
        ),
        paths["premise"].read_text(),
        paths["verify"].read_text(),
        roots=paths,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument(
        "config", type=Path, nargs="?", default=Path(__file__).with_name("入力.json")
    )
    cli.add_argument("--graph", type=Path, help="原稿単体を検査")
    cli.add_argument("--strict", action="store_true")
    opt = cli.parse_args()
    d = analyze(opt.graph.read_text()) if opt.graph else run(opt.config)
    print(json.dumps(d, ensure_ascii=False, indent=2))
    if d["errors"]:
        sys.exit(1)
    if opt.strict and (
        d["issues"] or d["untouched"] or d["unverified"] or d.get("orphanChecks")
    ):
        sys.exit(2)
