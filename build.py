"""python3 -B build.py で原文の一致とABLの接続を検査し、HTMLを更新する。"""

import argparse
import json
import re
import subprocess
from hashlib import sha256
from html import escape
from pathlib import Path
from abl import run, load_config, TEMP_UNAVAILABLE

root = Path(__file__).resolve().parent
cli = argparse.ArgumentParser(description="原文とABLの接続を照合してHTMLを生成する")
cli.add_argument("config", type=Path, nargs="?", default=root / "入力.json")
cli.add_argument("--out", type=Path, default=root, help="出力ディレクトリ")
args = cli.parse_args()
config = args.config.resolve()
args.out.mkdir(parents=True, exist_ok=True)
paths, project = load_config(config)
original = paths["premise"].parent
premise = paths["premise"].read_text()
plan = (original / "plan.md").read_text()
plan_heading = paths["validation"].read_text().splitlines()[0]
plan_section = re.search(
    "^" + re.escape(plan_heading) + r"\n.*?(?=\n\n## |\n?\Z)", plan, re.S | re.M
)
if not plan_section:
    raise ValueError("plan.md に見出しがない " + plan_heading)
plan_start = plan.count("\n", 0, plan_section.start()) + 1
docs = {
    "reader": paths["manuscript"],
    "request": paths["requirements"],
    "methods": paths["validation"],
}
texts = {k: p.read_text() for k, p in docs.items()}
marker = re.compile(r" @\{[a-z]+ ([A-Za-z][\w-]*)(?: [^{}\n]*)?\}")
for k, expected in zip(
    docs, [(original / "design.md").read_text(), premise, plan_section[0] + "\n"]
):
    if marker.sub("", texts[k]) != expected:
        raise ValueError(f"{docs[k].name} からマーカーを除いた本文が原文と異なる")

d = run(config)
if d["errors"]:
    raise SystemExit(d["errors"])
nodes = d["nodes"]
issues = {i["id"]: i["code"] for i in d["issues"]}
for a, r, b in d["edges"]:
    if r == "accepts":
        issues[b] = "織込み済み"
    if r == "resolves":
        issues[b] = "解消済み"

# 案件で指定された場合のみ、着手前のツリーと許可された出典を照合する。
allowed = project.get("allowedSources")
repo_refs = {
    x["src"][5:].partition("#")[0] for x in d["sources"] if x["src"].startswith("repo/")
}
if allowed is not None and repo_refs - set(allowed):
    raise ValueError(repo_refs - set(allowed))
if project.get("base"):
    for path in repo_refs:
        subprocess.run(
            [
                "git",
                "-C",
                paths["repo"],
                "cat-file",
                "-e",
                project["base"] + ":" + path,
            ],
            check=True,
        )

labels = dict(
    req="要求",
    bound="境界",
    assume="前提",
    ask="問い",
    fact="調査",
    reject="除外",
    decide="決定",
    cost="代償",
    accept="織込み済み",
    check="自動検査",
    manual="人手確認",
)


def targets(n, r):
    return [x for rel, x in n["links"] if rel == r]


def anchors(n):
    if n["kind"] == "decide":
        keys = targets(n, "meets") + targets(n, "guards")
        return sorted(
            {t for k in keys for t in anchors(nodes[k])},
            key=lambda t: int(t.split("-")[1]),
        )
    return list(
        dict.fromkeys(
            t.split("/")[1]
            for r, t in n["links"]
            if r in ("src", "tests")
            and re.fullmatch(r"(?:premise|verify)/(?:BHV|DLV)-\d+", t)
        )
    )


def plain(s):
    return re.sub(r"^[-*] |`", "", s.strip())


offset = 0
for doc, raw in texts.items():
    lines = raw.splitlines()
    section = ""
    for i, line in enumerate(lines, 1):
        if line.startswith("## "):
            section = line[3:]
        for m in marker.finditer(line):
            key = m[1]
            n = nodes[key]
            if n["line"] != offset + i:
                raise ValueError((key, i, n["line"]))
            name = (
                plain(marker.sub("", line).split("|")[1])
                if doc == "reader" and line.startswith("|") and "@{decide " in line
                else ""
            )
            n.update(
                doc=doc,
                file=docs[doc].name,
                local=i,
                section=section,
                subject=name,
                label=labels[n["kind"]],
                plain=plain(n["text"]),
                raw=m[0].strip(),
                status=issues.get(key, ""),
                ac=anchors(n),
            )
    offset += len(lines) + 1
for key, n in nodes.items():
    if "doc" not in n:
        raise ValueError(key)
    if n["kind"] == "decide":
        n["pending"] = [t for t in targets(n, "needs") if t in d["assumptions"]]
    if n["kind"] == "cost":
        n["ac"] = nodes[targets(n, "caused")[0]]["ac"]
    if n["kind"] == "manual":
        n["ac"] = list(
            dict.fromkeys(
                n["ac"]
                + [
                    ac
                    for t in targets(n, "tests")
                    if "." in t
                    for ac in anchors(nodes[t.split(".")[-1]])
                ]
            )
        )


def button(key, unique=True):
    n = nodes[key]
    kind = n["kind"]
    label = n["label"]
    if n["status"]:
        label = {
            "要判断": "代償の判断",
            "確認待ち": "前提の確認",
            "未解決": "未解決事項",
        }.get(n["status"], label + " · " + n["status"])
    if kind in ("decide", "reject", "check", "manual", "accept", "req", "bound"):
        ids = n["ac"] or [a for k in targets(n, "conflicts") for a in nodes[k]["ac"]]
        if ids:
            label += "　" + " / ".join(ids)
    if n.get("pending"):
        label += " · 前提の確認"
    if kind == "decide":
        if targets(n, "resolves"):
            label += " · 代償を解消"

    identity = f'id="ref-{key}"' if unique else ""
    return f'<button {identity} class="mark {kind}" data-node="{key}" data-state="{n["status"]}">{escape(label)}</button>'


def marked(s, unique=True):
    return marker.sub(lambda m: " " + button(m[1], unique) + " ", s)


def markdown(s):
    s = re.sub(r"\A---\n.*?\n---\n", "", s, flags=re.S)
    doc = subprocess.run(
        [
            "pandoc",
            "-f",
            "gfm+raw_html",
            "-t",
            "html5",
            "--wrap=none",
            "--no-highlight",
        ],
        input=s,
        text=True,
        check=True,
        capture_output=True,
    ).stdout
    doc = re.sub(r"<colgroup>.*?</colgroup>", "", doc, flags=re.S)
    return doc.replace("<table>", '<div class="table"><table>').replace(
        "</table>", "</table></div>"
    )


def inline(s):
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(s))


html = markdown(marked(texts["reader"]))
graphs = re.findall(r"^```mermaid\n(.*?)\n```$", texts["reader"], re.M | re.S)
graph = graphs[0] if graphs else None
options = (root / "図の設定.json").read_text() if graph else "{}"
if graph:
    svg = (config.parent / "全体構成.svg").read_text()
    if not svg.startswith(
        "<!-- " + sha256((graph + options).encode()).hexdigest() + " -->"
    ):
        raise ValueError("全体構成.svg と原文の図が一致しない")
    html = re.sub(
        r'<pre class="mermaid">.*?</pre>',
        lambda m: (
            '<figure><figcaption>Mermaid<button id="zoom">拡大 ↗</button></figcaption><div id="chart">'
            + svg
            + "</div></figure>"
        ),
        html,
        count=1,
        flags=re.S,
    )
chapters = re.findall(r"^## (.*)$", texts["reader"], re.M)
parts = re.split(r"<h2[^>]*>.*?</h2>", html)[1:]
assert len(parts) == len(chapters) and (not graph or 'id="chart"' in html)
toc = []
sections = []
for i, (title, part) in enumerate(zip(chapters, parts)):
    toc.append(f'<a href="#s{i}"><span>{i + 1:02}</span>{escape(title)}</a>')
    sections.append(f'<section id="s{i}"><h2>{escape(title)}</h2>{part}</section>')

# 原本のGiven / When / Thenを使う。シナリオや例を追加・推定しない。
lines = premise.splitlines()
verify = paths["verify"].read_text().splitlines()
methods = texts["methods"].splitlines()
code = {}
audit = []
extra_lines = {}
for key, pattern in project.get("additionalChecks", {}).items():
    if key not in nodes or nodes[key]["kind"] != "check" or not pattern:
        raise ValueError("検査項目の指定が不正 " + key)
    matches = [
        i
        for i, t in enumerate(verify, 1)
        if t.lstrip().startswith("check ") and pattern in t
    ]
    if len(matches) != 1:
        raise ValueError(f"{key} の追加検査が一意に決まらない")
    extra_lines[key] = matches[0]


def excerpt(rows, a, b):
    return "\n".join(f"{i:>3}  {rows[i - 1]}" for i in range(a, b + 1))


for v, items in d["verify"].items():
    code["verify/" + v] = "\n".join(
        excerpt(verify, t["line"], t["line"]) for t in items
    )
for x in d["sources"]:
    t = x["src"]
    if t.startswith("premise/L"):
        bounds = t[9:].split("-L")
        code[t] = excerpt(lines, int(bounds[0]), int(bounds[-1]))
for ac, item in d["premise"].items():
    line = item["line"]
    steps = []
    for row in lines[line:]:
        m = re.match(r"^\s+- (Given|When|Then): (.+)$", row)
        if not m:
            break
        steps.append(m.groups())
    code["premise/" + ac] = excerpt(lines, line, line + len(steps))
    behavior = ""
    if ac.startswith("BHV-"):
        if [r for r, _ in steps] != ["Given", "When", "Then"]:
            raise ValueError(ac)
        behavior = (
            '<div class="behavior"><div class="case"><b>Scenario:</b> '
            + inline(item["title"])
            + "</div>"
        )
        behavior += (
            "".join(
                f'<div class="step"><b>{k}</b><span>{inline(v)}</span></div>'
                for k, v in steps
            )
            + "</div>"
        )
    decisions = [k for k, n in nodes.items() if n["kind"] == "decide" and ac in n["ac"]]
    checks = [
        k
        for k, n in nodes.items()
        if n["kind"] in ("check", "manual") and ac in n["ac"]
    ]
    rownums = sorted(
        {nodes[k]["local"] for k in checks if nodes[k]["doc"] == "methods"}
    )
    content = ""
    for i in rownums:
        row = methods[i - 1]
        method = (
            row.split("|", 2)[2].rsplit("|", 1)[0].strip()
            if row.startswith("|")
            else row
        )
        method = marker.sub(
            lambda m: " " + button(m[1], False) + " " if m[1] in checks else "", method
        )
        content += (
            f'<div class="method"><small>plan.md　L{plan_start + i - 1}</small>'
            + markdown(method)
            + "</div>"
        )
    ids = list(d["verify"].get(ac, []))
    ids += [
        dict(line=i)
        for i in {extra_lines[k] for k in checks if k in extra_lines}
        if i not in {t["line"] for t in ids}
    ]
    ids.sort(key=lambda t: t["line"])
    cmds = "".join(
        f'<div class="cmd"><b>L{t["line"]}</b><code>{escape(verify[t["line"] - 1].strip())}</code></div>'
        for t in ids
    )
    if not ids:
        cmds = "<small>自動検査なし。</small>"
    badges = "".join(
        f'<button class="ref" data-node="{k}">{escape(nodes[k]["subject"] or k)}</button>'
        for k in decisions
    )
    direct = "".join(
        button(k, False)
        for k, n in nodes.items()
        if n["kind"] in ("req", "bound") and ac in n["ac"]
    )
    design = "<h4>設計判断</h4>" + badges if badges else ""
    summary = (
        f"<b>{ac}</b>"
        + inline(item["title"])
        + ("<small>自動検査あり</small>" if ids else "<small>人手のみ</small>")
    )
    audit.append(
        f'<details class="condition" id="ac-{ac}" {"open" if not audit else ""}><summary>{summary}</summary><div class="pair"><div><small>premise.md　L{line}</small>{behavior or "<p>" + inline(item["title"]) + "</p>"}{direct}{design}</div><div><h4>確かめ方</h4>{content}<h4>verify.sh</h4>{cmds}</div></div></details>'
    )

payload = {
    k: d[k]
    for k in (
        "nodes",
        "duties",
        "premise",
        "verify",
        "untouched",
        "unverified",
        "issues",
        "open",
        "waiting",
        "assumptions",
    )
}
skipped = [s["src"] for s in d["sources"] if s["status"] == TEMP_UNAVAILABLE]
if skipped:
    print(f"{TEMP_UNAVAILABLE}　{len(set(skipped))}ファイル・{len(skipped)}参照")
payload.update(
    sourceStatus={s["src"]: s["status"] for s in d["sources"]},
    skipped=len(skipped),
    skipMessage=TEMP_UNAVAILABLE,
    figureTitle=project.get("figureTitle", "全体の図"),
    chapters=chapters,
    code=code,
    graph=graph,
    options=json.loads(options),
)
replacements = {
    "TOC": "".join(toc),
    "DOC": "".join(sections),
    "REQUEST": markdown(marked(texts["request"])).replace(
        '<h2 id="依頼">依頼</h2>', '<h2 id="task">タスク</h2>', 1
    ),
    "METHODS": markdown(marked(texts["methods"])),
    "AUDIT": "".join(audit),
    "RAW": "".join(
        "<h3>" + label + "</h3><pre>" + escape(texts[k]) + "</pre>"
        for k, label in [
            ("request", "タスク"),
            ("reader", "設計本文"),
            ("methods", "受入条件の確かめ方"),
        ]
    ),
    "DATA": json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c"),
}
replacements.update(
    TITLE=escape(project.get("title", original.name)),
    BRAND=escape(project.get("brand", "ABL")),
)
template = (root / "表示.html").read_text()
out = re.sub(r"@@([A-Z]+)@@", lambda m: replacements[m[1]], template)
assert all(out.count(f'id="ref-{k}"') == 1 for k in nodes)
(args.out / "index.html").write_text(out)
(args.out / "検証結果.json").write_text(
    json.dumps(d, ensure_ascii=False, indent=2) + "\n"
)
print(
    "原文一致",
    [len(t.splitlines()) for t in texts.values()],
    len(nodes),
    "定義",
    len(audit),
    "受入条件",
    len(d["duties"]),
    "責務",
)
