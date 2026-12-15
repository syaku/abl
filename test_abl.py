"""検査規則の単体試験と、実原稿の接続を一箇所だけ落とす回帰試験。"""

import unittest
from pathlib import Path
from abl import analyze, checks, anchors, parse, run

HERE = Path(__file__).resolve().parent
BASE = "求める。\n@{req r | src premise/BHV-8}\n\n選ぶ。\n@{decide d | meets r}"
P = "- BHV-8: 往復\n- DLV-1: 文書"
V = "check 'BHV-8: click' run"
TEST = "\n\n試す。\n@{check t | tests d.meets.r | src verify/BHV-8}"


class Rules(unittest.TestCase):
    def test_paragraph(self):
        b, n, err = parse("背景。\n\n改行を\n保つ。\n@{req r\n | src premise/BHV-8}")
        self.assertFalse(err)
        self.assertEqual(n["r"]["text"], "改行を\n保つ。")
        self.assertEqual((n["r"]["line"], n["r"]["end"]), (3, 6))
        self.assertEqual(b[0]["text"], "背景。")

    def test_single_line(self):
        self.assertEqual(parse("直接。@{ask open}")[1]["open"]["text"], "直接。")

    def test_exit_codes(self):
        import sys
        import subprocess

        for args, expected in [
            ([], 0),
            (["--strict"], 2),
            (["--graph", "入力.json"], 1),
        ]:
            result = subprocess.run(
                [sys.executable, "-B", "abl.py", *args], cwd=HERE, capture_output=True
            )
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertIn(b'"issues"', result.stdout)

    def test_bad_input(self):
        for s in [
            "文@{req x}の続き",
            "文\n@{pending x}",
            BASE + "\n\n" + BASE,
            BASE.replace("meets", "guards"),
            BASE.replace("meets r", "meets absent"),
            BASE + TEST.replace("d.meets", "d.guards"),
            "文\n@{req x | src design/p4}",
            "文\n@{req x | src premise/BHV-1} 後続",
        ]:
            with self.subTest(s=s):
                self.assertTrue(analyze(s)["errors"])

    def test_open(self):
        s = "文\n@{bound b | src premise/BHV-8}\n\n文\n@{ask a}\n\n文\n@{req q | src premise/BHV-8}"
        self.assertEqual(analyze(s)["open"], ["b", "a", "q"])
        self.assertEqual(
            analyze(s + "\n\n文\n@{fact z | answers a | src repo/file}")["open"],
            ["b", "q"],
        )

    def test_cost(self):
        s = BASE + "\n\n負担\n@{cost x | caused d}"
        self.assertEqual(analyze(s)["waiting"], ["x"])
        accept = "\n\n受容\n@{accept y | accepts x | src premise/L1}"
        self.assertFalse(analyze(s + accept, P, V)["waiting"])
        self.assertTrue(analyze(s + accept.replace("L1", "L99"), P, V)["waiting"])
        fix = "\n\n対策\n@{decide z | resolves x}"
        self.assertFalse(analyze(s + fix)["waiting"])
        self.assertTrue(analyze(s + fix + accept)["errors"])
        self.assertTrue(analyze(s.replace("meets r", "resolves x"))["errors"])

    def test_link(self):
        d = analyze(BASE + TEST, P, V)
        self.assertEqual(d["duties"], {"d.meets.r": ["t"]})
        self.assertEqual(d["untouched"], ["DLV-1"])
        self.assertEqual(d["noCheck"], ["DLV-1"])
        for bad in [
            BASE + TEST.replace("BHV-8", "BHV-99"),
            BASE + TEST.replace("verify/BHV-8", "verify/BHV-88"),
        ]:
            self.assertTrue(analyze(bad, P, V)["errors"])
        self.assertFalse(
            analyze(BASE + TEST, P, V.replace("8", "80"))["duties"]["d.meets.r"]
        )

    def test_static(self):
        v = """# check 'BHV-9: comment' cmd
for i in $(seq 20 21); do
  check "BHV-${i}: trial" cmd
done
for j in 3 7; do
  check "DLV-$j: item" cmd
done
check 'DLV-7: again' cmd
"""
        found = checks(v)
        self.assertEqual(list(found), ["BHV-20", "BHV-21", "DLV-3", "DLV-7"])
        self.assertEqual(len(found["DLV-7"]), 2)
        with self.assertRaises(ValueError):
            checks('check "BHV-$n: dynamic" cmd')
        with self.assertRaises(ValueError):
            anchors(P + "\n" + P)

    def test_source(self):
        s = "調査\n@{fact f | src repo/abl.py#L1-L2}"
        self.assertFalse(analyze(s, P, V, {"repo": HERE})["errors"])
        for name in ["../原稿.md", "absent", "abl.py#L0", "abl.py#L100000"]:
            self.assertTrue(
                analyze(
                    s.split("repo/")[0] + "repo/" + name + "}", P, V, {"repo": HERE}
                )["errors"]
            )

    def test_temporary_sources(self):
        from tempfile import TemporaryDirectory
        from abl import TEMP_UNAVAILABLE

        def check(path):
            return analyze("調査 @{fact probe | src " + path + "}", P, V, roots)

        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "scratchpad"
            roots = {"scratchpad": folder, "repo": Path(tmp)}
            for present in (False, True):
                if present:
                    folder.mkdir()
                d = check("scratchpad/a.mjs#L1-L2")
                self.assertFalse(d["errors"])
                self.assertEqual(d["sources"][0]["status"], TEMP_UNAVAILABLE)
                for bad in (
                    "repo/absent",
                    "scratchpad/../missing",
                    "scratchpad//tmp/a",
                    "scratchpad/a#L0",
                    "scratchpad/a#L7-L1",
                ):
                    self.assertTrue(check(bad)["errors"], bad)
            (folder / "a.mjs").write_text("ok")
            self.assertEqual(check("scratchpad/a.mjs")["sources"][0]["status"], "実在")
            self.assertTrue(check("scratchpad/missing.mjs")["errors"])
            self.assertTrue(check("scratchpad/a.mjs#L2")["errors"])
            roots.clear()
            self.assertTrue(check("scratchpad/a.mjs")["errors"])

    def test_only_ask_requires_a_procedure(self):
        d = analyze("前提 @{assume x}\n\n問い @{ask q | needs x}")
        self.assertEqual(d["assumptions"], {"x": ["q"]})
        self.assertEqual(
            [i["id"] for i in d["issues"] if i["code"] == "確認手順なし"], ["q"]
        )

    def test_outcome_is_not_confirmation(self):
        s = "仮定\n@{assume x}\n\n疑問\n@{ask q | needs x}\n\n予定\n@{manual t | tests q | tests x}"
        d = analyze(s)
        self.assertEqual(d["assumptions"], {"x": ["q"]})
        self.assertEqual(d["open"], ["q"])


class Excerpt(unittest.TestCase):
    def test_real_files(self):
        d = run(HERE / "入力.json")
        self.assertFalse(d["errors"], d["errors"])
        self.assertEqual(d["untouched"], [])
        self.assertEqual(d["unverified"], ["DLV-1"])
        self.assertEqual(d["waiting"], ["selectionOrder"])
        self.assertEqual(
            d["assumptions"], {"duplicates": ["exportTitles", "distinguish"]}
        )
        self.assertEqual(d["open"], ["distinguish"])
        self.assertEqual(len(d["duties"]), 3)
        self.assertTrue(all(d["duties"].values()))

    def test_one_missing_edge(self):
        folder = HERE / "examples/reading-list"
        raw = "\n".join(p.read_text() for p in sorted(folder.glob("*.abl")))
        d = analyze(raw.replace(r"\| tests exportTitles.meets.titles ", ""))
        self.assertFalse(d["errors"])
        missing = [k for k, v in d["duties"].items() if not v]
        self.assertEqual(missing, ["exportTitles.meets.titles"])
        self.assertTrue(d["duties"]["exportTitles.guards.privateNotes"])


class Markdown(unittest.TestCase):
    def test_cells(self):
        for pipe in ("|", r"\|"):
            table = "| 選択 | 代償 |\n|---|---|\n" + (
                r"| 甲 \| 乙 @{decide a : meets x} | 負担 @{cost b : caused a}別件 @{cost c : caused a} |".replace(
                    " : ", " " + pipe + " "
                )
            )
            data = analyze("要求 @{req x | src premise/BHV-2}\n\n" + table)
            self.assertEqual(data["errors"], [])
            self.assertEqual(data["waiting"], ["b", "c"])
            for key, text, col in (
                ("a", r"甲 \| 乙", 1),
                ("b", "負担", 2),
                ("c", "別件", 2),
            ):
                node = data["nodes"][key]
                self.assertEqual(
                    (node["text"], node["line"], node["cell"]), (text, 5, col)
                )
        self.assertTrue(parse(table.replace("caused a}", "caused a} 続き"))[2])

    def test_original(self):
        import re

        for p in (HERE / "examples/reading-list").glob("*.abl"):
            clean = re.sub(rb" @\{[^{}\n]*\}", b"", p.read_bytes())
            self.assertEqual(clean, p.with_suffix(".md").read_bytes())

    def test_blocks(self):
        raw = "- 本文 @{ask x}\n  - 本文\n  @{ask y}\n\n~~~js\n\n- @{ask fake}\n~~~\n@{ask z}"
        b, n, e = parse(raw)
        self.assertFalse(e)
        self.assertEqual(list(n), ["x", "y", "z"])
        self.assertEqual(n["z"]["text"], "~~~js\n\n- @{ask fake}\n~~~")
        self.assertEqual(n["z"]["end"], 9)
        self.assertTrue(parse("~~~\n本文")[2])

    def test_direct(self):
        t = (
            BASE
            + TEST.replace("d.meets.r", "r")
            + "\n\n読む @{manual m | tests premise/DLV-1}"
        )
        d = analyze(t, P, V)
        self.assertFalse(d["errors"] or d["untouched"])
        self.assertEqual(d["unverified"], ["DLV-1"])
        self.assertFalse(d["duties"]["d.meets.r"])
        self.assertTrue(analyze(t.replace("DLV-1", "L1"), P, V)["errors"])
        self.assertTrue(analyze(t.replace("DLV-1", "BHV-100"), P, V)["errors"])
        self.assertFalse(
            analyze(t.replace("tests r", "tests premise/BHV-8"), P, V)["errors"]
        )
        self.assertFalse(
            analyze(t.replace("req r", "bound r").replace("meets r", "guards r"), P, V)[
                "errors"
            ]
        )


if __name__ == "__main__":
    unittest.main()
