# Agentic Boundary Language (ABL)

ABL は、ひとつの変更について、要求・守るべき境界・設計判断・代償・検証のつながりを Markdown に記録する記法です。このリポジトリには、Python 製の静的検査器とレビュー用 HTML 生成器が入っています。

たとえば「読書会に本の一覧を共有したい。ただし個人メモは出したくない」という依頼を考えます。

```markdown
選んだ本を書き出せる。 @{req titles | src premise/BHV-1}

個人用メモは出力しない。 @{bound privateNotes | src premise/BHV-2}

タイトルだけを一行ずつ書く。 @{decide exportTitles | meets titles | guards privateNotes}

選んだ本が出力される。 @{check contents | tests exportTitles.meets.titles | src verify/BHV-1}

メモを含む本でもタイトルだけが出る。 @{check privacy | tests exportTitles.guards.privateNotes | src verify/BHV-2}
```

最後の行を消すと、ファイルの出力を検査する計画が残っていても、個人メモを守る責務 `exportTitles.guards.privateNotes` の検証漏れを検出できます。

## 試す

Python 3.10 以上で動きます。静的検査には標準ライブラリだけを使います。

```bash
git clone https://github.com/syaku/abl.git
cd abl
python3 -B abl.py
python3 -B -m unittest
```

引数を省くと [入力.json](入力.json) で指定した [読書リストの例](examples/reading-list/) を検査し、JSON を標準出力に返します。検査器は検証スクリプトを実行しません。サンプルの動作確認は Bash で別途実行できます。

```bash
bash examples/reading-list/verify.sh
```

### HTML で読む

[Pandoc](https://pandoc.org/) をインストールし、次のコマンドを実行します。

```bash
python3 -B build.py
```

生成された `index.html` をブラウザで開くと、タスク、設計本文、承認前の確認、受入と検証、ABL 原稿を行き来できます。`検証結果.json` には照合結果と参照関係が残ります。HTML は原稿や検証コマンドを含み、Markdown の生 HTML を許可するため、信頼できる入力から生成し、共有前に内容を確認してください。

### 検査モード

| コマンド | 検査内容 |
|---|---|
| `python3 abl.py --graph 原稿.abl` | 原稿単体の構文、型、内部の接続。外部の出典は未照合 |
| `python3 abl.py 入力.json` | すべての原稿をまとめ、受入条件、検査先、ファイルの実在も照合 |
| `python3 abl.py 入力.json --strict` | 未決事項、未着手、検証不足なども終了コードに反映 |

終了コードは通常成功が 0、構文・型・参照エラーが 1、厳格モードで未決事項などが残る場合が 2 です。例には承認前の状態を残しているため、通常モードは 0、厳格モードは 2 になります。

## 原稿を作る

[タスク](examples/reading-list/premise.abl)、[設計](examples/reading-list/design.abl)、[確かめ方](examples/reading-list/plan.abl) を参照してください。段落、箇条書き、表のセルの本文末に `@{種類 ID | 関係 対象 | ...}` を置きます。表の中では縦棒を `\|` と書きます。見出しやインデントから関係を推測しません。

| 語彙 | 記録する内容 |
|---|---|
| `req` / `bound` | 実現したい結果と守る制約。出典は `src premise/BHV-1` など |
| `assume` | 確認前の前提。依存する判断や問いが `needs` で参照 |
| `ask` / `fact` | 問いと調査事実。出典のある事実から `answers` で回答 |
| `reject` | 除外した候補と、衝突する要求・境界を示す `conflicts` |
| `decide` | 選んだ方法。`meets`、`guards`、`resolves` が個別の責務となる。根拠は `from` |
| `cost` / `accept` | 不利益を生む決定を `caused` で記録。織込み済みなら `accepts` と依頼の出典を付ける。別の決定で解消する場合は `resolves` |
| `check` / `manual` | 自動検査と人手確認。`tests` で責務や受入条件に接続。自動検査には `src verify/ID` が必要 |

人が承認する前に、代償の判断、前提の確認、未解決事項を見直します。静的検査で分かるのは、宣言された関係の整合性です。記載されなかった要求や試験内容の十分性、実際の合否は別途確認します。

## 自分のタスクで使う

[入力.json](入力.json) をコピーし、各パスを設定ファイルからの相対パスまたは絶対パスで指定します。

- `manuscript`、`requirements`、`validation` がそれぞれ設計、タスク、確かめ方の原稿です。ID は原稿全体で一意にします。
- `premise` は受入条件の Markdown、`verify` は検証先のシェルスクリプトです。検査器は `check` のラベルと単純な整数ループを読みます。任意の Bash の実行経路は推定しません。
- `repo` はコード出典の起点です。`scratchpad` は一時調査の起点です。一時領域の消失・空の場合は照合スキップと記録し、領域にファイルが残っているときの個別の参照切れはエラーにします。
- HTML 生成では、マーカーを除いた原稿と `premise.md`、同じフォルダの `design.md`、`plan.md` の対応する節との一致を検査します。各 BHV には Given、When、Then を各一行で記述します。
- `project` でタイトルと表示名を指定できます。任意の `base` は出典を照合する Git リビジョン、`allowedSources` は許可するリポジトリ内のパス、`additionalChecks` は検査 ID と追加の検証行を一意に識別する文字列の対応です。
- Mermaid 図を含む設計では、先頭の図の SVG を設定ファイルの隣の `全体構成.svg` に用意します。先頭に `<!-- ハッシュ値 -->` を付けます。値は、フェンスを除く図の本文（末尾改行を除く）と `図の設定.json` の全文を順番に連結し、UTF-8 で SHA-256 を計算した小文字の16進表記です。単体 HTML をオンラインで開くと jsDelivr から Mermaid を読み込み、失敗時は埋め込み SVG を使います。

```bash
python3 -B abl.py 入力.local.json
python3 -B build.py 入力.local.json --out /tmp/abl-review
```
