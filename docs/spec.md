# awesome-datatable 仕様

この文書には、大規模用の部品の設計の決定（理由つき）と計測の結果を置く。
決定や計測の結果が出た変更では、同じ PR でこの文書を直す。

ユーザーが決めたことは「ユーザー判断」、まとめ役（ユーザーから委任を受けた全体の調整役）が決めたことは「まとめ役が決めた条件」と書く。

## 今の表と大規模用の部品

数千万〜1 億行、数万〜10 万列の Parquet を、ページ送りではなく縦横のスクロールで見られる表のために、大規模用の別部品を作る。
次はすべてユーザー判断。

- 大規模な表は ribuka/awesome-datatable の中に「大規模用の別部品」として作る。JSON + 素の JS で作り、htmx は使わない。（ユーザー判断）
- 今の htmx の表は変えない。flat-pca・pocket-alpha が依存しているため。今の表の公開 API（`awesome_datatable` の `__all__`、テンプレートのマクロ、クエリのパラメータ、CSS/JS の名前）も変えない。（ユーザー判断）
- 部品の import の規則（標準ライブラリ・polars・Jinja2 だけ。`tests/test_table_imports.py`）は変えない。（ユーザー判断）
- 列の加工・join・重複の抽出はアプリ側でする。重い polars の処理（ディスクを使った重複の抽出など）は ribuka/polars-helpers（依存は polars だけ）に置く。（ユーザー判断）
- ページ送りはしない。縦横の仮想スクロールで見せる。（ユーザー判断）

## 大規模用の部品の構成

- 部品は「polars を import しない部分（JS・CSS・API の取り決め）」と「polars で読み出す部分」に分ける。（ユーザー判断）
  - 理由：ddviz の UI のプロセスは polars を import しない（ribuka/ddviz の docs/spec.md「パッケージ構成」「プロセス構成」、tests/test_layers.py）。ddviz では読み出しを子プロセスで動かし、UI のプロセスは polars を import しない部分だけを使う。
- 置き場所：同じ配布物（`awesome-datatable`）の中の、新しいトップレベルのパッケージ `awesome_datatable_large`（`src/awesome_datatable_large/`）。
  - 理由：`awesome_datatable/__init__.py` が polars を import しているので、`awesome_datatable` の下に置くと、どのモジュールを import しても polars が読み込まれる。別の配布物にすると、アプリの依存が 2 つに増える。
- `awesome_datatable_large/__init__.py` と、`reader` 以外のモジュール：polars を import しない。
  - API の取り決め（要求と応答の dataclass、JSON との変換）と、JS・CSS の置き場所（`STATIC_DIR`。`static/` の下）を持つ。
  - `__init__.py` は今の `awesome_datatable` と同じく、公開 API の薄い再 export だけにする。
- `awesome_datatable_large/reader.py`（必要ならサブパッケージ `reader/`）：polars で読み出す部分。
  - `__init__.py` からは再 export しない。使う側が明示して import する。
  - 今の表と共有する部分（「今の表と共有する部分」）を `awesome_datatable` から import してよいのはここだけ。
- import の規則：
  - パッケージ全体は標準ライブラリ・polars・Jinja2（と、`reader` からの `awesome_datatable`）だけを import する。
  - `reader` 以外は polars と `awesome_datatable` を import しない。
  - 2-2 で、AST で調べるテスト（`tests/test_table_imports.py` と同じ方法）と、`import awesome_datatable_large` の後に `polars` が `sys.modules` に無いことを別のプロセスで確かめるテストを足す。`tests/test_table_imports.py` そのものは変えない。
- wheel の `packages` に `src/awesome_datatable_large` を足すのは、最初にコードを足す PR（2-1 か 2-2）でする。
- 2-2 で作ったモジュール（[auto]。役目を 1 つずつにし、「`reader` 以外」の規則に合わせる）：

  | パス | 中身 | polars |
  | --- | --- | --- |
  | `__init__.py` | `messages` の公開の名前の再 export と `__all__` | 使わない |
  | `messages.py` | 要求と応答の dataclass と JSON との変換（`ColumnInfo`・`TableInfo`・`ReadRequest`・`ReadResponse`・`CancelledResponse`・`CancelRequest`） | 使わない |
  | `reader.py` | `LargeTableReader` | 使う |

  - 2-3 で足したもの：`assets.py`（`STATIC_DIR = Path(__file__).parent / "static"`。polars を使わない）と `static/large_table.js`・`static/large_table.css`。`__init__.py` は `STATIC_DIR` も再 export する。
  - 2-4 で足したもの：`static/column_index.js`（列の索引。`large_table.js` を import しない）。CSS は `static/large_table.css` に足した。
  - 2-5 で足したもの：`messages.py` に `ColumnStatsRequest`・`ColumnStatsResponse`・`StatsHistogram`・`StatsBin`・`StatsValue`、`reader.py` に `LargeTableReader.column_stats` と `MAX_VALUES`（「列ごとの集計（2-5）」）。
  - 2-6 で足したもの：`messages.py` に `View`・`ViewSort`・`ViewFilters`・`ColumnInfo.filter`・`ReadResponse.row_numbers`、`reader.py` に並べ替えとフィルタのキャッシュと行番号での読み出し（`filter_kind`・`runs`・`LargeTableReader.table_state`・`LargeTableReader.cache_path`。「並べ替えとフィルタのキャッシュ」）。`reader.py` は 1 つのファイルのままにした（[auto]。`reader/` のサブパッケージにすると、`tests/test_large_imports.py` が禁じる 2 段の相対 import（`..messages`）が要る）。
  - `__all__` は `STATIC_DIR`・`CancelRequest`・`CancelledResponse`・`ColumnInfo`・`ColumnStatsRequest`・`ColumnStatsResponse`・`ReadRequest`・`ReadResponse`・`StatsBin`・`StatsHistogram`・`StatsValue`・`TableInfo`・`View`・`ViewFilters`・`ViewSort`（`STATIC_DIR` は 2-3、`ColumnStats*`・`Stats*` は 2-5、`View*` は 2-6 で足した）。`LargeTableReader` は `from awesome_datatable_large.reader import LargeTableReader` で明示して import する。
  - 検査は `tests/test_large_imports.py`：AST で、パッケージ全体が標準ライブラリ・polars・Jinja2・`awesome_datatable` だけを import し、`reader.py`（と `reader/` の下）以外は polars と `awesome_datatable` を import しないことを調べ、別のプロセスで `import awesome_datatable_large` の後に `polars` と `awesome_datatable` が `sys.modules` に無いことを確かめる。
  - wheel の `packages` に `src/awesome_datatable_large` を足した（2-2）。
- 実装の順：
  1. 2-1 フィルタと検索の意味の切り出し
  2. 2-2 読み出し
  3. 2-3 表の画面の JS
  4. 2-4 列の索引
  5. 2-5 列ごとの集計
  6. 2-6 並べ替えとフィルタ
  7. 2-7 見た目

  この番号は計画の追跡用で、Issue の番号ではない。試作と計測は 1-1（読み出し）・1-2（並べ替えのキャッシュ）と呼ぶ。

## 入力

- `pl.LazyFrame` か、Parquet のファイルの一覧（パスの列。中身は `pl.scan_parquet` で読む）。
- ファイルの一覧のときは、ファイルを開くとき（スキーマ・メタデータ・行数の読み込み）に 1 回だけ `scan_parquet` の LazyFrame を作り、以後の読み出しで使い回す。
- 行の位置は、入力の順（ファイルの一覧の順、ファイルの中の行の順）で 0 から数える。

- `LargeTableReader(source, *, cache_dir, cache_key=None)`（2-2）：
  - `__init__` でスキーマ（`collect_schema()`）と行数（`select(pl.len()).collect().item()`）を 1 回だけ読み、`info()` はそれを返す（読み直さない）。
  - 次のときは `ValueError`：ファイルの一覧が空、`cache_dir` が既にあるディレクトリでない、`LazyFrame` なのに `cache_key` が `None` か空、ファイルの一覧なのに `cache_key` を渡した。`LazyFrame` でもパスの列でもない（1 つのパスの文字列など）ときは `TypeError`。
  - `cache_dir` と `cache_key` は 2-6 のキャッシュのために受けて検査し、持つだけにする（2-2 では何も書かない）。[auto] 必須の引数を後から足すと 2-3〜2-5 の呼び出しを直すことになるため。
  - [auto] `cache_key` は `LazyFrame` では必須、ファイルの一覧では渡せない。「並べ替えとフィルタのキャッシュ」のキーの決定（ファイルの一覧はパス・大きさ・更新時刻から、`LazyFrame` はアプリのキー）を、渡し忘れと二重の指定ができない形にするため。
  - [auto] `cache_dir` が無いときは `ValueError` にし、部品は作らない。置き場所はアプリが決めるので、作る場所も作る時期もアプリに任せる。

## 読み出しの API

部品は Web フレームワークに依存せず、要求を受けて JSON にできる応答を返す関数（`reader` の側）を持つ。
HTTP の経路やプロセス間の受け渡しはアプリが決める。

**要求**

JSON で受ける。部品が dataclass との変換を持つ。

```json
{"seq": 12, "rows": [1000, 1100], "columns": [20, 70]}
```

- `seq`：クライアントが要求ごとに増やす整数。応答にそのまま返す。
- `rows`・`columns`：半開区間 `[start, stop)`。列は入力の列の順の位置で指す。
- 並べ替えとフィルタの状態のフィールドは 2-1・2-6 で足す。

**応答**

```json
{"seq": 12, "total_rows": 100000000, "total_columns": 60, "rows": [1000, 1100],
 "columns": [{"name": "f00", "type": "f64"}], "cells": [["0.12", null]]}
```

- `rows`：実際に返した範囲。表の端を越えた分は切り詰める。
- `columns`：返した列の名前と型。型の名前は今の表と同じ `dtype_label`。
- `cells`：列ごとの配列。`cells[j][i]` が `rows[0] + i` 行目・`columns[j]` 列目。
  - 値は表示用の文字列（今の表と同じ `format_value`）で、欠損値は `null`。
  - 理由：今の表と表示をそろえられる。数値のまま返して JS で整える案は、型ごとの書式を JS に写すことになる。

**推奨案「範囲で読む（案 R）」**

要求の行の範囲 × 列の範囲だけを `lazy.select(<列>).slice(start, stop - start).collect()` で読む。
どの行グループを読むかは polars に任せる。

先読みは、クライアントが見えている範囲を広げて要求することで行う。
先読みの量は 1-1 の計測で、次の候補から決める（判定は「計測の条件とゲート①」）。

- R0：先読みなし（見えている 100 行 × 50 列だけ）
- R1：上下に 100 行ずつ（300 行 × 50 列）
- R2：上下に 100 行ずつ、左右に 50 列ずつ（300 行 × 150 列）
- R3：上下に 1,000 行ずつ、左右に 50 列ずつ（2,100 行 × 150 列）

基準を満たす候補の中で、読む量が一番多いものを選ぶ。
理由：先読みが多いほどスクロールで待たない。読む量は R0 < R1 < R2 < R3 の順に増える。

推奨の理由：要求の大きさだけを読むので、1 回の読み出しが一番小さい。

**代案「ブロックで読む（案 B）」**

行は行グループにそろえたブロック（polars の `write_parquet` の既定の行グループと同じ 512² = 262,144 行ずつ）、列は 50 列ずつにそろえたブロックで読み、要求の範囲を含むブロックをすべて読んでから切り出す。
サーバーは読んだブロックをメモリに持ち、近くの要求ではディスクを読まない（持つ数は 2-2 で決める）。

代案にする理由：近くの要求ではディスクを読まないが、1 回目は 262,144 行ぶんを読むので遅い。

**決め方**

1-1 で、案 R の R0〜R3 と案 B を同じ方法で測り、API の形と先読みの量を決める。
どちらが p95 の基準を満たすかは 1-1 で決まる。

1-1 の結果：推奨案「範囲で読む（案 R）」で、先読みは R3（上下に 1,000 行ずつ・左右に 50 列ずつ）にした（「計測の結果」の「縦横の読み出し（1-1）」）。

**決定**（ゲート①の最終の判定。「計測の結果」の「ゲート①の判定」）

- API は推奨案「範囲で読む（案 R）」。要求の行の範囲 × 列の範囲だけを `lazy.select(<列>).slice(start, stop - start).collect()` で読む。
- 先読みは R3：クライアントは、見えている範囲を上下に 1,000 行ずつ・左右に 50 列ずつ広げて要求する（見えている 100 行 × 50 列なら 2,100 行 × 150 列）。
- 理由：R3 の p95 は縦長 95.9ms・横長 58.1ms で 300ms 以下、並べ替えのキャッシュ A も基準を満たしたので、選び方の 1（推奨案）になった。代案「ブロックで読む（案 B）」は採らない。

**2-2 で決めたこと**

- 要求と応答は `messages.py` の `@dataclass(frozen=True)`。JSON との変換は `json` モジュールで扱える `dict`・`list`・`str`・`int`・`bool`・`None` との変換で、文字列にはしない（HTTP やプロセス間の受け渡しはアプリが決める）。
- 要求 `ReadRequest(seq, rows, columns)`、`ReadRequest.from_json(data)`。
  - [auto] 次のときは `ValueError`（メッセージにフィールド名を含める）：`data` が `dict` でない、`seq`・`rows`・`columns` が無い、型が違う（`bool` は整数と見なさない）、負の数、`start > stop`、知らないキーがある。直接作ったときも同じ検査をする。
  - 理由：JS の誤りを黙って別の範囲の読み出しにしない。2-6 で足すフィールドは、そのときに知っているキーに加える（今の並べ替えとフィルタのフィールドは知らないキーとして `ValueError`）。
- 応答 `ReadResponse(seq, total_rows, total_columns, rows, columns, cells)`、`to_json()`。
  - `rows`・`columns` は要求の範囲を表の端で切り詰めたもの（`start` も `stop` も全体の数を上限にする）。
  - 切り詰めた結果が 0 行か 0 列のときは polars を呼ばずに、空の `cells`（0 列なら `[]`、0 行なら列ごとに `[]`）を返す。
  - 欠損値は `null`。`format_value(None)` の `""` にはしない。
- 列 `ColumnInfo(name, type)`、`to_json()` は `{"name", "type"}`。
- [auto] 表の情報 `TableInfo(total_rows, columns)`（`total_columns` は `len(columns)`）を `info()` で返す。`to_json()` は `{"total_rows", "total_columns", "columns"}`（全列を入力の順に）。
  - 理由：画面（2-3）は最初に全体の大きさと見出しを知る必要があり、列の索引（2-4）も全列の名前が要る。10 万列でも名前と型の JSON は数 MB 以下。
- 取り消しの要求 `CancelRequest(seq)`、`CancelRequest.from_json(data)`（`{"seq": 12}`。検査は `ReadRequest` の `seq` と同じ）。取り消された応答 `CancelledResponse(seq)`、`to_json()` は `{"seq": 12, "cancelled": true}`。
- 読み出しは、切り詰めた範囲で `lazy.select(<その範囲の列名>).slice(start, stop - start)` を `collect(background=True)` で動かす。先読みは画面が範囲を広げて要求することで行い、`reader` はしない。
- 読み出しの例外（ファイルが読めないなど）は、そのまま `read` から上げる。
- [auto] 応答を作る時間（読み出しと JSON への変換）は記録だけで、基準を設けない。
  - 理由：ゲート①の基準は `collect()` の時間で決めたもので、変換の時間は測っていなかった。記録が大きい（例：中央値が 200ms を超える）ときは、別の Issue で変換を速くする。
  - 記録は「計測の結果」の「応答を作る時間（2-2）」。

## 取り消し

- 部品は取り消しの入口だけを持つ。子プロセスの kill はアプリ側でする。（ユーザー判断）
- `reader` は、読み出しを `LazyFrame.collect(background=True)`（`InProcessQuery`）で動かし、`cancel(seq)` で、その `seq` の読み出しの `InProcessQuery.cancel()` を呼ぶ。
  - 取り消された読み出しは応答 `{"seq": 12, "cancelled": true}` を返す。
  - 理由：polars 2.0.0 の `LazyFrame.collect` に `background` があり、部品の中だけで実行中の読み出しを止められる。
- 2-2 で決めたこと：
  - `read` は `InProcessQuery` を `seq` ごとに覚え、結果を待つ間、5ms ごとに `InProcessQuery.fetch()` と取り消しの印（`threading.Event`）を見る（印が付くとすぐ起きる）。
  - `cancel(seq)`：その `seq` の読み出しが実行中なら、印を付けて `InProcessQuery.cancel()` を呼び、`True` を返す。
  - [auto] 取り消しの対象は実行中の読み出しだけ。終わった・知らない `seq` は `False` を返して何もしない。
    - 理由：取り消しが読み出しより先に届く競合では読み出しが最後まで動くが、画面は古い `seq` の応答を捨てる（2-3）ので表示は正しい。
  - [auto] 取り消された `read` は、polars が止まるのを待たずにすぐ `CancelledResponse(seq)` を返す。
    - 理由：`InProcessQuery.cancel()` は「できるときに止める」で、すぐ止まるとは限らない。画面はもう要らない応答を待たない。最悪の場合、止まるまでの間 polars が CPU を使い続けるが、画面の応答は遅れない。
  - 同じ `seq` の読み出しが 2 つ同時に来たときは、後のものが先のものを置き換える（`cancel` は後のものを止め、先のものは最後まで動いて応答を返す）。
  - `read`・`cancel`・`info` は別々のスレッドから同時に呼んでよい。`seq` → 実行中の読み出しの表は `threading.Lock` で守る。
  - `cancel` が `True` を返した読み出しは、必ず `CancelledResponse` を返す。`cancel` が読み出しを表から取って印を付けることと、`read` が結果（または例外）を受け取った後に印を見て表から外すことを同じロックの中で行い、結果を受け取った直後に `cancel` が来た競合では、どちらか先にロックを取ったほうに決める（PR #45 のレビューの指摘。`tests/test_large_reader.py` が `fetch` の直後に `cancel` を割り込ませて確かめる）。
  - 取り消した（または待つのをやめた）`InProcessQuery` は、polars が終わるまで別のスレッド（daemon）が `fetch_blocking()` で持ち、結果や例外は捨てる。
    - 理由：polars 2.0.0 では、実行中のクエリの `InProcessQuery` を捨てると、クエリが終わって結果を送るときに panic し（`exitable.rs` の `SendError`）、rayon がプロセスごと止める（2-2 で再現した。取り消しの有無によらない）。`tests/test_large_reader.py` が別のプロセスで、取り消した後にリーダーを捨ててもプロセスが落ちないことを確かめる。
- JS は、新しい要求を出すときに古い `fetch` を `AbortController` で止め、`seq` が最新でない応答を捨てる（2-3。「表の画面（2-3）」）。
- それでも止まらない重い処理（並べ替えのキャッシュ作りなど）は、アプリが子プロセスを kill して止める。

## 表の画面（2-3）

`static/large_table.js`（ES モジュール）と `static/large_table.css`。polars を import しない側（`STATIC_DIR`）に置く。

**入口とハンドル**

- [auto] `export function mountLargeTable(root, options)` がハンドル `{ready, scrollToColumn, scrollToRow, cancel, destroy}` を返す。
  - 理由：今の表は document に 1 回だけ購読する IIFE だが、大規模用の表はアプリが表ごとに作って壊すので、明示して作る形のほうが寿命を扱いやすい。ハンドルは列の索引（2-4）とアプリが使う。
- [auto] `options` は `infoUrl`（GET → `TableInfo`）・`readUrl`（POST `ReadRequest` → `ReadResponse` か `CancelledResponse`）・`cancelUrl`（POST `CancelRequest`。応答の中身は読まない）の 3 つの URL で、すべて必須（無いと `TypeError`）。`POST` は `Content-Type: application/json`。
  - 理由：HTTP の経路はアプリが決める。部品は URL だけを知る。2-5・2-6 で URL を足す（2-5 で `statsUrl` を足した。「列ごとの集計（2-5）」）。
- `ready` は `TableInfo` の JSON で解決し、`infoUrl` が失敗すると拒否する。失敗は `.dt-large-status` に `Failed to load the table.` を出し、`console.error` を出す（`ready` を受けないアプリでも未処理の拒否にしない）。
- `scrollToRow(row)` はその行を一番上に、`scrollToColumn(position)` はその列を行番号の列のすぐ右に出す（ほかの軸は変えない。2-4 で見出しを強調する `highlight` を足した。「列の索引（2-4）」）。`cancel()` は実行中の読み出しを止めて取り消しを送る。`destroy()` は取り消してから、イベントと `ResizeObserver` を外し、`root` を空にし、部品が付けたクラスと `aria-busy` を外す。
- [auto] `root` のクラスは `dt-root dt-large`。ページが今の表と同じ `.dt-root` の変数を上書きすれば両方が変わる。今の表の JS は `[data-datatable]` だけを見るので動かない。

**描き方**

- 構造：`root` の中に `.dt-large-status`（`role="status"`）、大きさを測る `.dt-large-probe`、スクロールする箱 `.dt-large-scroll`。箱の中に全体の大きさの `.dt-large-spacer`、その中に箱の内側の大きさの `.dt-large-grid`（`position: sticky; top: 0; left: 0`）を置き、見えている分のセルだけを絶対位置で並べる。
  - 理由：`.dt-large-grid` をスペーサーの中に置くと、sticky の包含ブロックが表全体の大きさになり、縦にも横にも箱に留まる（箱の直下に置くと、包含ブロックの幅が箱の幅なので横に留まらない）。スクロールのたびに位置を JS で動かす方法より、ブラウザのスクロールとずれない。
- 見出しの行（列名と型の 2 行。高さは行の高さの 2 倍）は上に、行番号の列は左に固定する。左上の角に全行数（例 `100000000 rows`）を出す。
- ARIA：`.dt-large-grid` に `role="grid"`・`aria-rowcount`（全行数 + 1）・`aria-colcount`（全列数 + 1）。行は `role="row"` と `aria-rowindex`（見出しが 1、行は位置 + 2）。角と見出しのセルは `role="columnheader"`、行番号のセルは `role="rowheader"`、値のセルは `role="gridcell"`、どれも `aria-colindex`（行番号の列が 1、列は位置 + 2）。
- [auto] 行番号の列は入力の行の位置を 0 始まりで出す。理由：「入力」の「行の位置は 0 から数える」に合わせ、読み出しの要求の `rows` と同じ数にする。
- セルの文字は 1 行で、はみ出す分は `text-overflow: ellipsis`。`title` に値の全文。欠損値（`null`）は空のセルに `.dt-large-null`、まだ届いていないセルは空のセルに `.dt-large-pending`。
- [auto] 大きさの変数：行の高さ `--dt-large-row-height`（既定 `1.75rem`）と行番号の列の幅 `--dt-large-index-width`（既定 `7rem`）を足し、列の幅 `--dt-col-width` と箱の高さ `--dt-max-height`（最大の高さ。行が少ない表では低くなる）は今の表のものを使う。
  - 理由：同じ意味の変数は今の表とそろえ、今の表に無い大きさだけを `--dt-large-` で足す。7rem は `99999999` の 8 桁と余白が入る幅。
  - JS は、変数で大きさを決めた隠れた要素（`.dt-large-probe`）を測って px にする。描く前と、`root` の大きさが変わったとき（`ResizeObserver`。測り直しは次のフレームで行い、`ResizeObserver` の中では書き換えない）に読み直す。
- CSS は `--dt-*` を `var()` で使い、使う変数の明るい配色の既定値を `datatable.css` の `:where(.dt-root)` と同じ値で `:where(.dt-root.dt-large)` に持つ（詳細度 0。暗い配色と一致の検査は 2-7）。
  - 2-7 で、既定値は `datatable.css` と同じセレクタ（`:where(.dt-root)` ほか）に移し、暗い配色と `data-dt-theme` も持たせた（「見た目（2-7）」）。

**大きな表のスクロール**

- [auto] 全体の大きさ（見出し・行番号の列を含む px）が `MAX_SCROLL_PX = 8_000_000` を越える軸は、スペーサーをその軸で 8,000,000px にし、スクロールの位置を比で行（列）に写す：`first = Math.round(scrollTop / (spacerHeight - viewportHeight) * (totalRows - visibleRows))`（`visibleRows` は全部見える行の数。横も同じ）。越えない軸はそのまま（`first = Math.floor(scrollTop / rowHeight)`、端数の px は行をずらして描く）。
  - 理由：1 億行 × 28px はブラウザの要素の大きさの上限（ブラウザで違い、1,700 万〜3,300 万 px ほど）を越える。どれでも越えない値にする。
  - 一番下（右）までスクロールすると `first = totalRows - visibleRows` になり、最後の行（列）が箱の下端（右端）に見える。
- `scrollToRow`・`scrollToColumn` は、この写し方の逆で `scrollTop`・`scrollLeft` を求める。比で写す軸では 1px が複数の行になりうる（1 億行で約 12 行）ので、求めた位置と行を覚えておき、位置がそのままの間はその行を一番上に出す（ずれたら比で写し直す）。
- 比で写す軸では、ホイールと矢印のキー・Page Up/Down（箱にフォーカスがあるとき）を横取りし、行（列）単位で動かす（ホイールの px を行の高さで割った分。端数は次のホイールに持ち越す）。これ以上動けないときはホイールを横取りしない（ページがスクロールする）。
  - 動いたかは、スクロールの位置と、一番上の行・一番左の列の両方で見る。1 億行では 1 行の移動で位置が同じ px に丸められることがあり、位置だけで見るとホイールの既定のスクロールが加わって数百行飛ぶ（PR #46 のレビューの指摘。`test_wheel_moves_a_row_where_a_pixel_spans_rows` が route で 1 億行の表を作って確かめる）。
  - 理由：比で写す軸のままのホイールでは、1 億行で 1 回に千行ほど飛び、1 行ずつ読み進められない。越えない軸はブラウザのスクロールのままにする。

**読み出しの要求**

- 見えている範囲 V（行 `[r0, r1)` × 列 `[c0, c1)`。少しでも見えている行・列を含む）を、スクロールと大きさの変化のたびに `requestAnimationFrame` で 1 フレームに 1 回だけ求める。
- [auto] 持っている範囲（最後に届いた応答の範囲）か、送っている途中の要求の範囲が V を含むなら、要求しない（持っている分で描く）。
  - 理由：待ち時間を足さずに、速いスクロールでの要求の数を抑える。送っている途中の要求は、見えている範囲を含む限り止めない。
- 含まないなら、V を上下に 1,000 行ずつ・左右に 50 列ずつ広げて表の端で切り詰めた範囲 B（R3）を、新しい `seq`（1 から始め、要求ごとに 1 増やす）で送る。
- [auto] 取り消しを送る時期：新しい要求で古い要求を止めるときと、`cancel()`・`destroy()`。送っている途中の要求の `fetch` を `AbortController` で止め、`cancelUrl` に `{"seq": <古い seq>}` を送る（応答は待たない。`keepalive`。失敗しても `console.error` だけ）。
  - 理由：サーバーの読み出しを止めるには、`fetch` を止めるだけでは届かないため。
- 応答：`seq` が最新の要求の `seq` でないものと、`{"cancelled": true}` は捨てる。`AbortError` は何もしない。ほかの失敗（2xx でない・ネットワークの失敗・JSON でない）は `console.error` を出し、`.dt-large-status` に `Failed to load rows.` を出す。次のスクロールでまた要求し、成功したら消す。
- [auto] 持つ範囲は最後に届いた 1 つだけ。理由：R3 の範囲（2,100 行 × 150 列）は戻りのスクロールにも余白があり、複数を持つ仕組みは要らない。最悪の場合、遠くへ飛んでから戻ると読み直す。
- 送っている途中は `root` に `aria-busy="true"` を付ける。
- 0 行の表は見出しだけ、0 列の表は行番号の列だけを描き、どちらも要求を送らない。列が少なく箱が全列より広いときは全列を描き、右は空ける。

**検査**

- [auto] JS の動きは E2E（`tests/e2e/test_large_table.py`）で確かめる。デモは `tests/e2e/large_demo_app.py`（Starlette。`STATIC_DIR` を `/static/large` で配り、`/large/info`・`/large/read`（読み出しは別のスレッド）・`/large/stats`（2-5。集計も別のスレッド）・`/large/cancel` を `LargeTableReader` につなぐ）。データは `tests/e2e/conftest.py` の `large_table` の印で選ぶ：縦長 1,000,000 行 × 7 列（2-5 で Categorical の列 `kind` を足した。「列ごとの集計（2-5）」）と横長 200 行 × 2,000 列は `tmp_path` の Parquet、0 行 × 3 列と 3 行 × 0 列は `LazyFrame`（`cache_key` つき）。どれも `cache_dir` は `tmp_path` の下。
  - 1,000,000 行 × 28px が 8,000,000px を越えるので、比で写すスクロールを CI で確かめられる。
- [auto] `tests/test_no_external_resources.py` は `awesome_datatable` と `awesome_datatable_large` の両方のファイルを調べる（「どの種類のファイルも見つかる」は 2 つを合わせた集合で見る。テストの ID は `src/` からのパス）。
- 手で動かすとき：`uv run --directory tests/e2e -m large_demo_app <Parquet のファイル>... --cache-dir <ディレクトリ>`（パスは `tests/e2e` から読む）で uvicorn が `http://127.0.0.1:8000/` で配る。

## 列の索引（2-4）

`static/column_index.js`（ES モジュール）と、`static/large_table.css` の `dt-large-index-*`・`dt-large-jump`。polars を import しない側（`STATIC_DIR`）に置く。

**ddviz の #509 の操作と、その写し方**

- 列の索引のクリック操作は ribuka/ddviz#509（実装は ribuka/ddviz の PR #512）にそろえる。入口は列の一覧の項目の左クリック（シングルクリック）、移動できる間だけ、手がかりはカーソルと `title`、移動先は行番号の列のすぐ右、縦は変えない、見出しを 1500ms 強調、後のクリックが勝つ。（ユーザー判断）
  - 右クリックのメニュー・ダブルクリック・キーボードでの移動、縦（行）の移動、値のセルの強調、強調の長さの設定、索引の並べ替え（入力の列の順だけ）、ドラッグは対象外。HTML5 の D&D ではドラッグの後に `click` が出ず、右クリックでは `click` が出ないので、アプリのドラッグや右クリックとぶつからない。
- [auto] 部品はシングルクリックで移動する入口と `setJumpable(on)` を持ち、「いつ移動できるか」はアプリが決める。
  - 理由：ddviz の「表が描画領域いっぱいのときだけ」はアプリの画面の状態で、部品は知らない。ddviz は表を広げたときに `setJumpable(true)`、戻したときに `setJumpable(false)` を呼べば #509 と同じになる。
- [auto] 既定は移動できる（`options.jumpable` の既定は `true`）。
  - 理由：Viewer（ddviz の計画 5-2）のように表がいつも出ていて、広げる操作の無いアプリでは、移動できないままにする理由が無い。ddviz は最初に `false` を渡す。
- [auto] 位置の求め方：索引は入力の列の順で、位置は `TableInfo.columns` の添字。サーバーへは問い合わせず、移動は同期で行う。
  - 理由：ddviz は列リストと表の並びが違うので位置の問い合わせが要り、古い答えを捨てる仕組みも要った。この部品では索引と表が同じ並びなので、どちらも要らない。後のクリックが勝つのは、強調のタイマーのやり直しだけで決まる。
- 移動できないときのクリックは何もしない（スクロールも、サーバーへの要求もしない）。

**入口とハンドル**

- `export function mountColumnIndex(root, table, options)` がハンドル `{setJumpable, jumpable, setShown, destroy}` を返す。`table` は `mountLargeTable` のハンドル（無いと `TypeError`）。
- [auto] `column_index.js` は `large_table.js` を import しない。受け取ったハンドルの `ready`（列の一覧）と `scrollToColumn`（移動）だけを使う。
  - 理由：自分の列リストを使うアプリ（ddviz は使ってよい）は列の索引を読まずに済み、表とはハンドルだけでつながる。
- 2-4 の後（#60）、ハンドルに `setShown(positions)` を、`options` に `describe` を足した（下の「アプリが足すもの（#60）」）。
- `setJumpable(on)` は、今出ている項目の `title` をすぐ書き換え、その後の検索やスクロールで作り直す項目にも同じ規則で付ける。`destroy()` はイベントと `ResizeObserver` を外し、`root` を空にし、部品が付けたクラスを外す。
- `root` のクラスは `dt-root dt-large-column-index`。CSS の変数の既定値は `:where(.dt-root.dt-large, .dt-root.dt-large-column-index)` に置き、表と同じ値を使う。
- `table.ready` が拒否されたら（`AbortError` 以外）、`.dt-large-index-status`（`role="status"`）に `Failed to load the columns.` を出し、`console.error` を出す。

**一覧**

- 構造：検索の欄 `.dt-large-index-search`（`type="search"`、`aria-label`・`placeholder` は `Search columns`）、件数 `.dt-large-index-count`（`<n> of <total> columns`）、`.dt-large-index-status`、スクロールする一覧 `.dt-large-index-list`（`role="list"`。最大の高さは `--dt-max-height`）。一覧の中のスペーサー `.dt-large-index-spacer`（高さ = 出す列の数 × 項目の高さ）に、項目 `.dt-large-index-item`（`role="listitem"`。列名 `.dt-large-index-name` と型 `.dt-large-index-type`。型は `TableInfo` の `type`、つまり `dtype_label`）を絶対位置で並べる。
- [auto] 一覧の描き方：縦の仮想スクロールで、見えている項目（とその下の 1 つ）だけを描く。項目の高さは `--dt-large-row-height`（隠れた `.dt-large-index-probe` を測る）。
  - 理由：10 万個の項目を DOM に置くと、検索のたびに作り直すのが重い。
  - 描き直しは、検索の入力と一覧の `scroll` のたびにその場で（`requestAnimationFrame` を待たずに）行う。大きさの変化（`ResizeObserver`）だけは次のフレームで測り直す。
  - 10 万列 × 28px は 2,800,000px で、表の `MAX_SCROLL_PX`（8,000,000px）より小さいので、比で写すスクロールは持たない。
- [auto] 検索の規則：今の表の `search_terms` と同じ（空白で語に分け、小文字にし、重複を除き、すべての語を列名（小文字）が含む列だけを元の順で出す。語はただの文字列）。空なら全列。入力のたびに（間を置かずに）絞り、一覧を先頭に戻す。
  - 理由：検索の意味を今の表とそろえる。列名は JS で絞るので、Python の関数を呼ばずに同じ規則を JS に書き、E2E で Python の `search_terms` で数えた結果と同じになることを確かめる。
  - 空白は Python の `str.split()` と同じ文字（`str.isspace()` が真の文字）で、JS の `\s` は使わない。`\s` は U+001C〜U+001F と U+0085 を含まず、U+FEFF を含むので、語の分け方が `search_terms` とずれる（PR #47 のレビューの指摘。`test_search_splits_at_the_whitespace_of_python` が確かめる）。
- 移動できる間だけ、一覧に `dt-large-index-jumpable` を付けて項目のカーソルを `pointer`（とホバーの背景）にし、項目の `title` を `<列名> (<型>)` の後に改行して `Click to scroll the table to this column` を足したものにする。ふだんは既定のカーソルで、`title` は `<列名> (<型>)` だけ。
- [auto] 部品の文言は英語（`Search columns`、`Click to scroll the table to this column`、`<n> of <total> columns`、`Failed to load the columns.`）。理由：今の表の文言（`Filter by`、`Apply` など）と同じく英語にそろえる。ddviz の日本語の文言は ddviz の列リストの側。

**アプリが足すもの（#60）**

ribuka/ddviz の Viewer が、列の索引の上の「足した列だけ表示」のチェックボックスと、足した列の右クリックのメニューを置くために足した（ribuka/ddviz#577）。

- 右クリックのメニュー：部品は作らず、アプリが `contextmenu` を受ける。表の見出しにも列の索引にも `contextmenu` のリスナーを付けず、既定の動きは変えない。（ユーザー判断）
  - 理由：メニューの中身はアプリごとに違う。
- `setShown(positions | null)`：`positions` は表示する列の位置（`TableInfo.columns` の添え字）の配列か `Set`（反復できるもの。値は `Number` にする）。null（既定）ですべて。検索の絞り込みとは AND で、順は入力の列の順のまま。件数は `<絞った後の数> of <全部の列の数> columns`。呼ぶと絞り直して一覧を先頭に戻す。反復できないもの（文字列も）は `TypeError`。
  - [auto] 列の一覧が届く前に呼んでもよく、届いたときの最初の絞り込みに使う。理由：アプリは `mountColumnIndex` のすぐ後に呼ぶことが多く、`ready` を待たせる理由が無い。
  - 範囲の外の位置は、どの列にも当たらないだけで、誤りにしない。
- `options.describe(column, position) -> string | null`：返した文を項目の `title` の `<列名> (<型>)` の次の行（跳べる旨の行の前）に足す。null・`undefined`・空の文字列なら足さない（今と同じ）。項目を描くたびに呼ぶ。関数でないものを渡すと `TypeError`。
  - [auto] 文を変えたいときの専用の再描画の入口は持たない。理由：Issue に無く、`setShown` や検索・スクロールで描き直すたびに呼ぶので、足した列の組が変わるとき（`setShown` を呼ぶとき）には新しい文になる。
- [auto] 列の位置の公開の属性は `data-column`（見出しのボタンの今の属性と同じ名前で揃える）。表の見出しのセル（`.dt-large-colhead`）と列の索引の項目（`.dt-large-index-item`）に付け、README.md にアプリが読んでよい属性として書く。見出しのボタン（`.dt-large-menu-button`）の `data-column` は今のまま。
  - 索引の項目の中の都合で付けていた `data-position` は `data-column` に置き換えた（0.x で互換は持たない。AGENTS.md）。
- 検査：E2E（`tests/e2e/test_large_column_index.py`）。10 列の表（`tests/e2e/conftest.py` の `large_table("ten_columns")`。3 行 × 10 列、列名は `zero`〜`nine`）で `setShown([1, 3, 5])` → 3 項目、検索で 1 つ、`setShown(null)` で 10 項目と件数、`Set` も受けること、列が届く前の `setShown`、`describe` の文が `title` に出ること。横長の表で、横にスクロールした後の見出しのセルと、検索で絞った後の索引の項目の `data-column` がその列の添え字であること。

**移動と強調（表の側）**

- 項目の左クリック（`click` で `event.button === 0`）で、移動できるなら `table.scrollToColumn(position, { highlight: true })` を呼ぶ。
- ハンドルの `scrollToColumn(position, { highlight })`（2-3 のものを広げた）：その列を行番号の列のすぐ右に出し（最後の方の列でブラウザが丸めたときや、比で写す軸の最後の方では左端に来ないが、画面の中には出る）、縦のスクロールは変えない。
  - `highlight: true` のとき、その列の見出しのセルに `dt-large-jump` を付け、1500ms 後に外す。次の強調でタイマーをやり直し、強調を後の列に移す（後のクリックが勝つ）。値のセルは変えない。
  - 見出しはスクロールのたびに描き直すので、強調は「強調している列の位置」の状態で持ち、描くたびに付ける。
  - [auto] `scrollToColumn`・`scrollToRow` は、次のフレームを待たずにその場で描く（予約していたフレームは取り消す）。理由：移動した列と強調をクリックのすぐ後に出すため。2 つの入口の振る舞いをそろえる。
- [auto] 強調の背景は `--dt-accent-soft`（今の表の、選んだ欠損値フィルタの背景と同じ変数。ddviz の `--accent-bg` に当たる）。既定値は `datatable.css` の明るい配色と同じ `#e8f0fe` を `large_table.css` の既定値に足した。
  - 2-7 で、強調に `--dt-accent` の下線（`box-shadow: inset 0 -2px 0 var(--dt-accent)`）を足した（「見た目（2-7）」）。

**検査**

- [auto] `tests/e2e/test_large_column_index.py`。時間は Playwright の `page.clock` で止めて進める。理由：クリックとスクロールと強調の時間はブラウザの中でしか確かめられない。CI の E2E のジョブで動く。
  - 横長の表（200 行 × 2,000 列）で、移動（行番号の列の右端と 1px 以内、`scrollTop` が変わらない、1499ms では強調が残り 1500ms で消える）、移動できないとき（`scrollLeft` も `/large/read` の要求も変わらない、カーソルと `title`）、右クリック、後のクリックが勝つこと、検索（`C15 0` で 19 列、Python の `search_terms` と同じ結果）を確かめる。
  - 1 行 × 100,000 列の `LazyFrame`（`tests/e2e/conftest.py` の `large_table("very_wide")`）で、項目が 200 個以下で、一覧の一番下に最後の列が出ることを確かめる。
    - この表のリーダーは写しを作らない（`copy_mode="never"`。#91）。理由：この表のテストは並べ替えず、100,000 列の写しは作り始めて数秒でコミットが約 24GB になり、並列の E2E のほかのテストとブラウザのメモリを奪うため（「計測の結果」の「100,000 列の表の写しのメモリ（#91）」）。
- デモ（`tests/e2e/large_demo_app.py`）のページは、表の左に列の索引を置き（`jumpable` の既定のまま）、ハンドルを `window.columnIndex` に置く（デモだけ）。索引の分だけ表が狭くなるので、全列を 1 画面で見る `test_first_read_is_the_view_widened` は画面の幅を 1600px にした（2-5 で縦長の表が 7 列になり、1800px にした）。

## 列ごとの集計（2-5）

列の見出しのメニューを開いたときに、その列だけの集計（行数・欠損値の数と、ヒストグラムか値ごとの件数）を求めて出す。1 億行 × 10 万列では、今の表の `summarize_table` のように全列を最初に求めることはできない。

**前提**

- 集計を求める時期は、メニューを開いたときに、その列だけ。理由：1 億行 × 10 万列では全列を最初に求められない（計画 2-5 の範囲）。
- 集計は `reader` で求め、今の表の関数を写さず使う。（ユーザー判断。「今の表と共有する部分」）

**集計の中身**

| 型 | 中身 |
| --- | --- |
| 64 ビット以下の整数、浮動小数、`Date`、`Datetime`（`histograms.bin_kind` が `None` でない） | ヒストグラム。今の表と同じ切り方（`integer_bins`・`float_bins`、最大 20 本、NaN と無限大は数えない）と同じ文字の書き方 |
| `Categorical`・`Enum`・`Boolean`（`histograms.has_top_values`） | 値ごとの件数。多い順（同数は値の順）で最大 `MAX_VALUES = 1000` 個と、それより後の件数の合計 `others` |
| ほか（文字列、`Int128` など） | 件数だけ |

- どの列も、全行数 `rows`（`TableInfo.total_rows`。読み直さない）と欠損値の数 `nulls`。
- [auto] 集計の対象の行は、フィルタに関係なく全行。フィルタの印（`in_filter`）は 2-6 で付け、2-5 ではどの本も値も `in_filter: true`。
  - 理由：今の表の `count_histograms` と `mark_histograms` の分け方と同じ。結果をフィルタごとに求め直さずに済む。
  - 2-6 で印を付けた（「並べ替えとフィルタのキャッシュ」の「2-6 で決めたこと」の「集計の印」）。
- [auto] 値ごとの件数は、多い順に最大 1,000 個と残りの合計。
  - 理由：2-6 の値を選ぶフィルタがこの一覧を使う。今の表の `TopValues` は 5 個だけで足りない。1,000 個を越える値の列では値を選ぶフィルタに出ない値が残るが、受け入れ、検索のフィルタで絞れる（2-6）。
  - メニューの棒は今の表と同じく多い順の 5 個（`TOP_VALUES`）だけ描き、6 個目以降と `others` の件数の合計を `<n> others` で出す。
  - 真偽値の値は `value_counts` の文字列（`true`・`false`）。値が全部欠損値の列は `values` が空の一覧（`null` ではない。`values` を持つ型であることは変わらないため）。
- [auto] 文字列の列は件数（行数・欠損値の数）だけ。理由：今の表でも文字列の列にはヒストグラムも多い値も無い。1 億行の文字列の値ごとの件数は重い。
- `histogram` は、値が全部欠損値（または NaN・無限大だけ）のときも `null`。

**今の表との共有（`src/awesome_datatable/histograms.py`）**

- [auto] `count_histograms(frame, config, schema)` の本体を `count_column_histograms(frame, names, schema) -> dict[str, ColumnHistogram]` に移し、`count_histograms` は `count_column_histograms(frame, [column.name for column in config.columns], schema)` を返すだけにした。シグネチャ・結果・`collect` の数（2 回）は変えない。
  - 理由：ヒストグラムの切り方と文字の書き方を一か所に保つ。今の表のシグネチャとテストは変わらない。`TableConfig` を作って `count_histograms` を呼ぶ形は、要らない `key`・`url` を作り物で埋めることになる。
  - `__all__` には足さない。今の表のテスト（`tests/test_histograms.py`・`tests/test_table_summary.py`）は変えず、`tests/test_column_histograms.py` が、名前の並びどおりの列だけを求めること、`count_histograms` と同じ結果になること、`collect` が 2 回であることを確かめる。
  - #30（今の表で、列メニューを開いたときに読み込む）はまだマージされていないので、この形で切り出した。#30 は `count_column_histograms` を使って作ってよい。
- `reader` は、ヒストグラムを `count_column_histograms(lazy.select(name), [name], {name: dtype})` で、値ごとの件数を `counts.value_counts` と `counts.counts_by_value` で求める（多い順の並べ方は `count_histograms` の `TopValues` と同じ `(-count, value)`）。欠損値の数と値ごとの件数は 1 回の `collect` で求める。

**要求と応答（`messages.py`）**

- 要求 `ColumnStatsRequest`：`{"seq": 31, "column": 20}`。`seq` は読み出しの要求と同じ数の並び（画面が要求ごとに増やす）、`column` は入力の列の順の位置（0 以上）。検査は `ReadRequest` と同じ規則（知らないキー・`bool`・負の数は `ValueError`）。`column` が全列数以上なら `column_stats` が `ValueError`。
- 応答 `ColumnStatsResponse`：

  ```json
  {"seq": 31, "column": {"name": "f00", "type": "f64"}, "rows": 100000000, "nulls": 0,
   "histogram": {"kind": "float", "minimum": "0", "maximum": "1",
                 "bins": [{"lower": "0", "upper": "0.05", "count": 4999213, "in_filter": true}]},
   "values": null, "others": 0}
  ```

  - `histogram`（`StatsHistogram`。本は `StatsBin`）はヒストグラムの列だけ。`kind` は今の表の `Histogram.kind`（整数・日付・日時は `"integer"`、浮動小数は `"float"`）。
  - `values`（`StatsValue` の一覧）は値ごとの件数の列だけ、`others` はほかの列では 0。
  - 取り消されたときは `CancelledResponse`（`{"seq": 31, "cancelled": true}`）。
- [auto] 本と値の小さな dataclass（`StatsBin`・`StatsHistogram`・`StatsValue`）は `messages.py` に置き、`__all__` に足した。理由：polars を import しない側で応答の形を持つため（今の表の `HistogramBin` などは `awesome_datatable` にあり、polars を読み込む）。

**読み出し（`reader.py`）**

- `LargeTableReader.column_stats(request) -> ColumnStatsResponse | CancelledResponse`。
- [auto] 結果は `reader` の中に列の位置ごとに持ち、同じ列の 2 回目からは求め直さない（`reader` の寿命の間）。
  - 理由：結果はフィルタに関係しないので、求め直す理由が無い。10 万列すべてを開いても、1 列は数 KB（値ごとの件数が 1,000 個の列で数十 KB）。
  - 同じ列を 2 つの要求が同時に求めるときは、1 回だけ求め、もう一方はそれを待つ（列ごとの「求めている途中」を `threading.Lock` で守った表に置く）。
  - 求めるのに失敗した（polars が例外を上げた）列は、待っていた要求すべてにその例外を上げ、表から外す。次の要求で求め直す。理由：読めないファイルが直ったときに、`reader` を作り直さずに済む。
- [auto] 求めるのは別のスレッド（`threading.Thread`、daemon）で行い、`column_stats` はそれを 5ms（`POLL_INTERVAL`。読み出しと同じ）ごとに待つ。`cancel(seq)` でその `seq` が取り消されたら、待つのをやめてすぐ `CancelledResponse` を返す。求めている途中の計算はそのまま最後まで動き、結果は持っておく。
  - 理由：`count_column_histograms` の中の `collect` は止められない。止めずに結果を持てば、開き直したときにすぐ出せる。最悪の場合、閉じたメニューの集計が数秒 CPU を使う（下の計測では 1 億行の 1 列で 2〜4 秒）。
- `cancel(seq)` は読み出しと集計のどちらの `seq` にも効く（同じ表で `seq` を引く）。集計の取り消しは待つのをやめるだけで、`InProcessQuery.cancel()` は呼ばない。`cancel` が `True` を返した集計は必ず `CancelledResponse` を返す（読み出しと同じロックで決める）。

**画面（`static/large_table.js`・`large_table.css`）**

- [auto] `mountLargeTable` の選択肢に `statsUrl`（必須。POST `ColumnStatsRequest` → `ColumnStatsResponse` か `CancelledResponse`）を足した。無いと `TypeError`。
  - 理由：メニューは表の基本の部品で、無い形を作ると分かれ道が増える。0.x なので 2-3 の選択肢に足してよい。
- 見出しのセルの 1 行目（`.dt-large-colhead-name`）に、列名とその右のメニューのボタン `.dt-large-menu-button`（インラインの SVG の下向きの印、`aria-haspopup="dialog"`、`aria-label="<列名> menu"`、`aria-controls`、`aria-expanded`）を置く。見出しの文字（`<列名> <型>`）は変わらない。
- [auto] メニューは Popover API（`popover="auto"`）の 1 つの要素 `.dt-large-menu`（`role="dialog"`、`aria-label="<列名> menu"`）を表ごとに持ち、開いた列で中身を描き直す。開いているメニューは 1 つだけ。
  - 理由：今の表のメニューと同じ仕組みにそろえる。見出しのセルはスクロールで使い回すので、列ごとにメニューの要素を持たず、開いている列の位置を状態で持つ。
  - 置き方は今の表の `placeMenu` と同じ（ボタンの下、入らなければ上、窓の中）。表のスクロールで見出しを描き直すたびに、その列のボタンの下に置き直す。列が見えなくなった間は、その場に留める。ページのスクロールと大きさの変化でも置き直す。
  - 開き方：ボタンのクリック。別の列のボタンでその列に移り、開いている列のボタン・外のクリック・Esc で閉じる。外のクリックは押した時点でメニューを閉じるので、ボタンを押した（`pointerdown`）時点で開いていたかを覚え、`click` で閉じる（開き直さない）。
- メニューの中身：列名と型、`<rows> rows`、`<nulls> null`、ヒストグラム（今の表と同じ SVG の棒と、下に最小と最大の文字。本ごとの `<title>` に値の範囲と行数）か、多い値の棒（最大 5 個と、それより後があれば `<n> others`）。文字列の列は件数だけ。
- 列名（`.dt-large-menu-name`）は 1 段で、収まらなければ末尾を `…` に省略する。型は省略せず列名の右に残す（列名の段を横並びにし、列名は縮み、型は縮まない）。メニューの幅の決まり方（`min-width: 11rem` と `--dt-menu-max-width`）は変えない。
  - 理由：非常に長い列名でメニューが縦に長くならないようにし（集計とフィルタが下に押し出され、メニューの中でスクロールすると列名も見えなくなる）、それでも全体を読んでコピーできるようにする。見出しのセルと列の索引も列名を 1 段で省略している。
  - 省略しているとき（`scrollWidth > clientWidth`）だけ、列名に `role="button"`・`tabindex="0"`・`aria-expanded`・`title="<列名>"` を付け、押す（クリック、Enter、Space）と全体を折り返して出し（`aria-expanded="true"`）、もう一度押すと 1 段に戻す。省略していないときは属性を付けず、押しても何も起きない。
  - `<button>` にしない理由：ボタンの中の文字はドラッグで選べず、展開した列名を選んでコピーできないため。文字を選んでいる（選択が空でなく、列名の中にある）ときのクリックでは切り替えない（選ぶ操作の最後のクリックで閉じないようにする）。Space はメニューがスクロールしないように既定の動きを止める。
  - 省略の判定は、メニューを表示して描いた後（`openMenu()` と `renderStats()`）と、窓の大きさが変わったときに行う。描く前は大きさが決まらないため。展開・折りたたみで高さが変わるので、切り替えのたびにメニューを置き直す（`placeMenu()`。置き直さないと、ボタンの下か上に置いたメニューが窓からはみ出す）。
  - 展開の状態はメニューを開いている間だけ持つ。同じ列のメニューを開いたまま描き直すとき（`refreshMenu()`、`Clear filter` の後の `renderMenu()`）は保ち、メニューを開くとき（`openMenu()`。開き直す・別の列へ移るとき）に 1 段に戻す。
- 開いたときに、その列の結果を画面が持っていなければ `statsUrl` に要求し、届くまで `Loading…` を出す。届いた結果は画面にも列の位置ごとに持ち（表の寿命の間）、次に開いたときは要求しない。
- [auto] `seq` は読み出しと集計で 1 つの並び（`lastSeq`）から取り、最新の読み出しの `seq` と最新の集計の `seq` を別々に覚える。
  - 理由：サーバーの `cancel(seq)` は読み出しと集計を同じ表で引くので、`seq` が重ならないようにする。読み出しの応答は最新の読み出しの `seq`、集計の応答は最新の集計の `seq` と比べ、片方の要求が他方の応答を捨てさせないようにする。
- 届く前にメニューを閉じたら（`beforetoggle` の `closed`。別の列へ移るとき・`destroy()` も含む）、`fetch` を止め、`cancelUrl` に `{"seq": <その seq>}` を送る。`seq` が最新の集計の要求でない応答と、`cancelled` の応答は捨てる（メニューは `Loading…` のまま）。失敗（2xx でない・ネットワークの失敗・JSON でない・集計の形でない）は `console.error` を出し、メニューに `Failed to load the column summary.`（`role="alert"`）を出す。失敗した結果は持たず、開き直すと要求し直す。
- [auto] `cancel()` は今までどおり読み出しだけを止める。`destroy()` はメニューを閉じて、届く前の集計も取り消す。
- 棒の色・大きさは今の表の変数（`--dt-histogram-width`・`--dt-histogram-height`・`--dt-histogram-fg`・`--dt-histogram-out-opacity`）、メニューの背景・影・幅は `--dt-menu-bg`・`--dt-menu-shadow`・`--dt-menu-max-width`、ホバーした本の色は `--dt-accent` を使う。どれも明るい配色の既定値を `datatable.css` と同じ値で `large_table.css` の `:where(...)` に足した（暗い配色と一致の検査は 2-7 で足した。「見た目（2-7）」）。
- クラスはすべて `dt-large` で始める（`dt-large-histogram`・`dt-large-top-values` など。今の表の `dt-histogram` などは `datatable.css` にあり、大規模用の部品は `datatable.css` を読まない）。

**検査**

- Python：`tests/test_large_messages.py`（要求と応答の変換）、`tests/test_large_reader.py`（`tmp_path` の小さな Parquet と `LazyFrame` の両方で、整数・浮動小数（NaN・無限大つき）・日時・日付・Categorical・Enum・Boolean・文字列・`Int128`・全部が欠損値の列。今の表の `count_histograms` と同じ本と文字、`values` の並びと `others`、1,500 種類の Categorical、2 回目は求め直さないこと（`count_column_histograms` を `monkeypatch` で数える）、同時の要求が 1 回だけ求めること、取り消しが 1 秒以内に `CancelledResponse` を返し、結果は持たれること、失敗した列を求め直すこと）、`tests/test_column_histograms.py`。
- 画面：`tests/e2e/test_large_column_menu.py`。縦長のデータ（1,000,000 行）に Categorical の列 `kind`（`kind-<行 % 8>`）を足し（真偽値の列 `flag` は 2-3 からある）、float の列のメニューで `/large/stats` の要求が 1 つ（本文の `column` がその列の位置）、棒が 20 本以下、`1000000 rows`、閉じて開き直しても要求が増えないこと、Categorical の列で棒が 5 個と `375000 others`、route で止めた応答と取り消し、古い応答が別の列のメニューに出ないこと、500 で `Failed to load the column summary.`（コンソールのエラーは `expected_console_errors` に入れる）を確かめる。列名の省略は、検査の中で列名の要素の幅を `3ch` に狭めて（デモの表の列は変えない）、1 段で型が見えること、クリック・Enter・Space で展開と 1 段を切り替え、Space でメニューがスクロールしないこと、ドラッグで選んだ後のクリックで展開が保たれること、Apply と `Clear filter` の後も展開が保たれ、開き直すと 1 段に戻ること、展開で伸びたメニューが窓の中に置き直されること、省略していない列名に属性が無いことを確かめる。
  - [auto] 縦長のデータに列を足したので、2-3 の `test_first_read_is_the_view_widened` を 7 列（`columns` が `[0, 7]`、`aria-colcount` が 8、画面の幅 1800px）に直した。データの別の選択肢を足す形にしなかった理由：#42（2-6）も縦長のデータに Categorical の列を使うので、1 つのデータにまとめるほうがデータの種類が増えない。2-3 の「端で切り詰める」ことは 7 列でも同じく確かめられる。


## 見た目（2-7）

`static/large_table.css` を、今の表と同じ `--dt-*` の変数と同じ既定値で描く形に仕上げ、ずれをテストで守る（#43）。

**前提**

- 共有するのは見た目（`--dt-*` の CSS 変数）。同じ名前の変数を使い、ページの同じ上書きで両方が変わる。（ユーザー判断）
- 今の表の `datatable.css` も CSS/JS の名前も変えない。（ユーザー判断）

**既定値の持ち方**

- [auto] `large_table.css` は、使う `--dt-*` の既定値を、`datatable.css` と同じセレクタの形・同じ値で写して持つ。
  - 明るい配色 `:where(.dt-root)`、暗い配色 `@media (prefers-color-scheme: dark) { :where(.dt-root:not([data-dt-theme="light"], [data-dt-theme="light"] *)) }`、`data-dt-theme="dark"` の `:where(.dt-root[data-dt-theme="dark"], [data-dt-theme="dark"] .dt-root)`。`--dt-spin-duration` は使わないので、動きを減らす設定の塊は持たない。
  - 理由：ddviz の UI のプロセスは polars を import しない（`awesome_datatable` を import しない）ので、`datatable.css` の場所を知る方法が無く、`large_table.css` だけで見た目が決まる必要がある。既定値を別のファイルに分けて両方から読む形は、今の表の CSS のファイルの構成を変える。写す形の最悪の場合は、今の表の既定値を変えたときにテストが落ちて `large_table.css` も直すことになり、それがずれを防ぐ仕組みになる。
- [auto] 持つのは `large_table.css` が `var()` で使う変数だけ（明るい配色 23 個、暗い配色・`data-dt-theme` はそのうち `datatable.css` が暗い値を持つ 12 個）。理由：使わない変数を持つと、守る対象が増えるだけ。
- [auto] 共有の変数は `:where(.dt-root)` に置き（2-3 の `:where(.dt-root.dt-large, .dt-root.dt-large-column-index)` から変えた）、大規模用だけの `--dt-large-row-height`・`--dt-large-index-width` は `:where(.dt-large, .dt-large-column-index)` に置く。
  - 理由：ページが `.dt-root` の変数を上書きすれば両方に効き、`:where()` で詳細度を 0 にしてどの上書きも勝つ（今の表と同じ）。列の索引（`dt-root dt-large-column-index`。`.dt-large` の中ではない）も `--dt-large-row-height` で項目を並べるので、Issue の `:where(.dt-large)` に列の索引のクラスを足した。
- 変数の上書きは `.dt-root` そのものに置く（`.dt-root { --dt-header-bg: ... }` など）。既定値が `.dt-root` に置かれるので、祖先に置いた値は受け継がれない（PR #50 のレビューの指摘。README の大規模用の表の節もそう書いた）。`data-dt-theme` は祖先に置いてよい。
- 両方の CSS がページにあると、`:where(.dt-root)` の同じ値が 2 度置かれる。どちらが後でも結果は同じ：どの塊も詳細度 0 で、後のファイルの明るい配色の塊が先のファイルの暗い配色を上書きしても、後のファイル自身の暗い配色の塊がその後にあり、暗い値を持つ変数の組が `datatable.css` と同じ（テストで守る）なので、暗い配色・`data-dt-theme` でも同じ値に戻る。

**変数を通す規則**

- [auto] 既定値の塊の外では、色（`#...`、`rgb()`・`hsl()` などの色の関数、色の名前とシステムの色。`transparent`・`currentColor`・`inherit` は除く）を直接書かず、`var(--dt-*)` だけで書く。理由：今の表と見た目がずれる入口を無くす。後に足す規則（2-6 など）にもテストで効く。
- 今の表と同じ役目の所に同じ変数を使う（README「CSS variables」の表と同じ意味）。2-7 で直したもの：
  - [auto] 見出しのセル（`.dt-large-colhead`・`.dt-large-corner`）の字を `--dt-muted` にした（2-3 は `--dt-fg`）。理由：今の表の見出し（`thead th`）は `--dt-muted` で、列名もそれを受け継ぐ。
  - [auto] セル（値・見出し・行番号・角）の余白を `--dt-cell-padding` にし、行の高さ（`line-height: var(--dt-large-row-height)`）を外して今の表と同じくページの行の高さにした（2-3 は `padding: 0 0.75rem`）。行の高さは `--dt-large-row-height` のまま固定で、既定の `1.75rem` は今の表の 1 行（行の高さと `--dt-cell-padding` の上下）とほぼ同じなので、既定の見た目の字の位置は変わらない。`--dt-cell-padding` や字を大きくするページは `--dt-large-row-height` も大きくする（README に書いた）。
    - 理由：Issue の対応の表で、セルの余白は `--dt-cell-padding`。縦の余白を除いた横だけの値を CSS で取り出す方法は無い。
  - [auto] 列の索引で移った列の見出しの強調（`.dt-large-jump`）に、`--dt-accent` の下線（`box-shadow: inset 0 -2px 0 var(--dt-accent)`）を足した。背景の `--dt-accent-soft` はそのまま。
    - 理由：Issue の対応の表で `--dt-accent`・`--dt-accent-soft` は「列の索引の移動の強調（#40）」に使い、ページが `--dt-accent` を上書きすると強調がその色系になることを確かめる。2-4 の強調は `--dt-accent-soft` だけで、`--dt-accent` の上書きが効かなかった。
  - 並べ替えとフィルタの印（2-6）はまだ無い。2-6 は、`--dt-accent` を使い、この規則とテストを通す形で書く。

**検査**

- `tests/test_large_css.py`：CSS を正規表現で読む（コメントを先に取り除く。新しい依存を足さない）。
  - 明るい配色・暗い配色・`data-dt-theme`・動きを減らす設定の塊ごとに、`large_table.css` の `--dt-*`（`--dt-large-*` を除く）の値が `datatable.css` の同じ塊と同じこと。
  - `var()` で使う `--dt-*` がどれも `datatable.css` の明るい配色にあり、`large_table.css` の各塊の変数の組が「`datatable.css` の同じ塊の組 ∩ 使う変数」と同じこと（使わない変数を持たない、暗い値を持つ変数は暗い配色にも持つ）。
  - `--dt-large-*` は使うものがどれも `:where(.dt-large, .dt-large-column-index)` に既定値を持ち、ほかの規則は変数を置かないこと。
  - 既定値の塊の外に色を直接書いていないこと。テストが働くことを、色を直書きした CSS の文字列（`pytest.mark.parametrize`）が見つかり、変数・許す語・既定値の塊・コメントは見つからないことでも確かめる。
- `tests/e2e/test_large_theme.py`：デモの `/theme`（`tests/e2e/large_demo_app.py`。今の表の `assets`・`container`・`fragment` のマクロで `demo_app` の表を最初の断片つきで描き、その下に大規模用の表。今の表のデモ `demo_app.py` は変えない）で、明るい配色・暗い配色（`page.emulate_media(color_scheme="dark")`）・明るい配色のブラウザで `data-dt-theme="dark"`・暗い配色のブラウザで `data-dt-theme="light"` のそれぞれで、今の表と大規模用の表の見出しのセルの `color`・`background-color`・`border-bottom-color`・`font-size` と値のセルの `color` が同じこと（見出しの背景で配色が切り替わったことも確かめる）。ページの CSS で `.dt-root { --dt-accent: rgb(200, 0, 0); --dt-header-bg: rgb(0, 100, 0); }` を足すと、両方の見出しの背景が `rgb(0, 100, 0)`、今の表の並べ替えの印と大規模用の表の移動の強調の下線が `rgb(200, 0, 0)` になること。
  - [auto] 計算した値で比べる。理由：変数の値が同じでも使い所がずれると見た目が違う。目で見る確かめは Issue の Post-merge checks。

## 並べ替えとフィルタのキャッシュ

**置き場所**

- キャッシュの置き場所（ディレクトリ）はアプリが渡す。（ユーザー判断）
- `reader` を作るときの必須の引数 `cache_dir` にし、既定の場所（一時フォルダなど）を部品が選ぶことはしない。
  - 理由：置き場所はアプリが渡すという決定を、渡し忘れで一時フォルダに書く形にしないため。
- 部品は `cache_dir` の下にだけ書き、消すのもその下のファイルだけ。
- ディレクトリごと消す時期（アプリの終了時など）はアプリが決める。

**キー**

- ファイルの一覧のときは、各ファイルの絶対パス・大きさ・更新時刻（`st_mtime_ns`）と並べ替え・フィルタの条件から SHA-256 を求めてファイル名にする。
- `LazyFrame` のときは、アプリがデータを指すキー（文字列）を渡す。

**中身**

- 中身は「行番号の並び」。
  - 並べ替えなら、並べ替えた順の行番号。
  - フィルタなら、条件に合う行番号。
- 行番号は `UInt32`（行数が 2³² 以上なら `UInt64`）。
- 並べ替えは安定（同じ値の行は元の順）。

**推奨案と代案**

- 推奨案「A：行番号だけの Parquet」：`lazy.select(<列>).with_row_index().sort(<列>, maintain_order=True).select(<行番号>).sink_parquet(...)`（ストリーミングで書く。zstd）。
  - 推奨の理由：ストリーミングで書くので、ピークメモリが小さいと見込む。
- 代案「B：行番号だけの Arrow IPC（圧縮なし）」：同じ並びを `collect()` してから `write_ipc(..., compression="uncompressed")` で書く（メモリマップで読める）。
  - 代案にする理由：読み出しは速いが、一度メモリに集める。
- 代案「C：並べ替えた値と行番号の Parquet」：A に並べ替えの列の値も入れて書く（その列の範囲のフィルタを二分探索で求められる）。
  - 代案にする理由：範囲のフィルタに使えるが、ファイルが大きい。

**決め方**

1-2 で A・B・C を同じ方法で測り、キャッシュの持ち方を決める。

**決定**（ゲート①の最終の判定。「計測の結果」の「ゲート①の判定」）

- キャッシュは推奨案「A：行番号だけの Parquet」。`lazy.select(<列>).with_row_index().sort(<列>, maintain_order=True).select(<行番号>).sink_parquet(..., compression="zstd")` で書く。
- 理由：1 億行の float64 の 1 列で、作成の時間は中央値 2.5 秒（≤ 60 秒）、ピークメモリは最大 2.64GiB（≤ 4GiB）で基準を満たし、読み出しの p95 も満たしたので、選び方の 1（推奨案）になった。
- 代案 B・C も基準を満たした（B は作成が 1.8 秒で A より速い）が、選び方の 1 は A が基準を満たせば A に決める。C は `f00` でファイルが A の 2.2 倍になる。
- 推奨の理由に書いた「ストリーミングで書くのでピークメモリが小さい」は、1 億行では B との差が 0.06GiB で、差として表れなかった（ピークの多くは並べ替えそのものによる）。
- 文字列の列（`s00`）ではピークメモリが 3.5GiB 前後になり、4GiB に近い（記録だけで判定には使っていない）。

**2-6 で決めたこと**

前提（ユーザー判断、または上で決定済み）：共有するのはフィルタ・検索の意味で `awesome_datatable` のものを使う。キャッシュはアプリが渡す `cache_dir` の下だけに書き、ディレクトリごと消すのはアプリ。部品は取り消しの入口だけを持ち、止まらない重い処理はアプリが子プロセスを kill する。`reader` 以外は polars と `awesome_datatable` を import しない。

- 状態の JSON（[auto]）：`ReadRequest` と `ColumnStatsRequest` に省略できるフィールド `view` を足した（`messages.py` の `View`・`ViewSort`・`ViewFilters`。`__all__` にも足した）。

  ```json
  {"sort": {"column": "f00", "descending": true},
   "filters": {"text": {"s00": "v1"}, "equals": {"b00": ["true"]},
               "ranges": {"f01": ["0.5", null], "t00": [null, "2025-01-01T00:00"]},
               "nulls": {"i00": "is_not_null"}}}
  ```

  - `view`・`sort`（`null` も可）・`filters`・その各項目は省略できる。省略は並べ替えもフィルタも無し（2-2 の読み出しと同じ）。列は名前で指す。境界は文字列か `null`。理由：JS の数値は 2⁵³ を超える整数の精度を失う。今の表のクエリのパラメータも文字列。
  - 空の項目は除く（空の検索、値の無い `equals`、両端が空の範囲、`nulls` の `""`）。文字列は前後の空白を除く（`equals` の値は重複も除く）。今の表の `parse_state` と同じ扱い。`nulls` の `""` は「Any」で、ほかの値（`is_null`・`is_not_null` 以外）は `ValueError`。
  - `messages.py` は形だけを検査し（知らないキー、型の違い、`nulls` の値）、列の存在と種類は `reader` が検査する（`LargeTableReader.table_state`）。どちらも `ValueError`。
- 列の種類（[auto]）：`ColumnInfo.filter` を足し、`TableInfo` と `ReadResponse` の列の JSON に `"filter"` が付く。型で決める（`reader.filter_kind`）：`has_top_values` の型（Categorical・Enum・Boolean）は `"choice"`、`String` は `"text"`、`dtype.is_numeric()` は `"number"`、`Date`・`Datetime` は `"datetime"`、ほかは `null`。使えるフィルタは今の表の `FILTER_PREFIXES` と同じ組み合わせ（`text` は text・choice、`equals` は choice、`ranges` は number・datetime、`nulls` は `null` 以外の全部）。並べ替えられるのは `filter` が `null` でない列。
  - 理由：列の設定はスキーマから自動という決定に合わせる。1 億行の文字列の列は値の一覧が大きくなりうるので `text` にする。最悪の場合、種類の少ない文字列の列でも値を選ぶフィルタが無い。受け入れ、語の検索で絞れる。
- 意味（[auto]）：`reader` は `TableState(text=..., equals=..., ranges=..., nulls=...)` を作り（境界は列の種類で `parse_bound(text, "number" | "datetime")`）、`filter_condition(state, [], schema)` で条件式にする。表全体の検索は対象外（`searched` は空）。並べ替えは今の表の `sort_frame` と同じく、欠損値は最後・安定・`descending` で逆順。絶対値と複数の列は無し。
- キャッシュのファイル名（[auto]）：`<cache_dir>/<SHA-256 の 16 進>.parquet`。ハッシュの入力は `{"format": 1, "source": ..., "sort": ..., "filters": ...}` を `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)` で UTF-8 にしたもの。`source` はファイルの一覧なら `[[絶対パス, 大きさ, st_mtime_ns], ...]`（一覧の順。`os.path.abspath`。要求のたびに `os.stat` で読む）、`LazyFrame` なら `cache_key`。`sort` と `filters` は `View.to_json()`（`filters` は空の項目と空の種類を除いたもの）。理由：同じ条件が同じ名前になり、`format` で中身の形を変えたときに古いファイルを使わない。
- 中身：使う列（並べ替えの列とフィルタの列）だけを選び、`with_row_index(<行番号>)`、フィルタ、並べ替え（`maintain_order=True`・`nulls_last=True`）の後に行番号だけを `UInt32`（行数が 2³² 以上なら `UInt64`）にして `sink_parquet(..., compression="zstd")` で書く（決定 A）。行番号の列の名前は `__row__`、使う列の名前とぶつかれば前に `_` を足していく。
- 書き方（[auto]）：同じディレクトリの `<16 進>.<乱数 16 桁>.tmp` に書き、書き終えたら `os.replace` で本当の名前にする。本当の名前のファイルがあれば作らずに使う（別の `reader` からでも）。同じ名前を 2 つの要求が同時に作るときは、キーごとの `threading.Lock` で 1 つだけが作り、もう一方は待ってから同じファイルを使う。理由：途中で止まったファイルや、同時に作った 2 つのファイルを使わない。
- 取り消し（[auto]）：キャッシュ作りは `sink_parquet(..., lazy=True)` を `collect(background=True)` で動かし、ほかの読み出しと同じく `cancel(seq)` で `InProcessQuery.cancel()` を呼んで、すぐ `CancelledResponse` を返す。一時のファイルは、止まるのを待つ daemon のスレッドが polars の終わりの後に消す。作るのに失敗したとき（polars の誤り、または `os.replace` の `OSError`）は、クエリは終わっているので、その場で一時のファイルを消してから誤りを上げる。錠を待っている要求も、取り消されるとすぐ待つのをやめる。1 つの要求が動かすクエリ（キャッシュ作り、行数、行番号、行の区間）はすべて `_Running.queries` に入れ、`cancel` は全部を止める。
- 部品は行番号のキャッシュのファイルを消さない（[auto]）。キーに更新時刻と大きさが入るので、古いファイルは使われないだけ。最悪の場合、条件を変えるたびに 1 億行で 300MB ほどのファイルが増える。アプリが終了時などにディレクトリごと消す。#57 から、写し（下の「#57 で決めたこと」）の古い版だけは部品が消す（ユーザー判断）。
- 読み出し：`view` に並べ替えもフィルタも無い読み出しは 2-2 のまま。あるときは、キャッシュ（無ければ作る）の行数を `total_rows` にし、`pl.scan_parquet(<キャッシュ>).slice(start, n)` で `rows` の範囲の行番号を読み、その行番号の行を M3 で読む（ユーザー判断。「計測の結果」の「並べ替えた順の読み出し（2-6）」）。行を読むのは写しから（写しがまだ無ければ元のデータから。並べ替えのある状態は #57、フィルタだけの状態は #75。フィルタだけの状態は写しを作らず、あるときだけ使う）：行番号を並べ、1,024 行（`SLICE_GAP`）未満しか離れていない行番号を 1 つの区間にまとめ、区間ごとの `lazy.select(<列>).slice(start, n)` を `collect(background=True)` で同時に動かし、要らない行を行番号で落として要求の順に並べ直す。#73 から、ファイルの一覧の表と写しでは、行を読むクエリ（並べ替えもフィルタも無い読み出しも）を `pl.scan_parquet(..., parallel="none")` のスキャンで読む（「写しを作っている間の読み出し（#73）」）。
- 応答（[auto]）：`total_rows` は状態の行数、`rows` は状態の中の位置。`row_numbers`（返した各行の元の位置。0 始まり）を足した。`view` が無い読み出しでは `list(range(*rows))`。理由：並べ替えた表でも元のデータのどの行かが分かる。2-3 の「行番号の列は入力の行の位置」と同じ意味を保つ。
- 集計の印（[auto]）：`column_stats` は `view` を検査し、持っている集計（全行のまま。求め直さない）に印を付けて返す。集計の保持に今の表の形（`Histogram`・`TopValues`）も持ち、今の表の `mark_histograms` に `TableState`（`ranges` と `equals`）を渡して `in_filter` を決める。

**#57 で決めたこと**

前提：「計測の結果」の「並べ替えた順の写し（#57）」で、選び方の 1 により案 F（行グループを小さくした全列の写し）を選んだ。

- 写し（案 F。ユーザー判断で受け入れ）：並べ替えのある読み出しは、行番号で読む行を、元のデータの代わりに写しから読む。写しは元のデータの全列を、元の行の順のまま、行グループ `COPY_ROW_GROUP = 16_384` 行・zstd で書き直した Parquet（`lazy.sink_parquet(..., compression="zstd", row_group_size=16384)`）。元のデータごとに 1 つで、どの列の並べ替えも同じ写しを使う。フィルタだけの状態は、#57 では元のデータから読んだ（#57 の範囲の外）。#75 から、写しがあればフィルタだけの状態も写しから読む（「#75 で決めたこと」）。
- 作る時期（ユーザー判断 B2）：`LargeTableReader(..., copy_mode="background")`（既定）は、リーダーを作るときに写しを裏のスレッドで作り始める。できるまでの並べ替えの読み出しは、元のデータから M3 で読み（2-6 のまま）、できた後の読み出しから写しを使う。`copy_mode="on_sort"` は、並べ替えのある最初の読み出しの中で（行番号のキャッシュの後に）作る。その読み出しは 1 億行 × 60 列で約 30 秒かかり（その間は画面に `Sorting…` と `Cancel`）、`cancel(seq)` で行番号のキャッシュと同じく止まる（一時のファイルは polars が止まった後に消える）。#90 で、写しを作らない `copy_mode="never"` を足した（「#90 で決めたこと」）。
  - #90 より前の引数は `prebuild_copy: bool` で、`prebuild_copy=True` が今の `copy_mode="background"`、`prebuild_copy=False` が `copy_mode="on_sort"` にあたる。「計測の結果」の #57・#73・#75 の記録は、当時の引数で書いている。
  - 裏で作る写しは要求の `seq` に結び付けず、`cancel(seq)` では止めない。止める入口は `LargeTableReader.close()`：裏の写し作りを止め、polars が止まって一時のファイルを消すまで待って返る（できた写しは残す）。`close()` の後も読み出しは使え、写しの無い並べ替えは元のデータから読む（`copy_mode="on_sort"` なら読み出しの中で作る）。2 度呼んでも何もしない。理由：裏で動き続ける処理を、アプリが終わるときに止めて一時のファイルを残さないため（polars 2.0.0 は、動いているクエリの `InProcessQuery` を捨てるとプロセスを落とすので、スレッドがクエリを持ったまま終わりを待つ）。
  - 裏の写し作りは読み出しを待つ（#73 で決めた。[auto]。「計測の結果」の「写しを作っている間の読み出し（#73）」）：元のデータを `COPY_BATCH = 1_048_576` 行ずつ写しに書き（polars の `register_io_source`。区切りごとに `slice(...).collect(background=True)` で読み、次の区切りは待った後に読み始める）、次の区切りを取る前に、動いている読み出し（`read`）が無く、最後の読み出しが終わってから `COPY_RESUME_DELAY = 0.5` 秒たつまで待つ。理由：裏の写し作りと元のデータへの M3 が CPU とディスクを取り合うと、作っている間の並べ替えの読み出しが 1.2 秒を超える。読み出しが続く間は写しが進まないので、写しを作る時間はその分延びる（B2 の「既定で裏で作る」と、`cancel(seq)` では止めず `close()` で止めることは変えない。`close()` は待っている間の写し作りも止める）。裏の写しはプロセスの中で 1 つずつ作り、polars のスレッドが 2 本未満のときは待たずに作る（polars のスレッドを写し作りがふさがないため）。`copy_mode="on_sort"` の、読み出しの中で作る写しは待たない（その読み出しのための写しなので）。
  - 裏で作っている間に元のファイルが変わったときや、`copy_mode="background"` で作った後に元のファイルが変わったときは、次の並べ替えの読み出しが新しい版の写しを裏で作り始める。
- 写しのファイル名（[auto]）：`<cache_dir>/<元のデータのハッシュ>.<版のハッシュ>.copy.parquet`。元のデータのハッシュは `{"format": 1, "paths": [絶対パス, ...]}`（`LazyFrame` は `{"format": 1, "cache_key": ...}`）の SHA-256、版のハッシュは `{"format": 1, "source": ..., "copy": {"row_group": 16384}}`（`source` は行番号のキャッシュと同じ、パス・大きさ・`st_mtime_ns` の一覧か `cache_key`）の SHA-256。JSON の書き方はキャッシュと同じ。理由：同じファイルの古い版を名前の前半で見分けて消せるようにし（下の C2）、`copy` で写しの形を名前に入れる。行番号のキャッシュとは `.copy.parquet` と 2 つのハッシュで分かれるので、`format` は上げない（行番号のキャッシュの形は変えていない）。
- 書き方（[auto]）：キャッシュと同じく、同じディレクトリの `<名前から .parquet を除いたもの>.<乱数 16 桁>.tmp` に書き、書き終えたら `os.replace` で本当の名前にする。同じ名前を同時に作るときは、名前ごとの錠で 1 つだけが作る（裏の写し作りと読み出しの中の写し作りも同じ錠）。
  - 本当の名前にする所（[auto]）：元のデータと `cache_dir` ごとの錠（プロセスの中のすべてのリーダーで共有する）の中で、その版がまだ今の版か（`copy_path()` がその名前か）を確かめてから `os.replace` し、もう一度確かめてから古い版を消す。置く前に今の版でなければ（作っている間に元のファイルが変わった）置かずに一時のファイルを消し、置いた後に今の版でなくなっていれば（別のプロセスが新しい版を作った）自分の写しを消して、古い版は消さない。どちらもその読み出しは元のデータから読む（次の並べ替えが新しい版を作る）。理由：古い版の写し作りが新しい版より後に終わったときに、新しい版を置き換えたり消したりしないため。別のプロセスとの間は錠で分けられないので、2 度目の確かめから消すまでの短い間は残る（そのときは下の作り直しで戻る）。
  - 裏で作った写しは、作れた後に「試した」名前から外す。理由：写しが外から消されたとき（別のプロセスなど）に、次の並べ替えの読み出しが作り直せるようにするため。#95 から、失敗のほかの終わり方（作れた、`close()` で止めた、始めたときにもうあった、作っている間に元のファイルが変わった）ではどれも外す（「#95 で決めたこと」）。
  - 読み出しが見つけた写しが、行を読む前に新しい版の写しに消されたとき（`FileNotFoundError`）は、その読み出しは元のデータから読む。
- 作れないとき（[auto]）：写しを作るのに失敗したとき（polars の誤り、`os.replace` の `OSError` など）は、一時のファイルを消し、並べ替えの読み出しは元のデータから M3 で読む。そのリーダーは同じ版の写しをもう作ろうとしない。理由：写しは速くするためのもので、作れなくても並べ替えは使える（例えば Parquet に書けない型の列を持つ `LazyFrame`）。
- 古い版の写しを消す（ユーザー判断 C2）：新しい写しを書いた後、同じ `cache_dir` にある、元のデータのハッシュが同じで版のハッシュが違う写し（同じパスのファイルの、大きさか更新時刻が違う版）を消す。`cache_dir` の外のファイル、ほかのファイルや別の `cache_key` の写し、行番号のキャッシュは消さない。消せないファイル（ほかのリーダーが開いているものなど）は残す。2-6 の「部品はキャッシュのファイルを消さない」を、写しの古い版についてだけ変えた。理由：写しは 1 つが元のデータとほぼ同じ大きさ（1 億行 × 60 列で約 28.1GiB）なので、元のファイルが変わるたびに古い版が残るとディスクを使い切りうる。
- 最悪の場合：`cache_dir` に元のデータごとに約 28GiB の写しが増える（元のデータを変えれば古い版は消える）。写しを裏で作っている間（1 億行 × 60 列で、読み出しが無ければ約 33 秒）は、並べ替えの読み出しは元のデータから読むので遅い（p95 約 1.17 秒。上限の 1.2 秒に近い）。読み出しが途切れずに続く間は写しが進まず、写しができるのは読み出しが止んでから約 33〜34 秒後（「写しを作っている間の読み出し（#73）」）。

**#75 で決めたこと**

前提：「計測の結果」の「フィルタだけの写しの読み出し（#75）」で、残る行が 1% 未満のフィルタだけの状態を速くする案を測って比べ、「写しから読む」を選んだ。

- 写しから読む（[auto]。Issue #75 の仕様の「案を測って比べる」）：並べ替えの無いフィルタだけの状態も、写し（#57 の案 F）があれば、行を写しから読む。読み方は並べ替えと同じ（行番号のキャッシュから範囲の行番号を読み、その行を写しから M3 で読む）。行番号のキャッシュ（決定 A）と、フィルタだけの先読みの閾値（`FILTER_READ_AHEAD_MIN_FRACTION = 0.01`）は変えない。
- 写しはフィルタのためには作らない（まとめ役の判断）：フィルタだけの読み出しは、写しがあるときだけ使い、写しを作らず、裏の写し作りも始めない。写しが無い間（`copy_mode="background"` で裏で作っている間、`copy_mode="on_sort"` でまだ並べ替えていないとき、作れなかったとき、`close()` で止めたとき）は、今のまま元のデータから読む。理由：写しは 1 億行 × 60 列で約 28GiB あり、作るのに約 30 秒かかる。`copy_mode="on_sort"` のアプリに、並べ替えないのに写しを作らせない。既定の `copy_mode="background"` では、リーダーを作ったときに裏で作り始めた写しが、できた後はフィルタだけの状態にも使われる。
- 写しのスキャンを持つ（[auto]）：リーダーは写しの版ごとに 1 つの `pl.scan_parquet(<写し>, parallel="none")` を持ち、読み出しのたびには作らない。写しのファイルの名前・大きさ・更新時刻（`st_mtime_ns`）が変わったら作り直す。理由：写しは行グループが小さいのでフッターが大きく（1 億行 × 60 列で 30,236,298 バイト。元のデータは 1,948,007 バイト）、読み出しのたびにスキャンを作ると、polars はそのたびにフッターを読んで解く。その分遅れ、50% のフィルタでは元のデータから読むより遅かった（「フィルタだけの写しの読み出し（#75）」の「試したこと」）。
  - 並べ替えのある読み出しも同じスキャンを使う（同じ関数なので一緒に変わる。#75 の範囲の外だが、フィルタだけの状態を遅くしないために要る）。並べ替えの写しからの読み出しは、フッターを解く分だけ速くなると見込む（測っていない）。
  - polars はクエリが終わるとファイルを開いたままにしないので、持っているスキャンの写しが新しい版の写しに消されたときは、行を読むクエリが `FileNotFoundError` を上げ、その読み出しは元のデータから読む（「#57 で決めたこと」の「書き方」と同じ）。
- 最悪の場合：写しが無い間のフィルタだけの状態は今のまま遅い（1 億行 × 60 列で、残る行が 0.1% なら p95 約 0.39 秒、0.01% なら約 0.74 秒。写しを裏で作っている間は取り合うので約 0.40 秒・0.84 秒。「フィルタだけの写しの読み出し（#75）」）。`copy_mode="on_sort"` で並べ替えないアプリでは、フィルタだけの状態はずっと元のデータから読む。足すディスクは無い（写しは並べ替えのためにすでに作る）。

**#90 で決めたこと**

前提：写しを一切作らない指定が無く、写しを作らないアプリ（ribuka/ddviz）は、既定のままリーダーを作った直後に `close()` を呼んでいた。リーダーを作ってから `close()` までの間に裏のスレッドが写しを作り終えると写しが残る（手元、3 行の Parquet で、間に 2ms 置くと 50 回中 49 回、10ms・50ms では 50 回中 50 回残った）。

- 引数（[auto]。Issue #90 の仕様）：`prebuild_copy: bool` を `copy_mode: Literal["background", "on_sort", "never"] = "background"` に置き換えた（0.x なので `prebuild_copy` は残さない）。`"background"` は前の `prebuild_copy=True`、`"on_sort"` は前の `prebuild_copy=False` と同じ振る舞い。
- `"never"`（[auto]。Issue #90 の仕様）：写しを作らず、使わない。裏のスレッドを始めず、読み出しの中でも作らない。`cache_dir` に同じ版の写しがあっても、並べ替えとフィルタだけの状態は元のデータから読む（v0.2.0 と同じ読み方）。古い版の写しも消さない（写しを書かないので、C2 の消す時が無い）。行番号のキャッシュ（決定 A）は今のまま作って使う。`close()` は止めるものが無く、何もしない。理由：作らないことを、作った後に止める形でなく、作る前に決める形にして、競合を無くす。既にある写しも使わないのは、別のリーダーが新しい版を書いて消すのと取り合わず、v0.2.0 と同じ速さ・同じ読み方だと言い切れるようにするため。
- 知らない値（[auto]。Issue に定めが無く、実装で選んだ）：`copy_mode` が 3 つの値（`COPY_MODES`）のどれでもなければ、`__init__` が `ValueError` を上げる。理由：`Literal` は実行時に確かめられず、打ち間違い（例えば `"none"`）が黙って `"on_sort"` と同じ振る舞いになり、作らないつもりの写しを作ってしまうため。
- 最悪の場合：`"never"` のリーダーの並べ替えとフィルタだけの状態は、ずっと元のデータから読む（1 億行 × 60 列で、並べ替えの p95 約 1.2 秒（「並べ替えた順の読み出し（2-6）」の M3、#57 の案 A の 1,287.3ms）、残る行が 0.1% のフィルタで約 0.39 秒、0.01% で約 0.74 秒（「フィルタだけの写しの読み出し（#75）」の、写しの無いリーダー））。#90 では測っていない（読み方は写しの無いリーダーと同じ）。足すディスクは無い。

**#95 で決めたこと**

前提：写しができるまで並べ替えとフィルタの読み出しは遅い（1 億行 × 60 列で、並べ替えの p95 は写しの前に約 1.17 秒、後に約 0.27 秒）。アプリから分かるのは `copy_path()` のファイルがあるかどうかだけで、順番待ち・作っている・失敗したを見分けられず、写し作りの失敗は何も記録されなかった。

- 状態の値（[auto]。Issue #95 の仕様）：`messages.py` の `CopyState = Literal["none", "waiting", "building", "ready", "failed"]`（`__all__` にも足した）。文字列の `Literal` にしたのは、`ReadResponse` の JSON にそのまま入り、`View` などほかのメッセージと同じく polars を import しない `messages.py` に置けるため。
- 入口（[auto]。Issue #95 の仕様）：`LargeTableReader.copy_state()`（読み出しも写しも待たずに返る。`close()` の後も呼べる）と、`ReadResponse.copy_state`（読み出しを終えたときの `copy_state()`。`to_json()` の `"copy_state"`）。`ReadResponse` のフィールドは既定値を持たない（作る所はリーダーとベンチマークだけで、どちらも渡す）。部品のテンプレートと JS は状態を表示しない。
- 決め方（[auto]）：リーダーは、自分が待っている・作っている・作れなかった写しの状態を、写しの名前ごとに持つ（前の「試した」名前の集まりを置き換えた）。`copy_state()` は今の版の写し（`copy_path()`）について、次の順に決める。
  1. `copy_mode="never"` なら `none`（写しがあっても使わないので）。元のファイルが読めない（`os.stat` の `OSError`）ときも `none`。
  2. 写しのファイルがあれば `ready`（このリーダーが作ったものでも、ほかのリーダーやプロセスが作ったものでも、読み出しはそれを使う）。
  3. そうでなければ、持っている状態（`waiting`・`building`・`failed`）。無ければ `none`。
  - 持っている状態を先に読んでから、ファイルを見る。状態を外すのは写しを本当の名前にした後なので、その間に写しができても `none` を返さない。
- `waiting` と `building`（[auto]。Issue の仕様の「別のリーダー・別のプロセスが同じ写しを作っていて、その名前のロックを待つ」は、実装に合わせて読み替えた）：`waiting` は、裏の写しが `_BACKGROUND_COPY`（プロセスの中で 1 つずつ）を待つ間だけ。`building` は、このリーダーが一時のファイルに書いている間（裏の写しが読み出しを待っている間も含む。`copy_mode="on_sort"` の並べ替えの読み出しの中で作っている間も）。
  - 理由：名前ごとの錠（`_cache_lock`）はリーダーごとに持つので、別のリーダーとは分け合わず、別のプロセスとも分けられない。同じ写しを別のリーダー（`copy_mode="on_sort"`）や別のプロセスが作っていても、このリーダーは待たずに自分でも書く（先に本当の名前になった方が使われる）。このリーダーの中で同じ名前の錠を待つのは、同じリーダーのほかの読み出しが書いている間なので、`building` のまま。状態は、このリーダーが自分で知っている事実（していること）だけで決め、別のプロセスの進み具合は調べない（Issue の仕様）。
  - 名前の錠をリーダーの間やプロセスの間で分け合う案は採らない。振る舞い（同時に 2 つ書くこと）が変わり、プロセスの間の錠は #95 の範囲の外。
- `failed`（[auto]。Issue #95 の仕様）：このリーダーで写しが作れなかったとき（polars の誤り、`os.replace` の `OSError` など）。同じ版の写しは閉じるまで作り直さず、読み出しは元のデータから読む（前のまま）。元のファイルが変わって新しい版になれば、その版はまた作る（名前が変わるので）。
  - 失敗のログ（[auto]。Issue #95 の仕様）：標準ライブラリの `logging.getLogger("awesome_datatable_large")` に、写しのパスと例外（`%r` と `exc_info` の traceback）を `WARNING` で出す。裏の写しも、`copy_mode="on_sort"` の読み出しの中の写しも同じ。ほかの状態の移り変わりはログに出さない。
  - 取り消し・`close()` は失敗にしない（[auto]。Issue に定めが無く、実装で選んだ）：裏の写しを `close()` が止めたとき、`copy_mode="on_sort"` の読み出しを `cancel(seq)` が止めたとき（polars が誤りを上げても）は、状態を外し、ログも出さない。`cancel(seq)` の間に polars が誤りを上げたときは、前は `failed` と同じに扱っていた（その版の写しをもう作らない）が、`CancelledResponse` を返すようにした。理由：止めたのはアプリで、写しが作れないのではない。`failed` にすると、そのリーダーが閉じるまで並べ替えが遅いままになる。
  - 同じリーダーの 2 つの読み出しが同じ写しを待っていて、先の方が失敗したときは、後の方は錠を取った後に `failed` を見て作らない（前は、もう一度作っていた）。理由：「閉じるまで作り直さない」を同じリーダーの中で守り、失敗のログを 1 度にする。
- 外から消されたとき（[auto]。今の振る舞いに合わせた）：写しのファイルが消されると、持っている状態が無いので `none`。次の並べ替えの読み出しが作り直し（`copy_mode="background"` は裏で始めて `waiting`・`building`、`copy_mode="on_sort"` はその読み出しの中で作って `ready`）、フィルタだけの読み出しは作らないので `none` のまま。元のファイルが変わったときも、新しい版の名前には状態が無いので、次の並べ替えまで `none`。
  - 裏の写しは、失敗のほかの終わり方ではどれも状態を外す（前は、作れたときだけ「試した」名前から外していた）。理由：始めたときにほかのプロセスが作っていた写しが、その後消されたときにも、次の並べ替えの読み出しが作り直せるようにするため（今の振る舞いの「次の写しの要る読み出しが作り直す」に合わせる）。
- `close()` の後（[auto]。Issue #95 の仕様で実装に任された）：写しがあれば `ready`、失敗していれば `failed`、ほかは `none`（`close()` が止めた裏の写しは、`close()` の後の並べ替えでも始めないので）。`copy_mode="on_sort"` は `close()` の後も読み出しの中で作るので、`building` から `ready` になる。
- 最悪の場合：`waiting` は、同じプロセスのほかのリーダーの写しを待つ間で、読み出しが続く間は写し作りが進まないので長引きうる（「#57 で決めたこと」の「裏の写し作りは読み出しを待つ」）。状態は待っている理由（どのリーダーか、あと何秒か）を伝えない。別のプロセスが同じ写しを作っている間は、このリーダーも `building`（同時に書く。前のまま）。

## 並べ替えとフィルタの画面（2-6）

`static/large_table.js`・`large_table.css` に足した。

- 列のメニュー（2-5）に足す。`filter` が `null` の列には足さない。
  - 並べ替え：`▲ Asc`・`▼ Desc` の 2 つのボタンを横に 1 段で並べたセグメンテッドコントロール（区画は `role="group"`・`aria-label="Sort"`、ボタンの中身は `<span aria-hidden="true">▲</span> Asc` のように印と名前で、アクセシブルな名前は `Asc`・`Desc`）。`aria-pressed` で今の並べ替えを示す。押されていない方を押すとその向きで並べ替え、押されている方をもう一度押すと並べ替えを外す（押されている方にだけ `title="Click again to clear the sort"`）。押すとすぐ効き、メニューは開いたまま。並べ替えは 1 列だけ。2 つのボタンは境目の角を丸めずに 1 つの枠に見せ、メニューの幅に広げず左に寄せる。前は `Sort ascending`・`Sort descending`・`Clear sort` の 3 つのボタンを縦に 3 段で並べていた（#99 で変えた）。理由：列メニューの縦の長さを詰めるため。通常の表の列メニュー（`▲ Asc`・`▼ Desc`）と揃えるため。
  - フィルタ（`form`）：`text`・`choice` は語の検索の欄（`type="search"`、`aria-label="Search <列名>"`）。`choice` はさらに、集計の `values` の値ごとの件数つきのチェックボックス（検索の欄の語で絞って出す。語の分け方は列の索引と同じく Python の `str.split()` の空白）。`number` は `Min`・`Max` の文字の欄（`inputmode="decimal"`）、`datetime` は `type="datetime-local"`（`step="1"`）。どれにも欠損値のフィルタ（`Any`・`Only null`・`No null` のラジオボタン。値は空・`is_null`・`is_not_null`）。
  - [auto] `Apply`（`submit`。Enter でも）で効かせ、`Clear filter` でその列のフィルタを外して効かせる（名前に filter を付ける。付けたのは、前にあった `Clear sort` のボタンと見分けるためだった。`Clear sort` は #99 で無くなったが、名前は変えない）。`Apply` までは下書き（列ごと）で、メニューを閉じても残す。理由：今の表のメニューと同じ操作。メニューは `Apply` の後も開いたままにし、新しい状態の集計を出す。
- 見出し：並べ替えた列は列名の後に向きの印（インラインの SVG の上向き・下向きの三角）と `aria-sort`。フィルタのある列は見出しに `dt-large-filtered` を付け、列名を `--dt-accent` の色にする。
- 左上の角：フィルタがあるときは `<状態の行数> of <全行数> rows`、無ければ `<全行数> rows`。角は応答の届いた状態で数える（新しい状態の最初の応答までは前の状態の数）。
- 行番号の列は `row_numbers`（元の行の位置）を出す（届いていない行は空）。
  - 届いていない行は、並べ替えもフィルタも無いときも空にする（#56）。2-6 の最初の実装は、状態が無いときは位置を出していたが、やめた。理由：アプリのサーバーが読み出しの前に行を絞る（例：ribuka/ddviz の範囲選択の表）と、部品から見て状態が無くても位置と行番号が違い、スクロールの途中で一瞬、行番号ではない数が出る。部品はサーバーが行を絞っているかを知れない。
  - [auto] 例外：列の無い表は読み出しを送らない（2-2）ので、位置を行番号として出す。列の無い表は状態を持てない（並べ替えとフィルタは列のメニューから付ける）。列の無い表でサーバーが行を絞るアプリは位置を見せるが、受け入れる（そうした表を見せるアプリの想定が無い）。
- 状態が変わったら（[auto]）：一番上・今の横の位置のまま、持っている範囲を捨てて、新しい `seq` で `view` を付けて読み直す（送っている途中の要求は止めて取り消しを送る）。新しい状態の行数は最初の応答で分かるので、最初の要求は前の状態の行数で切り詰めない。開いているメニューの集計も新しい `view` で取り直す（集計の保持は列と `filters` の組ごと）。並べ替えもフィルタも無いときの要求には `view` を付けない（2-2 と同じ要求）。
- [auto] 状態が変わった後の最初の応答が `SLOW_VIEW_MS = 300` ms 以内に来なければ、`.dt-large-status` に `Sorting…`（並べ替えがある）か `Filtering…` と `Cancel` のボタンを出す（`dt-large-status-busy`）。`Cancel` で `fetch` を止めて取り消しを送り、状態・行数・一番上の行を前に戻して読み直す。理由：1 億行の並べ替えは数秒かかるので、待っていることと止める入口を見せる。続けて状態を変えたときの「前」は、最後に応答の届いた状態。
- [auto] 状態を変えた後の最初の読み出しが失敗したとき（400 の不正な状態、ほかの状態コード、ネットワークの誤り）は、`Failed to apply the sort or filter.` を出し（次に状態を変えるまで残す）、状態を前に戻す。`console.error` も出す（400 は `failed to apply the sort or filter`、ほかは `failed to load rows`）。理由：400 以外でも、新しい状態の行は届いておらず、待っている印（`Sorting…`）を残すと終わった要求を待ち続けて見える。最初の応答の後の読み出し（スクロール）の失敗は、状態を戻さず `Failed to load rows.`（400 なら `Failed to apply the sort or filter.`）を出す。
- 読み出しの先読みは次のとおり（`readsAhead`）。R3 は `READ_AHEAD_ROWS`・`READ_AHEAD_COLUMNS`、R0 は `VIEW_READ_AHEAD_ROWS = 0`・`VIEW_READ_AHEAD_COLUMNS = 0`（見えている範囲だけを読む）。

  | 状態 | 先読み |
  | --- | --- |
  | 並べ替えもフィルタも無い | R3 |
  | 並べ替えがある（フィルタの有無によらない） | R0（ユーザー判断。「並べ替えた順の読み出し（2-6）」） |
  | 状態を変えた後の最初の読み出し（新しい状態の行数がまだ分からない） | R0 |
  | 並べ替えが無くフィルタだけで、最初の応答が届いた後、残る行の割合 ≥ `FILTER_READ_AHEAD_MIN_FRACTION = 0.01` | R3（#61。「フィルタだけの先読み」） |
  | 並べ替えが無くフィルタだけで、最初の応答が届いた後、残る行の割合 < 0.01 | R0 |

  - 残る行の割合は、表示している状態の行数（応答の `total_rows`。角の `<状態の行数> of <全行数> rows` の前の数）÷ 表の全行数（`TableInfo.total_rows`）。全行数が 0 のときは R0。
  - 「フィルタだけ」は `view.sort === null` かつ `isActive(view)`。フィルタの種類ごとの分岐は持たない（`isActive` がフィルタと数えるものはどれも割合で決める）。
  - 最悪の場合（[auto]）：割合が低くても行がまとまっている表（行の位置と相関する列で絞った表）も R0 になる。割合が閾値以上でも、行がちょうど `SLICE_GAP` より離れて並ぶように作った表では遅くなりうる。どちらも受け入れる（行の散らばりは画面から見えない）。
- 読み出しの応答に `row_numbers` が無ければ、`cells` が無いときと同じく誤りにする（2-3 の E2E の route で作る応答にも `row_numbers` を足した）。理由：開発中で後方互換は要らない（AGENTS.md）。
- 検査：`tests/e2e/test_large_sort_filter.py`（縦長 1,000,000 行）。`Desc` で一番上が最大値・行番号がその元の位置・下向きの印・押された `Desc` をもう一度押すと元に戻る、並べ替えの区画が `role="group"`・名前 `Sort` で `Asc`・`Desc` の 2 つのボタンだけ（`Clear sort` が無い）・2 つの上端が同じ・押された方にだけ `title` が付き・もう一度押すと見出しの印と `aria-sort` が消えて行の順が戻りどちらも `aria-pressed="false"`・`Desc` の後に `Asc` で昇順、`kind` の値を 1 つ選んで `Apply` で角が `<件数> of 1000000 rows`・列名の計算した色が `--dt-accent` と同じ・`Clear filter` で元に戻る、下書きが閉じても残る、`/large/read` を保留すると `Sorting…` と `Cancel` が出て `Cancel` で取り消しが送られ前に戻る、400 と 500 で `Failed to apply the sort or filter.` が出て前に戻る（500 では 300ms を過ぎても `Sorting…` に変わらない）。名前が `constructor`・`__proto__` の列のメニューで値を選んで `Apply` すると、その列のフィルタだけが送られる。保留した route は `held_routes` に、400 のコンソールのエラーは `expected_console_errors` に入れる。デモ（`tests/e2e/large_demo_app.py`）の `/large/read` は `read` の `ValueError` も 400 にした。先読みの検査は「フィルタだけの先読み」に書いた。

## 式のフィルタ（#59）

ribuka/ddviz の Viewer で、列ごとのフィルタでは書けない行の絞り込み（`or`、列どうしの比べ合いなど）を polars の式で書くために足した。

前提（ユーザー判断、または Issue の [auto] の決定）：行の数と順を変える加工にはせず、部品の view の中の「式のフィルタ」にする（Viewer の土台の行番号・足した列のファイルを崩さない）。式を polars の式にするのはアプリが渡す `compile_expression` で、部品は文字列を評価しない（任意の文字列を評価すると任意のコードが動く。許可した関数だけの検査は ddviz 側にある）。列ごとのフィルタとは AND。式は 1 つ（式の中で `&`・`|` で組める）。

- 状態の JSON：`ViewFilters.expression: str | None`（`filters` の `"expression"`。文字列か `null`）。前後の空白を除き、空白だけなら無い（`None`）。`__bool__`・`to_json`・`from_json` に入れた。`columns()` は列ごとのフィルタの列だけを返す（式の使う列は `compile_expression` しか知らない）。
- 読み手：`LargeTableReader.__init__` の `compile_expression: Callable[[str], pl.Expr] | None = None`。`expression_filter(view)` が式を作って検査し、`read` と `column_stats` の両方が呼ぶ。断りはすべて `ValueError`（アプリが 400 にする）。
  - 関数が無い：`Expression filters are not available.`
  - 関数の `ValueError`：その文のまま（投げ直さずにそのまま上げる）。
  - [auto] polars が式を評価できない（無い列、比べられない型、正規表現の誤りなど）：`The expression filter cannot be used: <polars の文の 1 行目>`。理由：polars 2.0.0 では無い列が `ColumnNotFoundError`、文字列と数の比較が `ComputeError` で、どちらも `ValueError` ではなく、アプリの 400 の道に乗らない。
  - Boolean の 1 列でない：`The expression filter must give true or false (it gives <型>).`。型は表の見出しと同じ `dtype_label`（`i64` など）。[auto] 2 列以上を返す式（`pl.col("a", "c") > 0` など）は `(it gives 2 columns)`。理由：`filter` に複数列の式を渡したときの意味を部品が決めない。
  - [auto] 検査は表のスキーマの空の `LazyFrame` で式を `collect` して行う。理由：スキーマを求めるだけ（`collect_schema`）では文字列と数の比較が通ってしまい、行を読むときに初めて polars の誤り（500）になる。空のフレームなら行を読まずに型の誤りまで出る。最悪の場合、空のフレームでだけ誤りになる式を断る（見つかっていない）。行を読む途中の polars の誤りは `ValueError` にしない（ファイルの読めない誤りと見分けられない）。
- 絞り方：式の結果を入力の列だけのフレームで `with_columns` で 1 列（`__expression__`。入力の列の名前とぶつかれば前に `_` を足す）にしてから `with_row_index` で行番号を足し、列ごとのフィルタの条件（`filter_condition`）とその列を `&` で結んで 1 回の `filter` にする。理由（クロスレビューの指摘）：行番号を足した後で式を評価すると、`pl.all()` や型のセレクタが行番号の列まで選び、polars で入力に同じ式をかけた結果と違う（`a=[1,1,1]`・`b=[1,1,1]` に `pl.sum_horizontal(pl.all()) > 2` で 0 行のはずが 2 行になった）。式は入力の全行の上で評価される（`pl.col("a") > pl.col("a").mean()` のような式も、polars で同じ式で絞った行と同じ）。null になった行は落ちる（polars の `filter` と同じ）。並べ替えは絞った後の行に効く。
- [auto] 選ぶ列：式があるときは列を選ばず、全部の列に式の結果と行番号を足す（行番号の名前は全部の列と式の結果の列の名前とぶつからないように `_` を足す）。理由：式の使う列は分からない（`meta.root_names()` は正規表現の列名や `pl.all()` を名前にしない）。polars の射影の押し下げで、実際に読むのはクエリが使う列だけになる（`explain()` で `PROJECT 2/3 COLUMNS` を確かめた）。式が無いときは今まで通り使う列だけを選ぶ。
- キャッシュ：キーの `filters` に式の文字列をそのまま入れる（`View.to_json()` に入るので、キーの作り方は変えていない）。同じ文字列（前後の空白を除いたもの）なら同じキャッシュを使い、違えば別のファイル。`CACHE_FORMAT` は変えない（式の無い view のキーは前と同じ）。
- [auto] 集計：列の集計は全行のまま（求め直さない）で、式は印（`in_filter`）を付けない。`column_stats` は式の検査だけをする。理由：Issue の「今のフィルタと同じ」に合わせた。今の列ごとのフィルタも集計を絞らず印を付けるだけで、式は 1 つの列のフィルタではないので付ける印が無い。式ごとに集計を数え直すと、列ごとの集計の保持（読み手の一生で 1 回）を崩す。
- 画面（`large_table.js`）：
  - 状態に `expression`（文字列か `null`）を足した（`filters` の中ではなく横に持ち、`viewJson` で `filters.expression` にする）。`hasFilters` は式も数える（角の `<行数> of <全行数> rows`、`Filtering…`、行番号の列は今のフィルタと同じ出し方）。列のメニューの変更（並べ替え・フィルタ）は式を保つ。集計の保持のキーには式を入れない（集計が変わらないので）。
  - ハンドルの `setExpressionFilter(text | null)`：今の状態の式を替えて一番上から読み直す（`applyView`）。前後の空白を除き、空白だけと `null` は式を外す。文字列でも `null` でもなければ `TypeError`。[auto] 表の情報の届く前に呼ばれたら、`ready` の後に効かせる。部品に式を打つ欄は作らない。
  - ハンドルの `expressionFilter()`：今の状態の式か `null`。
  - [auto] `mountLargeTable` の省略できる `options.onError(message)`。理由：ddviz は表を作るときに 1 度だけ渡せばよく、`setExpressionFilter` の呼ぶたびに渡さなくてよい。呼ぶのは、`setExpressionFilter`（式を付けるもの）で変えた状態の最初の読み出しが 400 で断られたときだけ。400 の本文の `{"error": ...}` を読んで渡す（読めなければ `Error` の文）。`onError` が投げた誤りは `console.error` に出す。
  - [auto] 断られたら（400）：前の状態に戻し、前の状態に式があればそれも外して読み直す（Issue の「式を外した view に戻し」）。理由：ddviz の画面は `expressionFilter()` が `null` になったことで「式が効いていない」と分かる。前の式に戻すと、アプリは別の式が残っていることを知る手段が要る。`onError` が無ければ今の出し方（`Failed to apply the sort or filter.`）。400 以外の失敗と、式を付けない変更の 400 は今まで通り（前の状態に戻すだけ）。
- 検査：`tests/test_large_expression.py`（2 つのファイル・4 行ずつの行グループで、`(a > 1) | (b == "x")`・`a > c`・null を含む列の式を、列ごとのフィルタあり・なし、並べ替えあり・なしで読み、`pl.scan_parquet(...).filter(...)` と行番号と値を比べる。断りの文、式ごとのキャッシュ、同じ式のキャッシュの再利用、集計が変わらないこと）、`tests/test_large_messages.py`（JSON）、`tests/e2e/test_large_expression_filter.py`（デモの `demo_compile_expression` は `<列> <演算子> <数>` だけを受ける。`setExpressionFilter("row < 10")` で角が `10 of 1000000 rows`・`null` で戻る、列のメニューのフィルタと AND、断られる式で `onError` に文が渡り式の無い状態に戻る、`onError` の無い表では `Failed to apply the sort or filter.`）。

## 今の表と共有する部分

- 共有するのは見た目（`--dt-*` の CSS 変数）とフィルタ・検索の意味（`filter_expression`、整数の範囲での比較 `bound_condition`、型の表 `dtypes.py`）。（ユーザー判断）
- 大規模用の部品は、これらを写さず `awesome_datatable` のものを使う。
  - 理由：意味を一か所に保つため。
  - 今の表の公開 API とテストを変えずに共有できる形に切り出すのは 2-1 でする。
- 大規模用の部品（`reader.py`）が `awesome_datatable` から使う関数（2-1 で決定。2-5 で列の集計の関数を足した。「列ごとの集計（2-5）」）：
  - `query.filter_condition(state, searched, schema)`：フィルタと検索の条件式の芯。
    - `filter_expression(state, config, schema)` の本体を移したもの。違いは、全体の検索で探す列を `search_columns(config, schema)` で求めず、引数 `searched`（列名の並び）で受けることだけ。`filter_expression` は `filter_condition(state, search_columns(config, schema), schema)` を返すだけにした。
    - 理由：大規模用の部品には `TableConfig` が無い（列の設定はスキーマから自動）ので、`TableConfig` なしで今の表と同じ意味を使うため。
    - 使うのは `TableState` の `search`・`text`・`equals`・`ranges`・`nulls` だけで、`sort_by`・`descending`・`absolute`・`page`・`page_size`・`parts` は読まない。
  - `state.parse_bound(text, kind)`：範囲の境界の文字列の読み方。`kind` は `"number"` か `"datetime"`。
    - 空（前後の空白を除いて）なら `None`、`"datetime"` は `datetime.fromisoformat`、`"number"` は整数で書かれていれば `int`（整数の列と精度を落とさず比べる）、そうでなければ `float`。読めなければ `ValueError` をそのまま上げる。
    - 今の表の `_parse_bound(raw, column, key)` はこれを呼び、`ValueError` を今と同じ `invalid bound for {key!r}: {raw!r}` に包み直す。
    - 理由：大規模用の部品は境界を JSON の文字列で受ける（JS の数値は 2⁵³ を超える整数の精度を失う）ので、同じ読み方を `ColumnConfig` なしで使うため。
  - `histograms.count_column_histograms(frame, names, schema)`（2-5）：`count_histograms` の本体を移したもの。列名の並びを受ける。
  - 変えずにそのまま使うもの（すでに `TableConfig` に依存しない）：`histograms.bin_kind`・`histograms.has_top_values`・`counts.value_counts`・`counts.counts_by_value`（2-5）、`bounds.bound_condition`（整数の範囲での比較）、`dtypes.py` の型の表（`INTEGER_BITS`・`integer_range`・`UNSIGNED_TYPES`・`SHORT_TYPE_NAMES`・`physical_type`）、`formatting.format_value`・`formatting.dtype_label`（読み出しの応答の値と型の名前）、`query.search_terms`。
- 2-1 の切り出し方の決定（[auto]）：
  - `filter_condition` は別のモジュールでなく `query.py` の中に置く。理由：既存のテストが `awesome_datatable.query` から `filter_expression`・`search_columns`・`search_terms` を import しているので、別のモジュールへ移すとテストを変えるか、AGENTS.md が禁じる再 export が要る。
  - フィルタの状態に新しい dataclass を作らず、公開の `TableState` のフィルタのフィールドを使う。理由：意味が同じフィールドを二重に定義しないため。大規模用の部品は JSON から `TableState` を作り、並べ替えやページのフィールドは既定値のまま持つ。
  - `parse_bound` は `bounds.py` でなく `state.py` に置き、`_parse_bound` はそれを包む。理由：`bounds.py` に置くと `bounds.py` → `state.py`（`Bound`）→ `bounds.py` の循環になる。
  - `filter_condition` と `parse_bound` は `awesome_datatable` の `__all__` に足さない（`filter_expression`・`search_terms` と同じくモジュールの中の関数）。理由：`__all__` を変えると今の表の公開 API が変わる。
  - テストは新しい `tests/test_shared_filters.py` に置き、既存のテストのファイルは変えない。
- CSS は、今の表と同じ名前の `--dt-*` 変数を使い、ページが今の表と同じ変数を上書きすれば両方の見た目が変わるようにする（2-7）。
  - 既定値は `large_table.css` にも `datatable.css` と同じセレクタ・同じ値で持つ。理由：polars を import しないアプリ（ddviz の UI のプロセス）は `awesome_datatable` を import せずに大規模用の表を使うので、`datatable.css` を探さずに `large_table.css` だけで見た目が決まる必要がある。写したものがずれないことは `tests/test_large_css.py` で守る（「見た目（2-7）」）。

## 計測の条件とゲート①

この節の「計測の条件」と「ゲート①の判断基準」は、まとめ役（ユーザーから委任を受けた全体の調整役）が決めた条件。

**計測の条件**

- データ：tmp/ の下に生成し git に入れない。
  - 縦長：1 億行 × 60 列（int64 10・float64 30・低カーディナリティの文字列 10・datetime 5・bool 5）、polars の write_parquet の既定（zstd、既定の行グループ）。
  - 横長：1 万行 × 10 万列（float64）。ファイルを開く時間（スキーマ・メタデータの読み込み）は記録だけで判定に使わない。
- 読み出し：開いた後に、ランダムな位置の 100 行 × 50 列を 200 回読み、p95 を求める。縦長・横長の両方で判定する。
- 並べ替え：縦長の float64 の 1 列で並べ替え、行番号の並びをディスクに書くまでの時間とピークメモリ。文字列の 1 列でも測り記録する（判定は float64）。
- 3 回測り、時間は中央値、メモリは最大で判定し、ばらつき（最小〜最大）も記録する。メモリは uv のランチャーを含むプロセスツリー全体で測る。
- 計測のマシン：開発者のマシン（31GB、12 コア）。CI では判定しない。

**ゲート①の判断基準**

- 読み出しの p95 が 300ms 以下、並べ替えのキャッシュ作成が 60 秒以内・ピークメモリ 4GiB 以内なら推奨案。
- 満たせなければ代案を比べ、超えた基準の数が一番少ない案（同数なら p95 が小さい案）で進める。
- どの案も「p95 が 1 秒を超える、またはピークが 8GiB を超える、またはキャッシュ作成が 180 秒を超える」ときだけ、止めてまとめ役に聞く。
- 判定と選んだ案は 1-1・1-2 の PR で docs/spec.md に書く。

## 計測の結果

1-1・1-2 の PR で、結果とゲート①の判定、選んだ案をここに書く。

### 縦横の読み出し（1-1）

1-1 が判定するのは、ゲート①のうち読み出しの基準（p95 ≤ 300ms、止める条件は p95 > 1 秒）だけ。並べ替えのキャッシュの基準は 1-2 で判定する。

**計測の環境**

- 計測の日付：2026-12-06（30 回の実行は 23:41〜23:49（日本時間））
- マシン：開発者のマシン。RAM 31GiB（33,397,133,312 バイト）、6 コア 12 スレッド（論理プロセッサ 12）、64 ビットのデスクトップ向けの OS（版 10.0.26200。`peak_wset` が読める OS）、NVMe の SSD（2TB）
- Python 3.13.13、polars 2.0.0（engine は既定の `"auto"`）
- 計測中は他の重い処理を動かしていない。OS のファイルキャッシュは消していない（消すには管理者の権限が要る）。

**データ**

| データ | 行 × 列 | 型 | ファイルの大きさ | 行グループ | 生成の時間 |
| --- | --- | --- | --- | --- | --- |
| 縦長 `tall.parquet` | 100,000,000 × 60 | Int64 10・Float64 30・String 10・Datetime(us) 5・Boolean 5 | 30,123,199,925 バイト（28.1GiB） | 382 個（262,144 行 × 381 と最後の 123,136 行） | 32.9 秒 |
| 横長 `wide.parquet` | 10,000 × 100,000 | Float64 100,000 | 7,543,955,605 バイト（7.0GiB） | 1 個（10,000 行。フッターは 16,596,664 バイト） | 40.5 秒 |

- どちらも zstd。縦長は `sink_parquet(..., compression="zstd", row_group_size=512**2)`、横長は `write_parquet` の既定で書いた。
- 縦長は、行を 10 行グループ（2,621,440 行）ずつの `LazyFrame` に分けて `pl.concat` でつないでから `sink_parquet` で書く。
  - 理由：全行を 1 つの `pl.int_range` で作ると、書くときのピークメモリが行数とともに増えた（3,000 万行で 6.0GiB）。分けると増えない（同じ 3,000 万行で 3.4GiB）。値は行番号の hash なので、分け方で変わらない。
- 行グループの数と大きさは polars では読めないので、一度だけ pyarrow で確かめた（パッケージにも dev の依存にも足していない）：
  `uv run --with pyarrow python -c "import pyarrow.parquet as pq; m = pq.ParquetFile('tmp/large_table/tall.parquet').metadata; print(m.num_row_groups, {m.row_group(i).num_rows for i in range(m.num_row_groups)})"`

**再現のコマンド**

```sh
uv run -m benchmarks.large_table.generate          # tmp/large_table/tall.parquet・wide.parquet を作る（あれば作り直さない。--force で作り直す）
uv run -m benchmarks.large_table.generate --check  # スキーマと行数・列数を条件と比べる
uv run -m benchmarks.large_table.run_reads         # 30 回の計測。種 1 の 10 回 → 種 2 → 種 3 の順
uv run -m benchmarks.large_table.summarize         # 下の表と選んだ案を出す
```

- `run_reads` は、1 回ずつ別々のプロセスで
  `uv run --with psutil -m benchmarks.large_table.process_tree --out <data>_<案>_seed<種>_memory.json -- uv run -m benchmarks.large_table.read_ranges --data <data> --variant <案> --seed <種> --out <data>_<案>_seed<種>.json`
  を動かす。結果は `tmp/large_table/results/` に、1 回につき読み出しの JSON とメモリの JSON の 2 つ（30 回で 60 個）。
- 1 回の読み出しの時間：組んだクエリの `collect()` を呼ぶ直前から DataFrame ができるまで（案 B は 1 つ目のブロックの `collect()` の前から、ブロックをつないで 100 行 × 50 列を切り出すまで）を `time.perf_counter` で測る。JSON への変換は含めない。
- p50 は 200 回の中央値（`statistics.median`）。p95 は 200 回を並べた 190 番目（1 から数える）の値。
- ファイルを開く時間：`pl.scan_parquet(path)`、`collect_schema()`、`select(pl.len()).collect()` までの時間。記録だけで判定に使わない。
- ピークメモリ：uv のランチャーを含むプロセスツリー（uv → python のランチャー → python）で、プロセスごとに見えた最大の `peak_wset` を足した値。参考の「同じ時刻の rss の合計の最大」は、どの行もピークメモリとの差が 0.02GiB 以内だった。

**結果**

時間は ms。p50 は 3 回の中央値、p95 は 3 回の中央値と（最小〜最大）、最大は 3 回の中の最大、ピークメモリは 3 回の最大。

| データ | 案 | 開く時間 中央値（最小〜最大） | p50 | p95 中央値（最小〜最大） | 最大 | ピークメモリ |
| --- | --- | --- | --- | --- | --- | --- |
| 縦長 | R0 | 15.7（9.6〜40.3） | 57.8 | 76.4（46.5〜89.9） | 107.6 | 0.29GiB |
| 縦長 | R1 | 23.5（9.4〜28.6） | 58.8 | 70.6（44.8〜88.1） | 94.8 | 0.27GiB |
| 縦長 | R2 | 16.4（9.2〜20.1） | 74.8 | 88.7（52.7〜98.6） | 116.1 | 0.30GiB |
| 縦長 | R3 | 16.2（9.2〜17.6） | 73.6 | 95.9（55.2〜101.8） | 264.0 | 0.33GiB |
| 縦長 | B | 16.0（9.1〜18.3） | 165.1 | 210.0（130.7〜262.9） | 330.5 | 0.56GiB |
| 横長 | R0 | 260.9（247.0〜399.9） | 40.6 | 52.4（38.1〜54.6） | 69.1 | 0.33GiB |
| 横長 | R1 | 288.3（176.2〜380.1） | 40.2 | 49.0（41.7〜52.0） | 97.4 | 0.33GiB |
| 横長 | R2 | 327.1（199.4〜456.1） | 51.1 | 59.9（53.8〜63.4） | 81.4 | 0.37GiB |
| 横長 | R3 | 264.2（207.4〜406.6） | 49.4 | 58.1（55.2〜63.6） | 77.5 | 0.42GiB |
| 横長 | B | 351.8（278.8〜439.1） | 77.6 | 92.1（83.5〜109.6） | 132.1 | 0.41GiB |

**判定（読み出しの基準 p95 ≤ 300ms）**

縦長・横長の両方で p95（3 回の中央値）が 300ms 以下のときだけ満たすとする。

| 案 | p95（縦長と横長の大きいほう） | 300ms 以下 |
| --- | --- | --- |
| R0 | 76.4 | 満たす |
| R1 | 70.6 | 満たす |
| R2 | 88.7 | 満たす |
| R3 | 95.9 | 満たす |
| B | 210.0 | 満たす |

- 止める条件（どの案も p95 が 1 秒を超える）には当たらない。

**選んだ案：推奨案「範囲で読む（案 R）」、先読みは R3（上下に 1,000 行ずつ・左右に 50 列ずつ、2,100 行 × 150 列）**

- 理由：選び方の 1 による。R0 が縦長・横長の両方で p95 ≤ 300ms を満たしたので、API は「範囲で読む」。R0〜R3 はどれも両方で満たし、その中で読む量が一番多いのは R3。
- R3 の p95 は縦長で 95.9ms（3 回の最大でも 101.8ms）で、基準の 300ms まで余裕がある。

**気づいたこと**

- 案 B は案 R の 2〜3 倍遅い（縦長の p95 210.0ms）。262,144 行ぶんの列を読むため。近くの要求でブロックを使い回す速さはこの計測では測っていない（Decisions のとおり）。
- 先読みを増やしても時間はあまり増えない（縦長の p95 は R0 の 76.4ms に対して R3 で 95.9ms）。読み出しの時間の多くは、読む行の数ではなく、列ごとのページを読み解く固定の分と思われる。
- 横長は開く時間が 250〜400ms かかる（10 万列のフッター 16.6MB を読む）。開いた後の読み出しは縦長より速い。
- 縦長の時間は種 1 → 2 → 3 の順に遅くなった（R0 の p95 46.5 → 76.4 → 89.9ms）。縦長（28.1GiB）は RAM に乗り切らないので、OS のファイルキャッシュに残っている部分の違いで時間が変わる。種 1 の位置は、スクリプトを試すときに R0 と B で一度ずつ読んでいたので、キャッシュに残っていた分だけ速く出た可能性がある。どの案の p95 も 3 回の最大で 300ms を下回るので、選んだ案は変わらない。
- R3 の縦長で 1 回だけ 264.0ms の読み出しがあった（種 2）。p95 には効かないが、基準の 300ms に近い外れ値がまれに出る。

### 並べ替えのキャッシュ（1-2）

1-2 が判定するのは、ゲート①のうち並べ替えのキャッシュの基準（`f00` の作成の時間の中央値 ≤ 60 秒・ピークメモリの最大 ≤ 4GiB）。

**計測の環境**

- 計測の日付：2026-12-06（18 回の実行は 23:58〜23:59（日本時間））
- マシン：1-1 と同じ開発者のマシン。RAM 31GiB（33,397,133,312 バイト）、6 コア 12 スレッド（論理プロセッサ 12）、64 ビットのデスクトップ向けの OS（版 10.0.26200）、NVMe の SSD（2TB）
- Python 3.13.13、polars 2.0.0（engine は既定）
- 計測中は他の重い処理を動かしていない。OS のファイルキャッシュは消していない（消すには管理者の権限が要る）。

**データ**

- 1-1 の縦長 `tall.parquet`（100,000,000 行 × 60 列、30,123,199,925 バイト、行グループ 382 個）をそのまま使った（1-1 で `generate` が作ったファイル）。
- 測る列：float64 の `f00`（判定に使う）と、文字列の `s00`（`v00`〜`v19` の 20 種類。記録だけ）。どちらも欠損値は無い。
- 列の大きさ（Parquet の列チャンクの合計。1-1 と同じく一度だけ pyarrow で読んだ）：`f00` は圧縮後 751,888,115 バイト（圧縮前 800,062,973）、`s00` は圧縮後 60,438,499 バイト（圧縮前 62,621,390）。

**再現のコマンド**

```sh
uv run -m benchmarks.large_table.generate              # tmp/large_table/tall.parquet を作る（あれば作り直さない）
uv run -m benchmarks.large_table.run_sort_cache        # 18 回の計測。1 回目の 6 組 → 2 回目 → 3 回目の順
uv run -m benchmarks.large_table.summarize_sort_cache  # 下の表とゲート①の最終の判定を出す（1-1 の結果も同じ results/ から読む）
```

- `run_sort_cache` は、1 回ずつ別々のプロセスで
  `uv run --with psutil -m benchmarks.large_table.process_tree --out sort_<列>_<案>_run<回>_memory.json -- uv run -m benchmarks.large_table.sort_cache --column <列> --form <案> --run <回> --out sort_<列>_<案>_run<回>.json`
  を動かす。結果は `tmp/large_table/results/` に、1 回につき作成の JSON とメモリの JSON の 2 つ（18 回で 36 個）。
- 各案の書き方（昇順・安定。行番号は `with_row_index("row")` の `UInt32`。`lazy = pl.scan_parquet("tmp/large_table/tall.parquet")`）：
  - A：`lazy.select(<列>).with_row_index("row").sort(<列>, maintain_order=True).select("row").sink_parquet(<パス>, compression="zstd")`
  - B：同じ並びの `select("row")` を `.collect()` してから `write_ipc(<パス>, compression="uncompressed")`
  - C：A の `select("row")` を `select(<列>, "row")` にして `sink_parquet(<パス>, compression="zstd")`
- 作成の時間：`scan_parquet` を呼ぶ前から、キャッシュのファイルを書き終えて閉じるまで（`sink_parquet`・`write_ipc` が戻るまで）を `time.perf_counter` で測る。Python の起動と polars の import は含めない。
- コマンド全体の時間：`process_tree` から見た、uv のランチャーを起動してから終わるまで（参考）。
- ピークメモリ：uv のランチャーを含むプロセスツリー全体（uv → python のランチャー → python）で、プロセスごとに見えた最大の `peak_wset` を足した値。プロセスの一生の最大なので、作成の後の確認の分も含む。参考の「同じ時刻の rss の合計の最大」は、どの行もピークメモリとの差が 0.09GiB 以内だった。
- 書けたことの確認：各回の後に、キャッシュの行数・行番号の型・ファイルの大きさを記録した。1 回目だけ、キャッシュの先頭と末尾の 1,000 行について、元のデータの値（`with_row_index` と `is_in` で引く）が昇順に並び、同じ値では行番号が昇順であることを確かめた（C は、キャッシュに入れた値が元の値と同じことも確かめた）。確認の時間は 0.13〜0.37 秒。`f00` の 3 案では 1 回目（確認あり）のピークメモリは 3 回の最大にならなかったので、判定は確認の分を含まない値でしている（`s00` の B だけは 1 回目が最大で、2・3 回目との差 0.20〜0.28GiB は、確認の無い回どうしのばらつき（`f00` の C で 0.29GiB）と同じ程度）。
- キャッシュのファイルは `tmp/large_table/cache/<案>-<列>-<回>/` に書き、確認と記録の後に消した。

**結果**

作成の時間は 3 回の中央値と（最小〜最大）、コマンド全体の時間は 3 回の中央値、ピークメモリは 3 回の最大と（最小〜最大）。ファイルの大きさは 3 回の最大（回によって数百〜2 万バイトほど違うときは最小も書く）。

| 列 | 案 | 作成の時間 秒 中央値（最小〜最大） | コマンド全体の時間 秒 中央値 | ピークメモリ GiB 最大（最小〜最大） | キャッシュのファイルの大きさ | 60 秒・4GiB |
| --- | --- | --- | --- | --- | --- | --- |
| `f00` | A | 2.5（2.1〜2.6） | 3.3 | 2.64（2.48〜2.64） | 371,904,933 バイト（355MiB）（最小 371,903,315） | 満たす |
| `f00` | B | 1.8（1.7〜1.9） | 2.9 | 2.70（2.62〜2.70） | 400,167,802 バイト（382MiB）（最小 400,167,098） | 満たす |
| `f00` | C | 3.6（3.4〜3.8） | 4.6 | 2.88（2.59〜2.88） | 816,789,130 バイト（779MiB）（最小 816,769,992） | 満たす |
| `s00` | A | 1.5（1.4〜1.6） | 2.5 | 3.51（3.43〜3.51） | 302,117,144 バイト（288MiB） | 記録だけ |
| `s00` | B | 1.5（1.5〜1.6） | 2.6 | 3.67（3.39〜3.67） | 400,203,706 バイト（382MiB） | 記録だけ |
| `s00` | C | 1.7（1.7〜1.8） | 2.7 | 3.64（3.48〜3.64） | 302,404,551 バイト（288MiB） | 記録だけ |

- 18 回すべてで、キャッシュの行数は 100,000,000、行番号の型は `UInt32` だった。1 回目の並びの確認は 6 組すべてで成功した。
- `f00` は A・B・C のどれも 60 秒・4GiB を満たす。止める条件（180 秒・8GiB）にも当たらない。

**気づいたこと**

- 作成はどの案も数秒で終わり、60 秒の基準より 1 桁以上短い。30GB のファイルでも、並べ替えに読むのは 1 列（`f00` で約 720MiB）だけだから。
- B（メモリに集めてから IPC で書く）が一番速く、A（ストリーミングで Parquet に書く）とのピークメモリの差は 0.06GiB だった。行番号だけなら集めても 400MB なので、「ストリーミングで書くのでピークメモリが小さい」という A の推奨の理由は、この規模では差として表れなかった。ピークの多くは並べ替えそのもの（値と行番号を全部メモリに持つ）による。
- C は値も書くので `f00` で A の 2.2 倍の大きさになり、作成も一番遅い。`s00` は値の種類が少なく、並べ替えた後は同じ値が続くので、C でも A とほぼ同じ大きさになる。
- `s00`（文字列）は `f00` よりピークメモリが 0.76〜0.97GiB 大きい（3.4〜3.7GiB）。判定には使わないが、文字列の列の並べ替えでは 4GiB に近づく。
- A・C（Parquet）と B（IPC）のファイルの大きさは、同じ列・同じ案でも回によって少し違う。並べ替えた結果を書く単位（チャンク）の切れ目が、並列の処理によって回ごとに違うためと思われる。行番号の並びは安定な並べ替えなので毎回同じ。
- OS のファイルキャッシュは消していないので、`f00` の列（約 720MiB）は 1-1 の計測や前の回で読んだ分がキャッシュに残っていた可能性がある。キャッシュに無くても、NVMe の SSD から 720MiB を読む時間は数秒の上乗せで、60 秒の基準に対する判定は変わらない。

### 応答を作る時間（2-2）

R3 の大きさ（2,100 行 × 150 列）の `LargeTableReader.read` と `json.dumps(response.to_json())` の時間。記録だけで、判定には使わない（「読み出しの API」の 2-2 で決めたこと）。

**計測の条件**

- データ：`benchmarks.large_table.generate.tall_frame(2_100)` を collect したもの（60 列）を、列の名前を変えて横に並べ、先頭の 150 列にした `DataFrame` の `LazyFrame`（int64・float64・文字列・datetime・bool。欠損値なし）。メモリの上の表なので、ディスクを読む時間は含まない。
- 要求：`rows=(0, 2100)`、`columns=(0, 150)`。1 回読んでから、`read` と `json.dumps` を 20 回ずつ 3 回測った。
- JSON は 3,600,569 バイト。
- 環境：1-1 と同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200）、Python 3.13.13、polars 2.0.0。計測中は他の重い処理を動かしていない。
- スクリプトは `tmp/` に置き、計測の後に消した。

**結果**（各回の 20 回の中央値と最小〜最大。ms）

| 回 | `read` | `json.dumps` | 合計 |
| --- | --- | --- | --- |
| 1 | 125.1（110.5〜155.7） | 14.4（13.9〜17.0） | 139.5（124.9〜170.9） |
| 2 | 124.6（108.2〜133.2） | 14.2（13.9〜24.2） | 139.4（122.5〜148.5） |
| 3 | 127.3（110.8〜143.3） | 14.4（14.0〜27.0） | 142.6（125.1〜170.4） |

- 3 回の中央値の中央値は、`read` 125.1ms・`json.dumps` 14.4ms・合計 139.5ms。最小〜最大は 3 回を通して、`read` 108.2〜155.7ms・`json.dumps` 13.9〜27.0ms・合計 122.5〜170.9ms。
- `read` のほとんどは、315,000 個の値を `format_value` で 1 つずつ文字列にする Python の処理（データはメモリの上にあるので `collect()` は小さい）。ディスクから読む縦長の表では、これに 1-1 の R3 の `collect()` の時間（p95 95.9ms）が加わり、合計は 300ms に近づく。
- 中央値は 200ms を下回るので、変換を速くする Issue は今は作らない。

### 列の集計の時間（2-5）

1 億行の 1 列の `LargeTableReader.column_stats` の時間。記録だけで、基準は設けない（[auto]。ゲート①に集計の基準は無い。メニューを開いたときだけで、`Loading…` を出す）。

**計測の条件**

- データ：`uv run -m benchmarks.large_table.generate --data tall` の `tmp/large_table/tall.parquet`（1 億行 × 60 列、30,123,199,925 バイト。同じ版の polars で作った同じファイルを使い、作り直していない）。
- 列：`f00`（浮動小数）・`i00`（整数）・`t00`（日時）・`s00`（文字列）・`b00`（真偽値）。名前は `benchmarks/large_table/generate.py` の `tall_column_names()` で確かめた。
- 各列で、新しい `LargeTableReader([<パス>], cache_dir=<tmp の空のディレクトリ>)` を作り、`column_stats` の 1 回目（保持した結果を使わない）を 3 回測った。`reader` を作る時間（スキーマと行数の読み込み）は含まない。
- 環境：1-1 と同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200）、Python 3.13.13、polars 2.0.0。計測中は他の重い処理を動かしていない。OS のファイルのキャッシュは消していない（同じ列の 2 回目と 3 回目は、1 回目に読んだ列のページがキャッシュに残りうる）。
- スクリプトは `tmp/` に置き、計測の後に消した。

**結果**（3 回の中央値と最小〜最大。秒）

| 列 | 型 | 中身 | 中央値 | 最小〜最大 |
| --- | --- | --- | --- | --- |
| `f00` | f64 | ヒストグラム 20 本 | 3.90 | 3.53〜3.93 |
| `i00` | i64 | ヒストグラム 20 本 | 2.15 | 2.12〜2.21 |
| `t00` | datetime[μs] | ヒストグラム 20 本 | 2.11 | 2.05〜2.39 |
| `s00` | str | 件数だけ | 0.026 | 0.024〜0.074 |
| `b00` | bool | 値 2 個 | 3.42 | 3.34〜3.59 |

- ヒストグラムの列は列を 3 回読む（欠損値の数、最小と最大、本の件数）。`s00` は欠損値の数だけで、Parquet の統計で答えが出るので速い。`b00` は値を文字列にしてから数える（`value_counts`。今の表と同じ）ので、ヒストグラムの列と同じくらいかかる。
- どの列も 4 秒以内。メニューを開いてから出るまでの間は `Loading…` を出し、2 回目からは保持した結果を出す。

### 並べ替えた順の読み出し（2-6）

1-1 で測ったのは「続いた行の範囲」を読む時間で、並べ替えた順の行（ファイルのあちこちに散らばる行）を読む時間は測っていなかった。2-6 の最初に、キャッシュの行番号で元のデータの行を読む方法と、状態がある間の先読みの量を測った。基準と止める値はゲート①にそろえる（Issue #42 の [auto] の決定）。

**計測の条件**

- データ：`uv run -m benchmarks.large_table.generate --data tall` の `tmp/large_table/tall.parquet`（1 億行 × 60 列、30,123,199,925 バイト。1-1 と同じファイルを使い、作り直していない。`--check` で条件と合うことを確かめた）。
- 状態：(a) `f00` の昇順の並べ替え（行がファイル全体に散らばる、悪い場合。100,000,000 行）、(b) `f00 < 0.5` のフィルタだけ（行番号は昇順、50,003,604 行）。キャッシュは決定 A の書き方（`select("f00").with_row_index().sort(...)` または `.filter(...)` の後に行番号だけを `UInt32` で `sink_parquet(..., compression="zstd")`）で 1 回だけ作り、計測の間は使い回した（(a) 371,913,639 バイト、(b) 136,904,108 バイト）。
- 方法：
  - M1：`lazy.with_row_index(<行番号>).filter(pl.col(<行番号>).is_in(<行番号の並び>)).select(<列>)` の後で要求の順に並べ直す。
  - M2：行番号を並べて続いた区間に分け、区間ごとの `lazy.select(<列>).slice(start, n)` を `pl.collect_all` で読んでつなぎ、要求の順に並べ直す。区間の `LazyFrame` を `pl.concat` でつないで 1 回の `collect()` にする形は、縦長のデータで polars 2.0.0 が `query aborted, raise POLARS_OOC_DISK_BUDGET_MB` で止まったので使わない。
  - M3（足した方法）：M2 と同じく区間で読むが、1,024 行未満しか離れていない行番号は 1 つの区間にまとめ（間の要らない行は行番号で落とす）、区間ごとの `collect()` を `os.cpu_count()` 本のスレッドで同時に動かす。試しに測ったとき、M1・M2 は (a) の 100 行で 1 回 11〜12 秒かかり、スレッドで同時に読むと約 1 秒まで下がった（スレッドの数 12・24・48、エンジン `auto`・`in-memory`・`streaming` のどれでも約 1 秒で変わらなかった）。
- 先読みの量：R0（100 行 × 50 列）、R1（300 × 50）、R2（300 × 150）、R3（2,100 × 150）。行は状態の中の位置。
- 測り方は 1-1 と同じ：ランダムな位置を 200 回（種 1・2・3、`read_ranges.positions` を状態の行数で）、p95（200 回を並べた 190 番目）、3 回の中央値と最小〜最大、1 回ずつ別のプロセスで、ピークメモリは uv のランチャーを含むプロセスツリー。時間は、キャッシュから行番号を読む所（`pl.scan_parquet(<キャッシュ>).slice(start, n).collect()`）から、要求の順の DataFrame ができるまで。
- 止め方：最初の 10 回がどれも 1 秒を超えた組は、そこで止めて「> 1 秒」と記録する（Issue のとおり）。加えて、1 秒を超えた読み出しが 11 回になった組もそこで止めて「> 1 秒」と記録する（p95 は 190 番目の値なので、11 回が 1 秒を超えれば、ほかの読み出しの時間によらず p95 は 1 秒を超える）。同じ状態・方法・種で止まった組より大きい先読み（R0 ⊂ R1 ⊂ R2 ⊂ R3 で、読む行と列が増えるだけ）は動かさず「> 1 秒」とする。
  - 理由：(b) の M2 は最初の 10 回に 1 秒未満が混じり、200 回で 1 組 17 分かかった（p95 9.3 秒）。判定は変わらないので、11 回目で止めて計測の時間を抑えた。この規則を足す前に終わった (a) M3 R0 の種 1 と (b) M2 R0・R1 の種 1 は 200 回すべて読んでいる。
- 環境：1-1 と同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200、NVMe の SSD）、Python 3.13.13、polars 2.0.0。計測の日付は 2026-12-07（日本時間 2:27〜3:30）。始める前と途中で、CPU の使用率（10% 以下）とディスクの使用率（2% 以下）を見て、ほかの重い処理が動いていないことを確かめた。OS のファイルのキャッシュは消していない（28.1GiB のファイルは RAM に乗り切らない）。

**再現のコマンド**

```sh
uv run -m benchmarks.large_table.generate --data tall   # あれば作り直さない
uv run -m benchmarks.large_table.run_view_reads         # 種 1 → 2 → 3、状態・方法・先読みの順に 1 回ずつ別のプロセスで
uv run -m benchmarks.large_table.summarize_view_reads   # 下の表と選び方の判定を出す
```

結果は `tmp/large_table/results/view_<状態>_<方法>_<先読み>_seed<種>.json`（と `_memory.json`）。キャッシュは `tmp/large_table/view_cache/`。

**結果**（時間は ms。p50 は 3 回の中央値、p95 は 3 回の中央値と（最小〜最大）、最大は読んだ回の中の最大、ピークメモリは 3 回の最大。「> 1000」は 1 秒を超えて止めた組か、止めた組より大きい先読みで動かさなかった組）

| 状態 | 方法 | 先読み | p50 | p95 中央値（最小〜最大） | 最大 | ピークメモリ GiB | 1 秒超えで止めた回 | 300ms 以下 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| (a) | M1 | R0〜R3 | > 1000 | > 1000（> 1000〜> 1000） | 12,895.4（R0） | 11.91（R0） | 3 | 満たさない |
| (a) | M2 | R0〜R3 | > 1000 | > 1000（> 1000〜> 1000） | 12,827.4（R0） | 12.28（R0） | 3 | 満たさない |
| (a) | M3 | R0 | > 1000 | > 1000（1,124.5〜> 1000） | 1,271.7 | 1.40 | 2 | 満たさない |
| (a) | M3 | R1〜R3 | > 1000 | > 1000（> 1000〜> 1000） | 3,067.0（R1） | 1.26（R1） | 3 | 満たさない |
| (b) | M1 | R0〜R3 | > 1000 | > 1000（> 1000〜> 1000） | 10,680.1（R0） | 1.32（R0） | 3 | 満たさない |
| (b) | M2 | R0 | > 1000 | > 1000（9,343.2〜> 1000） | 10,592.9 | 1.56 | 2 | 満たさない |
| (b) | M2 | R1 | > 1000 | > 1000（9,359.2〜> 1000） | 10,633.3 | 1.59 | 2 | 満たさない |
| (b) | M2 | R2・R3 | > 1000 | > 1000（> 1000〜> 1000） | 10,705.2（R2） | 1.45（R2） | 3 | 満たさない |
| (b) | M3 | R0 | 47.6 | 61.5（60.7〜61.5） | 82.7 | 0.45 | 0 | 満たす |
| (b) | M3 | R1 | 45.7 | 49.4（49.0〜51.8） | 78.7 | 0.48 | 0 | 満たす |
| (b) | M3 | R2 | 53.5 | 58.4（58.2〜58.4） | 94.2 | 0.45 | 0 | 満たす |
| (b) | M3 | R3 | 53.7 | 64.6（63.2〜68.4） | 105.2 | 0.55 | 0 | 満たす |

- (a) M3 R0 の各回：種 1 は 200 回すべて読み p50 991.5ms・p95 1,124.5ms、種 2 は 15 回目、種 3 は 30 回目で 1 秒超えが 11 回になって止まった。
- 再計測：1 回目の計測で p95 が 1 秒を超えたので（まとめ役の指示）、ほかの重い処理が動いていないこと（CPU 10% 以下、ディスク 2% 以下）を確かめてから、決め手の組 (a) M3 R0 を、止めずに 200 回すべて読む形（`read_view --all-reads`）で 3 回測り直した（結果は `tmp/large_table/results_retry/`、日本時間 3:30〜3:41）。p50 1,038.1〜1,048.9ms（中央値 1,047.8ms）、p95 は種 1・2・3 で 1,185.3ms・1,168.8ms・1,164.1ms（中央値 1,168.8ms）、最大 1,300.7ms、ピークメモリ 1.42GiB。それでも 1 秒を超えた。

**判定**

- 選び方の 1：(a) と (b) の両方で p95 ≤ 300ms になる組は無い（(a) はどの方法・量でも 1 秒を超える）。
- 選び方の 2：R0 で (a) と (b) の p95 の大きいほうが一番小さいのは M3（(a) の > 1 秒）で、1 秒を超える。
- 選び方の 3 に当たる：実装に進まず、まとめ役に聞いて止まる。`uv run -m benchmarks.large_table.summarize_view_reads` は `chosen: None None (rule 3: ...)` を出し、終了コード 2 で終わる。

**決定**（ユーザー判断。選び方の 3 でまとめ役に聞き、ユーザーが案 A を選んだ）

- 並べ替え (a) の読み出しの p95 の閾値を、1 秒から約 1.2 秒に緩める（(a) M3 R0 の p95 が 3 回とも 1.2 秒以下、で確かめる）。フィルタ (b) は M3 がすでに 300ms の基準を満たしている。
- 行番号で行を読む方法は M3（1,024 行未満しか離れていない行番号を 1 つの区間にまとめ、区間ごとの `collect(background=True)` を同時に動かす）。状態のある間の先読みは R0（先読みなし。見えている範囲だけを読む）。
- 確かめ：(a) M3 R0 の p95 は、1 回目の種 1 が 1,124.5ms、200 回すべて読んだ再計測の 3 回が 1,185.3ms・1,168.8ms・1,164.1ms で、どれも 1.2 秒以下。最大は 1,300.7ms。
- 最悪の場合：並べ替えた表では、スクロールで新しい範囲を読むたびに約 1〜1.3 秒待つ（読んでいる間は前の範囲を出し、表に `aria-busy` が付く）。フィルタだけの表は並べ替えの無い表と同じくらい速い。
- #57 で、並べ替えた表は写し（案 F）から読むようにした。写しの後の p95 は約 0.25 秒（「並べ替えた順の写し（#57）」）。写しがまだ無い間は元のデータから読む（#73 で、裏の写し作りが読み出しを待つようにし、行を読むクエリを `parallel="none"` にして、p95 は約 1.17 秒。「写しを作っている間の読み出し（#73）」）。
- `summarize_view_reads` の選び方（1〜3）は Issue のとおりのままにした（閾値の 1 秒は変えない）。緩めた閾値はユーザー判断で、スクリプトの判定は選び方の 3 のまま。

**気づいたこと**

- (a) の遅さは、散らばった 1 行ごとに、その行を含む列のページを読み解くことによる。1 行 × 50 列の `slice` は 1 回 40〜60ms で、R0 の 100 行は 100 個の行グループにまたがる（1 億行は 382 個の行グループ）。M3 は 12 スレッドでこれを同時に動かして約 1 秒で、CPU を使い切っている。M1 は 50 列の全行を読むので 11〜12 秒（ピークメモリ約 12GiB）。M2 の `collect_all` は区間を同時に動かさず、M1 と同じくらいかかった。
- (b) は行番号が昇順で近いので、M3 では 100 行が 1〜2 個の区間になり、1-1 の範囲の読み出し（R3 の p95 95.9ms）と同じくらい速い。並べ替えの無いフィルタだけなら基準を満たす。
- 先読みを増やすと (a) は行の数に比例して遅くなる（R1 の 300 行で 3 秒前後）。

### 並べ替えの最初の応答（2-6）

記録だけで、判定には使わない（Issue #42 の計画の 9）。

- 測り方：`tall.parquet` で、E2E のデモと同じ `LargeTableReader([<ファイル>], cache_dir=...)` の `read` に、`ReadRequest(seq=1, rows=(0, 100), columns=(0, 50), view=View(sort=ViewSort("f00")))` を渡した時間（キャッシュ作りと、行番号で 100 行 × 50 列を読む時間を含む）。毎回 `cache_dir` を空にしてから、1 回ずつ別のプロセスで 3 回。ピークメモリは uv のランチャーを含むプロセスツリー。
- 環境：「並べ替えた順の読み出し（2-6）」と同じマシン。2026-12-07（日本時間 6:51）。始める前の CPU の使用率 9%、ディスク 1%。
- 結果：中央値 3.16 秒（2.72〜3.34 秒）。ピークメモリは最大 2.91GiB。キャッシュは約 372MB（371,911,302〜371,913,953 バイト）。
- 同じプロセスで続けて別の位置（500 万行目からの 100 行 × 50 列）を読んだ時間は 0.84〜1.37 秒（キャッシュを作った後の読み出し。上の (a) M3 R0 と同じくらい）。

### フィルタだけの先読み

2-6 の決定（状態のある間は R0）では、フィルタだけの状態も先読みしていなかった。フィルタだけの状態 (b)（`f00 < 0.5`、約半分の行）は R3 でも速かったが、それは残る行が多く行番号が近いからで、残る行が少ないと行がファイル全体に散らばる。#61 で、残る行の割合ごとの、並べ替えの無いフィルタだけの状態の読み出しを、実際の経路（`LargeTableReader.read`）で測り、先読みを戻す割合の閾値を決めた。

**計測の条件**

- データ：`uv run -m benchmarks.large_table.generate --data tall` の `tmp/large_table/tall.parquet`（1 億行 × 60 列、30,123,199,925 バイト。1-1 で作ったファイルを作り直さずに使い、`--check` で条件と合うことを確かめた）。`f00` は行の位置のハッシュから作る [0, 1) の一様な値なので、`f00` の範囲で絞った行はファイル全体に散らばる。
- 状態：`f00` の上限だけの範囲フィルタ（`View(filters=ViewFilters(ranges={"f00": (None, "<p>")}))`、並べ替えなし）。`p` は 0.5・0.1・0.01・0.001・0.0001 の 5 つ。
- 入口：`LargeTableReader([<tall.parquet>], cache_dir=<空のディレクトリ>).read(ReadRequest(...))`。1 つのプロセスで読み手を 1 回作り、最初に 1 回（0〜100 行 × 0〜50 列）読んでキャッシュを作ってから（時間に入れない。0.25〜1.07 秒）、200 回読む。1 回の時間は `read` の呼び出しの前後。キャッシュのディレクトリは回ごとに新しく作り、終わったら消す。
- 位置：`read_ranges.positions(<種>, <状態の行数>, 60)` の 200 個（種 1・2・3）。範囲は R0（100 行 × 50 列）と R3（上下 1,000 行・左右 50 列を足し、表の端で切る。最大 2,100 行 × 60 列）。
- 1 回ずつ別のプロセスで、`process_tree` の下で動かし、ピークメモリ（uv のランチャーを含むプロセスツリー）も記録した。
- 止め方：「並べ替えた順の読み出し（2-6）」と同じ（最初の 10 回がどれも 1 秒を超えるか、1 秒超えが 11 回になったら止めて「> 1000」）。同じ割合・種の R0 が止まったら R3 は動かさない（R3 は R0 の範囲を含む）。
- 判定：p95（200 回を並べた 190 番目）の 3 回（種 1・2・3）の中央値が、ゲート①の 300ms 以下なら「満たす」。R0 は記録だけで判定に使わない。
- 閾値の決め方（Issue #61 の [auto] の決定）：R3 が満たした割合のうち、それより大きい計測したすべての割合でも R3 が満たした、一番小さい割合を `FILTER_READ_AHEAD_MIN_FRACTION` にする。0.01% まで全部満たせば 0、50% でも満たさなければ `large_table.js` を変えない。計測した点の間の割合は、下の点の結果で安全側に倒す。
- 環境：これまでと同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200、NVMe の SSD）、Python 3.13.13、polars 2.0.0。計測の日付は 2026-12-08（日本時間 8:33〜9:29）。OS のファイルのキャッシュは消していない。
- ほかの重い処理：ほかのワーカーが E2E を繰り返し動かしていたので、1 回ずつ、ほかの E2E・ベンチマーク（コマンドに `pytest`・`playwright`・`chrome-headless`・`benchmarks.large_table` を含むプロセス）が無く、CPU の使用率が 25% 未満の状態が 20 秒続いてから動かし、動いている間にそうしたプロセスが現れた回は捨てて測り直した（3 回）。始める前の CPU の使用率は 1.0〜21.9%（1 コアを使い続ける、ほかのワーカーの止まったプロセスと、OS の検索のインデックス作りが動いていた）、計測中のディスクの使用率の中央値は 2%。最初の試み（8:05〜8:07）は途中でほかのワーカーの E2E が始まったので、結果を捨てた。

**再現のコマンド**

```sh
uv run -m benchmarks.large_table.generate --data tall          # あれば作り直さない
uv run -m benchmarks.large_table.run_filter_view_reads --modes table   # 種 1 → 2 → 3、割合・先読みの順に 1 回ずつ別のプロセスで
uv run -m benchmarks.large_table.summarize_filter_view_reads           # 下の表と閾値を出す（#75 からは写しの計測もそろってから）
```

1 回だけなら `uv run -m benchmarks.large_table.read_filter_view --mode table --fraction 0.01 --variant R3 --seed 1 --out tmp/large_table/results/filter_view_table_0.01_R3_seed1.json`。結果は `tmp/large_table/results/filter_view_table_<p>_<R0|R3>_seed<種>.json`（と `_memory.json`）。#75 で、スクリプトに `--mode` を足し、結果のファイル名に `table` を入れた（#61 の計測のときは `filter_view_<p>_<R0|R3>_seed<種>.json`。`table` の読み方は #61 と同じ）。#75 で測り直した値は「フィルタだけの写しの読み出し（#75）」。

**結果**（時間は ms。p50 は 3 回の中央値、p95 は 3 回の中央値と（最小〜最大）、最大は読んだ回の中の最大、ピークメモリは 3 回の最大。「> 1000」は 1 秒を超えて止めた回）

| `f00` の上限 | 状態の行数（割合） | 先読み | p50 | p95 中央値（最小〜最大） | 最大 | ピークメモリ GiB | 1 秒超えで止めた回 | 300ms 以下 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 50,003,604（50.0036%） | R0 | 79.5 | 95.5（95.2〜108.5） | 125.3 | 0.61 | 0 | 満たす |
| 0.5 | 50,003,604（50.0036%） | R3 | 141.3 | 152.7（151.7〜171.0） | 199.9 | 0.70 | 0 | 満たす |
| 0.1 | 10,003,206（10.0032%） | R0 | 80.1 | 98.5（95.8〜108.4） | 125.0 | 0.51 | 0 | 満たす |
| 0.1 | 10,003,206（10.0032%） | R3 | 141.8 | 172.3（171.8〜172.9） | 192.5 | 0.73 | 0 | 満たす |
| 0.01 | 1,000,335（1.0003%） | R0 | 93.1 | 110.1（109.5〜124.6） | 140.4 | 0.70 | 0 | 満たす |
| 0.01 | 1,000,335（1.0003%） | R3 | 202.9 | 234.6（234.5〜240.0） | 282.2 | 0.99 | 0 | 満たす |
| 0.001 | 100,190（0.1002%） | R0 | 313.4 | 376.6（374.5〜408.9） | 455.5 | 1.84 | 0 | 満たさない |
| 0.001 | 100,190（0.1002%） | R3 | > 1000 | > 1000（> 1000〜> 1000） | 6,316.1 | 1.83 | 3 | 満たさない |
| 0.0001 | 10,013（0.0100%） | R0 | 661.6 | 738.6（717.9〜754.4） | 800.6 | 1.53 | 0 | 満たさない |
| 0.0001 | 10,013（0.0100%） | R3 | > 1000 | > 1000（> 1000〜> 1000） | 14,888.7 | 1.62 | 3 | 満たさない |

- R3 の 0.001・0.0001 は、3 回とも最初の 10 回がどれも 1 秒を超えて止まった（1 回 5.8〜6.3 秒、14.7〜14.9 秒）。

**判定**

- R3 は 0.5・0.1・0.01 で満たし、0.001 で満たさない。よって `FILTER_READ_AHEAD_MIN_FRACTION = 0.01`（残る行が 1% 以上のフィルタだけの状態は、最初の応答の後に R3 で読む）。`summarize_filter_view_reads` は `FILTER_READ_AHEAD_MIN_FRACTION: 0.01` を出す。
- 閾値が 0 ではないので、閾値より低い割合のフィルタで先読みしないことを E2E で確かめる（下の「検査」）。

**気づいたこと**

- 割合が 1% を下回ると、R0 でも 300ms を超える（0.1% で p95 376.6ms、0.01% で 738.6ms）。行の間隔の平均が `SLICE_GAP`（1,024 行）に近いか超えるので、行番号で読む区間が増える（0.01% では 100 行がほぼ 100 個の区間）。2-6 の並べ替え (a) と同じ遅さの理由。速くするのは #61 の範囲の外（記録だけ）。#75 で、写しがあれば写しから読む形にして 300ms 以下にした（「フィルタだけの写しの読み出し（#75）」）。
- 1% では行の間隔の平均が約 100 行で `SLICE_GAP` より短く、R3 の 2,100 行は約 21 万行の 1 つの区間にまとまる。読む行が増えるぶん R0 より遅いが、300ms を満たす。
- 50% の R3 は、2-6 の試作（`read_view.py` の M3、p95 64.6ms）より遅い（152.7ms）。今回は実際の経路で、試作に無い処理（キャッシュの行数を数える所や、値を表に出す文字に直す所）を含むからと考えられる（内訳は測っていない）。

**検査**：`tests/e2e/test_large_sort_filter.py`（縦長 1,000,000 行）。

- `row` の `Max` を 499999（50%）にすると、最初の要求は見えている行だけ（`rows` が `[0, <見えている行の終わり>]`）、下へスクロールした後の要求は、見えている範囲を上下 1,000 行広げて状態の行数で切った `rows` と、最初の要求の列を左右 50 列広げて表の列数で切った `columns`（幅 600px で見えている列が 7 列より少ない画面）。スクロールした先の行の `row` の値と行番号の列が一致する。
- `Desc` で並べ替えた後にスクロールした要求と、並べ替えのまま `row` の `Max` を 499999 にした最初の要求・その後にスクロールした要求は、見えている行だけ。
- `row` の `Max` を 999（0.1%、閾値より低い）にしてスクロールした要求は、見えている行だけ。

### 並べ替えた順の写し（#57）

並べ替えた表の読み出し（状態 (a)）は、2-6 の決定で p95 の上限を約 1.2 秒に緩めていた（「並べ替えた順の読み出し（2-6）」）。#57 で、キャッシュの持ち方を変える案を同じ入口（`LargeTableReader.read`）で比べ、1 秒以下にできる案を選んだ。

**案**

- 案 A（今）：行番号だけの Parquet（決定 A）＋ M3。`LargeTableReader` そのもの。
- 案 D：並べ替えた順の全列の写し。行番号のキャッシュを作った同じ読み出しの中で、元の全列を並べ替えた順に並べた Parquet を 1 つ書く（ビューごとに 1 つ）。読み出しは写しの `slice`（続いた行の範囲）。
- 案 E：並べ替えた順の列ごとの写し。行番号のキャッシュは今のまま作り、読み出しで要求された列のうち写しの無い列の写し（その列だけの Parquet）を裏のスレッドで 1 列ずつ作る。写しのある列は写しの `slice`、無い列は M3 で読む。
- 案 F（計測の中で足した案）：行グループを小さくした全列の写し。元の全列を、元の行の順のまま、行グループ 16,384 行（`F_ROW_GROUP`）で書き直した Parquet を 1 つ書く（元のデータごとに 1 つ。並べ替えの列やフィルタによらず、どのビューでも同じ写しを使う）。最初の並べ替えの読み出しの中で、行番号のキャッシュの後に `lazy.sink_parquet(..., row_group_size=16384, compression="zstd")` で作る。読み出しは今と同じ M3 を、元のファイルの代わりに写しに対して動かす。
  - 足した理由：「気づいたこと」（2-6）のとおり、遅さの元は散らばった 1 行ごとに、元のファイルの大きな行グループ（1 億行で 382 個、1 個約 262,144 行）の列のページを読み解くこと。行グループを小さくすれば 1 行で読み解く量が減る。試し（1,000 万行の切り出し、100 行 × 50 列の散らばった読み出し 20 回、1 回だけ）で、読み出しの中央値は元の行グループで 567ms、ページを 8KiB にして 253ms、行グループ 16,384 行で 84ms、さらに圧縮なしで 63ms だった。写しの大きさを抑えるため zstd のまま、行グループ 16,384 行にした。
  - 「元のファイルの行グループの大きさを変えること」（#57 の範囲の外）とは違い、アプリが渡すファイルは変えない。写しは部品が `cache_dir` に書く。
- 案 D・E の写しの作り方（試作 `benchmarks/large_table/sorted_copy.py`）：列ごとに、その列を全部読み、行番号の並びを 12 個に分けて `Series.gather` をスレッドで同時に動かして並べ替えた順にし、その列だけを書く。案 D はさらに、それらの列のファイルと行番号を横に並べて（`pl.concat(..., how="horizontal").sink_parquet`）1 つにする。
  - 全列を 1 つのクエリで並べ替える形（`with_row_index().sort(...).sink_parquet`）は、試しに動かすと 3 秒で 10GiB を超えたので止めて、使わなかった。
  - 列ごとの写しを 2 列ずつ同時に作る形は、試しで 50 列 66 秒・7.3GiB（1 列ずつは 76 秒・4.4GiB）で、時間がほとんど縮まずメモリが増えたので、1 列ずつにした。
- 試作では、写しを作る処理は `cancel` で止めない（計測で取り消さないため）。

**計測の条件**

- データ：`uv run -m benchmarks.large_table.generate --data tall` の `tmp/large_table/tall.parquet`（1 億行 × 60 列、30,123,199,925 バイト。1-1 で作ったファイルを作り直さずに使い、`--check` で条件と合うことを確かめた）。
- 状態 (a)：`f00` の昇順（`View(sort=ViewSort("f00"))`、100,000,000 行）。
- 入口：`SortedCopyReader([<tall.parquet>], cache_dir=..., plan=<案>).read(ReadRequest(...))`（`benchmarks/large_table/read_sorted_view.py`）。`SortedCopyReader` は `LargeTableReader` の並べ替えのある読み出しだけを案の読み方にした試作で、案 A は `LargeTableReader` のまま。1 回の時間は `read` の呼び出しの前後。
- 測る値（案ごとに、1 回ずつ別のプロセスで 3 回、`process_tree` の下）：
  - 作成（`--mode build`）：空のキャッシュのディレクトリで、最初の読み出し（0〜100 行 × 0〜50 列）を始めてから、読み出しが写しを使えるようになるまで（案 A は行番号のキャッシュ、案 D・F はその読み出しの中で作る写し、案 E は行番号のキャッシュとその 50 列の写しが裏でできるまで）。ピークメモリは uv のランチャーを含むプロセスツリー。ディスクは、そのときのキャッシュのディレクトリのファイル（一時のファイルを除く）の合計。
  - 読み出し（`--mode read`）：案ごとに残したキャッシュのディレクトリ（`tmp/large_table/sorted_view_cache/<案>`）で、無いものを時間に入れずに作ってから（案 E は 60 列すべての写し）、ランダムな位置を 200 回（種 1・2・3、`read_ranges.positions` を状態の行数と 60 列で）、R0（100 行 × 50 列）、すべて読む（止めない）。p50・p95（200 回を並べた 190 番目）・最大。
  - 写しを作っている間の読み出し（`--mode building`、案 E）：空のキャッシュのディレクトリで、最初の読み出し（時間に入れない。行番号のキャッシュを作り、その 50 列の写しを裏で作り始める）のすぐ後に、上と同じ 200 回を読む。p95 は、そのうち写しを作っている間（頼んだ写しがまだできていない間）に始まった読み出しだけの `ceil(0.95 × 回数)` 番目（200 回なら 190 番目）。始めたときに作っている間だったかは、各読み出しの直前の `copies_pending()`（`pending_before`）で見る。この節の結果のファイルはそれを足す前に測ったので、1 つ前の読み出しの直後の `copies_pending()`（`pending`。2 つの間には計測のループしか動かない）で見た。
- 判定（Issue #57 の選び方。作成の時間とピークメモリはゲート①の基準）：
  1. 読み出しの p95（写しがそろった後。3 回の中央値）≤ 1 秒、作成の時間（3 回の中央値）≤ 60 秒、作成のピークメモリ（3 回の最大）≤ 4GiB、案 E は写しを作っている間の p95（3 回の中央値）≤ 1.2 秒、の案のうち、作成の時間が一番短いもの。
  2. 1 に当たる案が無ければ、実装に進まずまとめ役に聞いて止まる。
  - ディスクの量は判定に使わず記録する。
- 環境：これまでと同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200、NVMe の SSD）、Python 3.13.13、polars 2.0.0。計測の日付は 2026-12-08（日本時間 9:56〜10:45）。OS のファイルのキャッシュは消していない。
- ほかの重い処理：「フィルタだけの先読み」と同じく、1 回ずつ、ほかの E2E・ベンチマーク（コマンドに `pytest`・`playwright`・`chrome-headless`・`headless_shell`・`benchmarks.large_table` を含むプロセス）が無く、CPU の使用率が 25% 未満の状態が 20 秒続いてから動かし、動いている間は 1 秒ごとにそうしたプロセスを探した（現れた回は捨てて測り直す決まりにしたが、27 回のどれにも現れなかった）。始める前の CPU の使用率は 0.5〜13.1%。ディスクの使用率は記録していない。

**再現のコマンド**

```sh
uv run -m benchmarks.large_table.generate --data tall          # あれば作り直さない
uv run -m benchmarks.large_table.run_sorted_view_reads         # 案ごとに build・read（・E は building）を種 1 → 2 → 3、1 回ずつ別のプロセスで
uv run -m benchmarks.large_table.summarize_sorted_view_reads   # 下の表と選び方の判定を出す
```

1 回だけなら `uv run -m benchmarks.large_table.read_sorted_view --plan F --mode read --seed 1 --out tmp/large_table/results/sorted_view_F_read_seed1.json`。結果は `tmp/large_table/results/sorted_view_<案>_<build|read|building>_seed<n>.json`（と `_memory.json`。`build` の `seed<n>` は回の番号）。

**結果**（作成は秒、ほかの時間は ms。作成と p95 は 3 回の中央値と（最小〜最大）、p50 は 3 回の中央値、最大は 3 回の中の最大、ピークメモリは 3 回の最大。ディスクは GiB で 3 回とも同じ）

| 案 | 作成 秒 | 作成のピーク GiB | ディスク GiB（作成の後） | ディスク GiB（すべての列の後） | p50 | p95 中央値（最小〜最大） | 最大 | 読み出しのピーク GiB | 作っている間の p95 | 選び方の 1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A：行番号だけ＋M3（今） | 2.8（2.8〜2.9） | 2.94 | 0.35 | 0.35 | 1,143.2 | 1,287.3（1,272.7〜1,308.5） | 1,728.0 | 2.71 | - | 満たさない（p95 > 1 秒） |
| D：並べ替えた順の全列の写し | 131.3（127.0〜132.8） | 19.67 | 28.47 | 28.47 | 52.5 | 63.7（63.1〜66.7） | 109.7 | 19.18 | - | 満たさない（作成 > 60 秒、ピーク > 4GiB） |
| E：並べ替えた順の列ごとの写し（裏で作る） | 80.4（78.5〜82.9） | 4.91 | 24.73（50 列） | 28.12（60 列） | 47.0 | 48.8（48.4〜50.7） | 287.3 | 4.88 | 1,630.7（1,581.9〜1,760.4）（3 回とも 200 回） | 満たさない（作成 > 60 秒、ピーク > 4GiB、作っている間 > 1.2 秒） |
| F：行グループを小さくした全列の写し（元の順）＋M3 | 30.0（29.9〜33.1） | 2.97 | 28.47 | 28.47 | 176.8 | 205.6（202.5〜212.6） | 1,241.5 | 2.93 | - | 満たす |

- ディスクの内訳：行番号のキャッシュは 371,911,792〜371,913,943 バイト（案 A はこれだけ）。案 D の写しは 30,198,706,373 バイト（ビューごと）、案 F の写しは 30,198,010,112 バイト（元のデータごと）。案 E は 50 列で行番号のキャッシュと合わせて 26,553,703,385 バイト、60 列で 30,197,702,196 バイト（1 列は `b00` の 12,672,370 バイト〜`f` の列の約 752,200,000 バイト）。
- 案 E の写しを作っている間の読み出しは、3 回とも 200 回すべてが写しを作っている間に始まった（読み出しの列の範囲が 0〜59 列を動くので、後の読み出しが 50〜59 列の写しを頼み足し、200 回の間に写しがそろわなかった）。1.2 秒を超えたのは 200 回のうち 39〜46 回。
- 案 D・F の作成の時間は、最初の読み出しの応答までの時間と同じ（写しをその読み出しの中で作るため）。案 E の最初の読み出しは 3.15〜4.06 秒で返り、50 列の写しはその後に裏でできた。
- 読み出しのピークは、案 D・E・F では写しを作った最初の回（`read` の種 1）のもの。写しのある回（種 2・3）は 0.30〜0.54GiB。
- 案 F の最大 1,241.5ms は種 1 の 1 回だけ（200 回のうち 1 秒を超えたのはこの 1 回）。種 2・3 の最大は 238.6ms と 228.3ms。

**判定**

- 選び方の 1 に当たるのは案 F だけ（作成 30.0 秒 ≤ 60 秒、ピーク 2.97GiB ≤ 4GiB、p95 205.6ms ≤ 1 秒）。`uv run -m benchmarks.large_table.summarize_sorted_view_reads` は `chosen: F (rule 1: ...)` を出し、終了コード 0 で終わる。
- 案 D は作成が 131.3 秒・ピーク 19.67GiB（内訳は測っていない。列ごとの写しの段は試しで 4.4GiB 前後だったので、残りは横に並べて 1 つにする段と考えられる）。案 E は作成が 80.4 秒・4.91GiB で、写しを作っている間の p95 も 1.6 秒前後（裏の写し作りと M3 が CPU を取り合う）。

**決定**（[auto]。Issue #57 の選び方の 1）

- 並べ替えのある読み出しは案 F にする（実装は別の PR）。行番号のキャッシュ（決定 A）は今のまま。
- 写しは並べ替えのある最初の読み出しの中で作る（裏では作らない）。理由：試し（1 回だけ）に裏のスレッドで作りながら読むと、写しを作る 40 秒の間の 11 回の読み出しがどれも 1.2 秒を超えた（中央値 3.8 秒）。読み出しの中で作るので、取り消しは行番号のキャッシュと同じく `cancel(seq)` で止まる。裏で動き続ける処理が無いので、リーダーを使い終えたときに止める入口（`close()` など）は足さない。（この項は、後のユーザー判断 B2 で変えた。既定は裏で作り、止める入口 `close()` を足した。下の「ユーザー判断」と「並べ替えとフィルタのキャッシュ」の「#57 で決めたこと」）
- フィルタだけの状態は、今の読み方（元のデータに M3）のまま（#57 の範囲の外。すでに 300ms を満たす）。フィルタだけの状態 (b)（`f00 < 0.5`）は読み方が変わらないので、p95 は「フィルタだけの先読み」の 0.5 の値（R0 95.5ms、R3 152.7ms）のまま 300ms 以下。（この項は #75 で変えた。写しがあれば、フィルタだけの状態も写しから読む。「フィルタだけの写しの読み出し（#75）」）
- 最悪の場合：元のデータごとに 1 度だけ、並べ替えの最初の応答が約 30 秒になる（今は約 3 秒。「並べ替えの最初の応答（2-6）」）。その間は `Sorting…` と `Cancel` が出る。2 度目からの並べ替えは、別の列でも行番号のキャッシュを作る約 3 秒。写しは元のデータとほぼ同じ大きさ（1 億行 × 60 列で約 28.1GiB）を `cache_dir` に書く。
- 部品の入口での案 A の p95（1,287.3ms、3 回とも 1.2 秒超え）は、2-6 の試作（`read_view` の M3、中央値 1,168.8ms）より約 120ms 遅い。入口には試作に無い処理（キャッシュの行数を数える所、値を表に出す文字に直す所）がある（内訳は測っていない）。2-6 の決定の上限（約 1.2 秒）は、今の main の入口では満たしていない。

**ユーザー判断**（計測の PR の後、まとめ役を通して）

- 案 F を受け入れる。
- B2：写しを作る時期をリーダーの引数にする。既定はデータを読み込んだとき（リーダーを作るとき）に裏で作り、できるまでの並べ替えは今の読み方（行番号＋M3）で読み、できたら写しに切り替える。引数を切ると、最初の並べ替えの読み出しの中で作る（`Sorting…` と `Cancel`）。裏で作っている間の、並べ替えの無い読み出し（R0）の p95 も測って記録する。
- C2：新しい写しを書いた後、同じ元のデータ（同じパスで、大きさか更新時刻が違う）の古い版の写しを `cache_dir` の中で消す。`cache_dir` の外は消さない。
- 実装は「並べ替えとフィルタのキャッシュ」の「#57 で決めたこと」。

**実装の計測**（実装の PR。受け入れ条件の確かめ）

- 入口：`LargeTableReader([<tall.parquet>], cache_dir=..., prebuild_copy=...)` の `read`（`read_sorted_view --plan reader`）。データ・位置・p95・プロセス・ピークメモリの測り方は上と同じ。
- 測った値（1 回ずつ別のプロセスで 3 回）：
  - 作成（`--mode build`、`prebuild_copy=False`）：最初の並べ替えの読み出し（行番号のキャッシュと写しを作る）の時間。
  - 並べ替え、写しの後（`--mode read`、`prebuild_copy=False`）：写しを作った後の 200 回。
  - 並べ替え、写しを裏で作っている間（`--mode building`、`prebuild_copy=True`）：空のキャッシュのディレクトリでリーダーを作り（写しを裏で作り始める）、最初の並べ替えの読み出し（時間に入れない。行番号のキャッシュを作る）の後に 200 回。p95 は写しがまだ無いときに始まった読み出しだけ（`ceil(0.95 × 回数)` 番目）。
  - 並べ替え無し（`--mode unsorted`、`prebuild_copy=False`）と、並べ替え無し・写しを裏で作っている間（`--mode unsorted-building`、`prebuild_copy=True`）：リーダーを作ったすぐ後から、`view` の無い R0 を 200 回（位置は表の行数で）。
- 判定（Issue #57 の受け入れ条件）：写しの後の p95 の 3 回の中央値 ≤ 1,000ms かつ 3 回とも ≤ 1,200ms。写しを裏で作っている間の並べ替えの p95 の 3 回の中央値 ≤ 1,200ms。並べ替え無しは記録だけ。
- 環境：上と同じマシン。2026-12-08（日本時間 12:57〜13:51）。ほかの重い処理の見張りも上と同じで、15 回のどれにもほかの E2E・ベンチマークは現れなかった。始める前の CPU の使用率は 0.8〜14.8%。ディスクの使用率は記録していない。

```sh
uv run -m benchmarks.large_table.run_sorted_view_reads --plans reader   # build・read・building・unsorted・unsorted-building を種 1 → 2 → 3
uv run -m benchmarks.large_table.summarize_sorted_reader_reads          # 下の表と受け入れ条件の確かめを出す
```

結果（作成は秒、ほかの時間は ms。3 回の中央値と（最小〜最大）、最大は 3 回の中の最大、ピークメモリは 3 回の最大）：

| 計測 | 作成 | p50 | p95 中央値（最小〜最大） | 最大 | 作っている間に始まった回 | その p95 中央値（最小〜最大） | ピーク GiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 作成（最初の並べ替えの読み出し、`prebuild_copy=False`） | 30.0（29.3〜30.0） | - | - | - | - | - | 2.90 |
| 並べ替え、写しの後 | - | 219.7 | 251.9（251.7〜256.8） | 286.9 | - | - | 2.94（写しを作った回）／0.54 |
| 並べ替え、写しを裏で作っている間 | - | 234.0 | 2,175.3（281.6〜2,207.8） | 6,461.7 | 17・7・15 | 4,649.7（4,570.0〜6,461.7） | 4.17 |
| 並べ替え無し、裏の処理なし | - | 47.7 | 64.2（63.8〜64.5） | 80.0 | - | - | 0.28 |
| 並べ替え無し、写しを裏で作っている間 | - | 63.7 | 591.3（580.8〜596.7） | 2,050.4 | 92・100・69 | 911.4（790.5〜1,104.3） | 2.84 |

- 写しは 30,198,010,112 バイト前後、行番号のキャッシュと合わせて 30,569,920,798〜30,569,922,519 バイト（28.47GiB）。
- 写しを裏で作っている間の並べ替え：最初の並べ替えの読み出し（行番号のキャッシュを作る）は 9.9〜13.4 秒かかった（裏の処理が無いと約 3 秒）。その後、写しができるまでの 7〜17 回の読み出しは、1 回を除いてどれも 1.2 秒を超えた（元のデータに M3 で読み、写し作りと CPU を取り合う）。写しができた後は写しの後と同じ速さ。
- 並べ替え無し、写しを裏で作っている間：写しは約 26〜28 秒でできた。その間に始まった 69〜100 回の p95 は 790.5〜1,104.3ms（裏の処理が無いときは 200 回の p95 が 63.8〜64.5ms）。1.2 秒を超えたのは 2〜3 回。
- 確かめ：写しの後の p95 は中央値 251.9ms・最大 256.8ms で、1,000ms・1,200ms の条件を満たす。写しを裏で作っている間の並べ替えの p95 は中央値 4,649.7ms で、1,200ms の条件を満たさない。`summarize_sorted_reader_reads` は `sorted reads after the copy: ... pass` と `sorted reads while the copy is made: ... fail` を出し、終了コード 2 で終わる。
- 写しを裏で作っている間が遅いのは、B2（既定で裏で作る）のユーザー判断から来る。`prebuild_copy=False` なら、作っている間の読み出しは無く、代わりに最初の並べ替えの読み出しが約 30 秒（`Sorting…` と `Cancel`）。
- この表は #73 の前の値。#73 で、裏の写し作りが読み出しを待つようにして、写しを裏で作っている間の並べ替えの p95 を 1.2 秒以下にした（次の「写しを作っている間の読み出し（#73）」）。

### 写しを作っている間の読み出し（#73）

#57 の実装の計測で、写しを裏で作っている間（`prebuild_copy=True`）の並べ替えの読み出しの p95 は 4,649.7ms だった（上の「実装の計測」）。#73 で、裏の写し作りが読み出しを妨げない方法を測って選び、1,200ms 以下にした。写しの後の p95（≤ 1 秒）、写しを作る時間（≤ 60 秒）とピークメモリ（≤ 4GiB）は #57 の基準のまま。

**遅さの元**

- 写しを作っている間の並べ替えは、元のデータから M3 で読む。100 行 × 50 列の 1 回で、1 行ごとにその行の行グループの 50 列の列チャンク（1 行で約 66MiB）を読んで解く。裏の写し作り（全行を読んで解き、書き直す）と、CPU とディスクを取り合う。
- 何も裏で動いていなくても、元のデータへの M3 はこのマシンで 1.1〜1.3 秒かかっていた（「並べ替えた順の読み出し（2-6）」、#57 の案 A の 1,287.3ms）。写し作りを止めるだけでは 1.2 秒を下回る余裕が無い。

**試したこと**（`tmp/` の試しのスクリプトで、交互に動かして比べた。ほかの worker の E2E が動いていて CPU が 40〜90% のときなので、値は比べるためだけのもの）

- M3 の区間のクエリのスキャン：`pl.scan_parquet(..., parallel="none")` にすると、元のデータへの並べ替えの読み出し（15 回）の中央値が 1,350ms から 769ms になった（既定の `auto` はクエリの中でも列を並列に読むが、M3 は 100 前後の区間のクエリを同時に動かすので、クエリの中の並列は取り合いを増やすだけ）。行グループごとに 1 つの区間にまとめる形（741ms）は少し速いが、行グループの境目を polars から得られないので使わない。続いた範囲を 1 回で読むクエリ（2,100 行 × 50 列）でも `none` は遅くならなかった（中央値 52ms → 45ms）。写しからの読み出しも変わらない（下の確かめ）。
- 写し作りを止めて待つ形：polars の `register_io_source` で元のデータを区切って流し、`sink_parquet` で写しに書く。区切りの取り方は、`slice(...).collect()` を 1 つずつ（262,144 行で 67.5 秒）、1 つ先を `collect(background=True)` で読んでおく形（1,048,576 行で 31.3 秒、262,144 行で 44.1 秒）、`collect_batches(chunk_size=262_144)`（38.2 秒）を試した（直接の `sink_parquet` は 29.7 秒。どれも混んだマシンで 1 回だけ）。
  - 最初の実装は、`LazyFrame` の表でも元の行を 1 度だけ読む `collect_batches` にしたが、レビューで、外側で待っていても polars が区切りの溜まりが埋まるまで先を読み続けることが分かった（区切りを 30ms ごとに返す表で、待っている 1 秒の間に 3 区切りから 10 区切りまで進んだ）。読み出しと重なる写し作りの量に上限を付けるため、ファイルの一覧の表は、区切りを 1 つずつ `slice(...).collect(background=True)` で読み、次の区切りは待った後に読み始める形にした（読み出しと重なるのは、読んでいる 1 区切りと書いている 1 区切りまで）。この形の写しの時間は静かなマシンで（1 回ずつ、読み出し無し）262,144 行で 60.5 秒、1,048,576 行で 33.0 秒だったので、1,048,576 行にした。2 度目のレビューで `LazyFrame` の表も同じ形にした（最初の修正では `LazyFrame` の表だけ `collect_batches` に残していた）。区切りを切り出すと、安く切り出せない `LazyFrame`（行を飛ばせないクエリ）では区切りごとにそこまでの行を計算し直すが、読み出し（M3 と並べ替えの無い読み出し）がすでに表の `slice` で行を読んでいて、部品は表を安く切り出せることを前提にしているので、写しも同じ前提に置いた。
- 待つ間合い：読み出しが動いている間だけ止めて、終わればすぐ次の区切りを取る形（`COPY_RESUME_DELAY = 0`）は、続けて読むと、読み出しの直後に取った区切りの写し作りが次の読み出しと重なる。下の計測の条件で 1 回測ると（区切りを `collect_batches` で流した最初の実装で）、写しは 200 回のうち 115 回目の前にでき、その 115 回の p95 は 1,597.2ms（最大 1,794.9ms）で 1.2 秒を超えた。最後の読み出しから 0.5 秒待つ形にした。

**決定**（[auto]。Issue #73 の仕様の「方法を計測して選ぶ」）

- 行を位置で読むクエリ（M3 の区間と、並べ替えもフィルタも無い読み出し）は、ファイルの一覧の表と写しでは `pl.scan_parquet(..., parallel="none")` で読む。`LazyFrame` の表はアプリの渡したままで読む（スキャンの設定を部品が変えられない）。キャッシュ作りや集計は今の `scan_parquet` のまま。
- 裏の写し作りは、元のデータを `COPY_BATCH = 1_048_576` 行ずつ写しに書き、次の区切りを取る前に、動いている読み出しが無く、最後の読み出しが終わってから `COPY_RESUME_DELAY = 0.5` 秒たつまで待つ（「並べ替えとフィルタのキャッシュ」の「#57 で決めたこと」）。待つのは `read` だけ（列の集計 `column_stats` は待たない）。
  - `register_io_source` は polars で unstable の API。polars の版で振る舞いが変わって写し作りが失敗したときは、ほかの失敗と同じく一時のファイルを消し、並べ替えは元のデータから読む（「#57 で決めたこと」の「作れないとき」）。
  - 理由：写し作りのスレッド数だけを絞る形は、polars のスレッドの溜まりがプロセスに 1 つなので、写し作りのクエリにだけ掛けられない。写しを別のプロセスで作る形は、`LazyFrame` の表を渡せない。
- 裏の写し作りは、プロセスの中で 1 つずつ作る（`_BACKGROUND_COPY`。ほかのリーダーの写しは前の写しができるか止まるまで待つ）。polars のスレッドが 2 本（`COPY_WAIT_THREADS`）未満のときは、読み出しを待たずに、直接の `sink_parquet` で作る。
  - 理由：`register_io_source` の区切りを返す関数は polars のスレッドの上で動き、読み出しを待つ間と区切りを読む間、そのスレッドを 1 本ふさぐ（区切りはほかのスレッドで読む）。最初の実装は写しをリーダーごとに同時に作っていたので、閉じていないリーダーが溜まる CI（4 CPU、テストを順に動かす）で、写し作りが polars のスレッドをすべてふさぎ、区切りも読み出しも動けずにテストが止まった（手元で `POLARS_MAX_THREADS=4` で全テストを順に動かして再現した）。1 つずつにすると、ふさぐのは 1 本だけになる。スレッドが 1 本だけのときは、1 つの写しでも区切りを読むスレッドが無い（手元で `POLARS_MAX_THREADS=1` で、写しはできなかった）。
  - 下の計測は、プロセスにリーダーが 1 つで、polars のスレッドが 12 本なので、この変更の前後で写し作りの経路は同じ（測り直していない）。
- 写しを作る時間：読み出しが無ければ約 33 秒（直接の `sink_parquet` は約 30 秒）。読み出しが続く間は進まず、その分延びる（下の結果では、200 回を読み続けた約 214 秒の後、約 34 秒でできた）。
- 最悪の場合：写しを裏で作っている間の並べ替えの p95 は約 1.17 秒で、上限の 1.2 秒まで約 30ms しか無い。元のデータへの M3 は 1 回に約 6GiB を読み、そのうち OS のファイルのキャッシュに無い分はディスクから読む（読み出しの間のディスクの読み込みは平均約 2.4GiB/s）ので、キャッシュの具合で 1.2 秒を超えうる。使う人が読み続けると写しはできない（止めた後にできる）。

**計測の条件**

- データ・状態 (a)・位置・p95（作っている間に始まった回の `ceil(0.95 × 回数)` 番目）・プロセス・ピークメモリの測り方は、「並べ替えた順の写し（#57）」の「実装の計測」と同じ（`read_sorted_view --plan reader`。`tall.parquet` は 1-1 で作ったファイルを作り直さずに使った）。
- 測った値（1 回ずつ別のプロセスで 3 回）：`build`・`read`・`building`・`unsorted`・`unsorted-building` は #57 と同じ。足したもの：
  - `building`・`unsorted-building` は、200 回を読んだ後に写しができるまで待ち、リーダーを作ってから最後の読み出しが終わるまでと、写しができるまでの秒を記録する。
  - `prebuild`：空のキャッシュのディレクトリで `prebuild_copy=True` のリーダーを作り、何も読まずに、写しができるまでの秒。
- ほかの重い処理と使用率（`process_tree --wait-quiet`、`machine_load`）：1 回ずつ、マシン全体の CPU の使用率が 25% 未満で、ほかの E2E・ベンチマーク（コマンドに `pytest`・`playwright`・`chrome-headless`・`headless_shell`・`benchmarks.large_table` を含むプロセス）が無い状態が 20 秒続いてから動かし、その 20 秒を「前」、動いている間を「途中」として、1 秒ごとに CPU の使用率（`psutil.cpu_percent()`）、ディスクの使用率（`typeperf` の `\PhysicalDisk(_Total)\% Idle Time` の 100 からの残り）、ディスクの読み書きの量（`psutil.disk_io_counters()`）を記録した。途中も 1 秒ごとにほかの重い処理を探した。
  - 最初の回（`build` の 1 回目）で見つかった 2 つは、エージェントの IDE の CLI（`orca`）の、メッセージの本文にそうした語を含むコマンドで、重い処理ではなかった（その後、`orca` を数えないようにした）。ほかの回には現れなかった。
- 環境：これまでと同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200、NVMe の SSD）、Python 3.13.13、polars 2.0.0。計測の日付は 2026-12-10（日本時間 6:37〜7:05。レビューで区切りの読み方を変えた後に、写し作りの経路が変わる `building`・`unsorted-building`・`prebuild` を 7:24〜7:43 に測り直した。`COPY_RESUME_DELAY = 0` の 1 回は変える前の形（`collect_batches`）で 7:06〜7:09）。OS のファイルのキャッシュは消していない。

```sh
uv run -m benchmarks.large_table.run_sorted_view_reads --plans reader   # build・read・building・unsorted・unsorted-building・prebuild を種 1 → 2 → 3（各回、静かになるまで待つ）
uv run -m benchmarks.large_table.summarize_sorted_reader_reads          # 下の 2 つの表と受け入れ条件の確かめを出す
```

**結果**（作成は秒、ほかの時間は ms。3 回の中央値と（最小〜最大）、最大は 3 回の中の最大、ピークメモリは 3 回の最大）

| 計測 | 作成 秒 | p50 | p95 中央値（最小〜最大） | 最大 | 作っている間に始まった回 | その p95 中央値（最小〜最大） | ピーク GiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 作成（最初の並べ替えの読み出し、`prebuild_copy=False`） | 29.7（28.5〜37.4） | - | - | - | - | - | 3.53 |
| 並べ替え、写しの後 | - | 222.5 | 268.4（266.2〜278.9） | 342.4 | - | - | 3.27（写しを作った回）／0.56 |
| 並べ替え、写しを裏で作っている間 | - | 1,045.4 | 1,168.9（1,168.5〜1,183.4） | 1,297.4 | 200・200・200 | 1,168.9（1,168.5〜1,183.4） | 3.05 |
| 並べ替え無し、裏の処理なし | - | 47.8 | 64.5（64.1〜77.6） | 80.2 | - | - | 0.30 |
| 並べ替え無し、写しを裏で作っている間 | - | 61.6 | 77.1（72.9〜77.6） | 81.9 | 200・200・200 | 77.1（72.9〜77.6） | 2.86 |
| 裏で作る写し（読み出し無し、`prebuild_copy=True`） | 32.8（32.8〜33.1） | - | - | - | - | - | 2.86 |

計測の前と途中の使用率（%・MiB/s。各回の平均の、3 回の中央値と（最小〜最大）。「途中の最大」は各回の最大の中央値）：

| 計測 | 前の CPU | 途中の CPU | 途中の CPU の最大 | 前のディスク | 途中のディスク | 途中のディスクの最大 | 途中の読み MiB/s | 途中の書き MiB/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 作成 | 4.1（3.9〜8.6） | 90.2（77.2〜91.8） | 100.0 | 1.9（1.3〜2.4） | 51.4（43.2〜62.6） | 82.5（76.7〜100.0） | 979.5（760.9〜1,008.5） | 929.9（738.2〜962.2） |
| 並べ替え、写しの後 | 5.6（4.9〜9.0） | 39.2（38.5〜61.4） | 50.8（46.3〜100.0） | 1.4（1.0〜3.6） | 14.6（14.2〜27.4） | 41.8（41.4〜65.9） | 703.5（687.3〜838.1） | 1.7（0.3〜373.2） |
| 並べ替え、写しを裏で作っている間 | 3.4（2.7〜5.1） | 77.2（76.8〜77.3） | 94.1（90.4〜96.1） | 0.8（0.7〜2.5） | 48.5（47.3〜56.2） | 92.8（83.4〜97.7） | 2,400.3（2,397.5〜2,402.9） | 111.8（110.9〜112.0） |
| 並べ替え無し、裏の処理なし | 5.5（3.9〜5.9） | 11.1（9.2〜14.1） | 15.7（12.5〜23.1） | 0.6（0.5〜4.6） | 10.1（9.2〜13.9） | 13.9（12.9〜15.9） | 524.9（453.3〜714.0） | 0.1（0.1〜0.2） |
| 並べ替え無し、写しを裏で作っている間 | 5.5（4.7〜5.5） | 57.6（57.0〜57.8） | 87.3（83.2〜92.1） | 3.3（1.0〜4.2） | 32.3（31.8〜33.1） | 75.5（70.6〜79.1） | 768.1（761.9〜768.8） | 604.8（594.2〜609.8） |
| 裏で作る写し | 5.1（4.5〜5.2） | 73.3（71.9〜75.6） | 86.8（83.2〜87.1） | 2.1（1.4〜3.0） | 38.1（36.9〜40.9） | 66.4（57.9〜83.3） | 869.4（847.1〜871.8） | 827.4（803.4〜829.0） |

- 写しを裏で作っている間の並べ替え：200 回のすべてが写しを作っている間に始まった（続けて読むので、写し作りは読み終わるまで待った）。最初の並べ替えの読み出し（行番号のキャッシュを作る。時間に入れない）は 3.0〜3.3 秒（#57 では 9.9〜13.4 秒）。1.2 秒を超えたのは 200 回のうち 3〜7 回で、200 回の中にばらけた（1,203〜1,297ms）。最後の読み出しはリーダーを作ってから 213.3〜215.1 秒に終わり、写しは 246.9〜249.2 秒にできた（読み終わってから 33.6〜34.1 秒）。途中の使用率はその写し作りの約 34 秒を含む。
- 並べ替え無し、写しを裏で作っている間：同じく 200 回のすべてが写しを作っている間に始まり、p95 は 75.9〜77.5ms（#57 では作っている間に始まった回の p95 が 790.5〜1,104.3ms）。写しは読み終わってから 33.3〜33.4 秒でできた。
- 写しの後の p95（268.4ms）は #57（251.9ms）より 16.5ms 遅い。写しから読む区間のクエリの `parallel` の違いではない：同じ写しで `auto` と `none` を交互に 60 回ずつ読むと、p95 は 206ms と 199ms だった。
- 作成の 1 回目の 37.4 秒（2・3 回目は 29.7・28.5 秒）とピーク 3.53GiB（#57 は最大 2.90GiB）は、この経路のコードを変えていない（行番号のキャッシュと `sink_parquet` で作る）。内訳は測っていない。
- 写しを裏で作っている間のピーク（3.05GiB）は、読み終わった後の写し作りを含む（#57 の同じ計測は 4.17GiB。区切りを `collect_batches` で流した最初の実装では 4.01GiB）。ピークメモリの基準（作成の 3 回の最大 ≤ 4GiB）は作成（`build`）の値で見る。

**確かめ**（Issue #73 の受け入れ条件）

- 写しを裏で作っている間の並べ替えの p95（3 回の中央値）：1,168.9ms ≤ 1,200ms。
- 写しの後の p95：中央値 268.4ms ≤ 1,000ms（3 回とも ≤ 1,200ms）。作成：中央値 29.7 秒 ≤ 60 秒、ピーク最大 3.53GiB ≤ 4GiB。
- 計測の間の CPU とディスクの使用率：上の 2 つ目の表。
- `uv run -m benchmarks.large_table.summarize_sorted_reader_reads` は 3 つの確かめに `pass` を出し、終了コード 0 で終わる。

### フィルタだけの写しの読み出し（#75）

#61 の計測（「フィルタだけの先読み」）で、残る行が 1% 未満のフィルタだけの状態は、R0 でも 300ms を超えた（0.1% で p95 376.6ms、0.01% で 738.6ms）。#75 で、遅さの元を測って確かめ、案を測って比べ、写しがあれば写しから読む形にして 300ms 以下にした（「並べ替えとフィルタのキャッシュ」の「#75 で決めたこと」）。

**遅さの元**

- 残る行が少ないと、行番号が離れる（0.1% で平均約 1,000 行、0.01% で約 10,000 行おき）。M3 は 1,024 行（`SLICE_GAP`）未満しか離れていない行番号を 1 つの区間にまとめるので、100 行の要求がほぼ 100 個の区間になる。区間ごとに、元のデータのその行の行グループ（262,144 行）の 50 列の列チャンクを読んで解く。並べ替え (a) を元のデータから読むのと同じ遅さの理由（「並べ替えた順の写し（#57）」）。
- 確かめ（`tmp/` の試しのスクリプトで、同じリーダー・同じ行番号のキャッシュ・同じ M3 のまま、行を読む表だけを替えて交互に 60 回ずつ読んだ。ほかの worker の処理が動いていたときなので、値は比べるためだけのもの）：0.1% の p95 は、元のデータからが 387.2ms、写し（行グループ 16,384 行）からが 136.0ms。行番号のキャッシュを読む所は同じなので、時間の多くは元のデータの大きな行グループを読んで解く所にある。

**比べた案**

| 案 | 中身 | 作る時間 | 足すディスク | ピークメモリ |
| --- | --- | --- | --- | --- |
| 今のまま（元のデータから読む） | 今の M3 | - | 無し | 下の `table` の行 |
| 写しから読む（選んだ案） | #57 の写し（全列・行グループ 16,384 行）から M3 で読む。写しは並べ替えのためにすでに作る | 約 30 秒（1 億行 × 60 列。#73 の作成の中央値 29.7 秒、裏で作れば読み出しが無いとき約 33 秒） | 無し（写しは並べ替えのためにある。写し自体は約 28.1GiB） | 写しを作るとき最大 3.53GiB（#73）。読み出しは下の `copy` の行 |
| 結果全体を書く（試作） | 条件ごとに、条件に合う行の全列と行番号を `sink_parquet(..., compression="zstd", row_group_size=16384)` で 1 つのファイルに書き、位置で切り出して読む | 条件ごとに約 11 秒 | 条件ごとに、残る行の割合 × 写しの大きさほど（0.1% で 29.1MiB、0.01% で 2.9MiB） | 下の `result` の行（作るのを含む） |

- 結果全体を書く案のディスクの最悪の場合：1 つの条件で、1% で約 290MiB、50% で約 14GiB、全部の行が残る条件で約 28GiB。部品は行番号のキャッシュを消さないので（2-6 の決定）、同じ形で持つと、条件を変えるたびに増え、上限が無い（今の行番号のキャッシュは 1 つの条件で最大約 300MB）。
- 試作の結果全体のファイルは、`pl.scan_parquet(...).with_row_index().filter(pl.col("f00") <= <p>).sink_parquet(...)` で書いた（部品には入れていない。`read_filter_view --mode result`）。

**試したこと**

- 最初の実装は、写しから読むときに読み出しのたびに `pl.scan_parquet(<写し>, parallel="none")` を作っていた（並べ替えの読み出しの #57・#73 の形のまま）。種 1 の計測で、50% のフィルタの R0 の p95 が 161.3ms で、元のデータから（#61 で 95.5ms）より遅かった。
- 写しは行グループが 6,104 個（元のデータは 382 個）で、フッターは 30,236,298 バイト（元のデータは 1,948,007 バイト）。`tmp/` の試しで、同じ写しを、読み出しのたびにスキャンを作る形と、1 つのスキャンを持ち続ける形で交互に 60 回ずつ読むと（混んだマシンで 1 回だけ）、50% の R0 の p95 は 150.7ms と 55.0ms（元のデータからは 110.5ms）、0.1% の R0 は 247.1ms と 136.0ms（元のデータからは 387.2ms）。持ち続ける形にした（「#75 で決めたこと」の「写しのスキャンを持つ」）。下の計測は、この形で測り直した。

**計測の条件**

- データ・状態・位置・止め方・p95 は「フィルタだけの先読み」（#61、PR #70）と同じ（`tall.parquet` は 1-1 で作ったファイルを作り直さずに使い、`--check` で条件と合うことを確かめた）。
- 入口：`LargeTableReader([<tall.parquet>], cache_dir=<空のディレクトリ>, prebuild_copy=...).read(ReadRequest(...))`。測ったもの（`read_filter_view --mode`）：
  - `table`：写しの無いリーダー（`prebuild_copy=False`）。#75 より前と同じ読み方。
  - `copy`：写しのあるリーダー（`prebuild_copy=False` で、作ってあった写しをキャッシュのディレクトリにハードリンクで置く）。写しは計測の前に 1 度だけ作り（計測のプロセスの外。どの回のピークメモリにも入らない）、回ごとにリンクを置いて消す。
  - `building`：`prebuild_copy=True` のリーダーで、写しを裏で作っている間（裏で作り始めてすぐ読み始める）。200 回を止めずに読み、その後に写しができるまで待って、リーダーを作ってから写しができるまでの秒を記録した。p95 は写しを作っている間に始まった回の `ceil(0.95 × 回数)` 番目。
  - `result`：結果全体を書く試作。作る時間（最初の 1 回の代わり）、ファイルの大きさを記録した。
- `table`・`copy` はすべての割合（0.5・0.1・0.01・0.001・0.0001）と R0・R3、`building`・`result` は 1% 未満の割合（0.001・0.0001）の R0 だけ（1% 未満では先読みしないので、画面の読み出しは R0）。
- ほかの重い処理と使用率：#73 と同じく、1 回ずつ、マシン全体の CPU の使用率が 25% 未満で、ほかの E2E・ベンチマーク（コマンドに `pytest`・`playwright`・`chrome-headless`・`headless_shell`・`benchmarks.large_table` を含むプロセス）が無い状態が 20 秒続いてから動かし（`process_tree --wait-quiet`）、動いている間も 1 秒ごとに探した。そうしたプロセス（ほかの worker の `pytest`）が途中に現れた 6 回は、捨てて測り直した。測り直した後に残った 3 回のうち、2 回はコマンドの文に `pytest` の語を含むだけの `gh pr comment` と `grep`（重い処理ではない）で、1 回（`copy` の 0.1% の R3、種 1）は、この計測のまとめのスクリプト（1 秒ほどで終わる）。その回は 1 秒超えで止まり、種 2・3 も同じく止まったので、測り直していない。
- 環境：これまでと同じ開発者のマシン（RAM 31GiB、6 コア 12 スレッド、64 ビットのデスクトップ向けの OS、版 10.0.26200、NVMe の SSD）、Python 3.13.13、polars 2.0.0。計測の日付は 2026-12-10（日本時間 10:09〜16:02。ほかの worker の処理で静かになるのを待つ間を含む）。OS のファイルのキャッシュは消していない。

```sh
uv run -m benchmarks.large_table.generate --data tall          # あれば作り直さない
uv run -m benchmarks.large_table.run_filter_view_reads         # 種 1 → 2 → 3、table・copy・building・result の順に 1 回ずつ別のプロセスで（--seeds・--modes・--fractions・--variants で絞れる）
uv run -m benchmarks.large_table.summarize_filter_view_reads   # 下の表と確かめを出す
```

1 回だけなら `uv run -m benchmarks.large_table.read_filter_view --mode copy --fraction 0.001 --variant R0 --seed 1 --out tmp/large_table/results/filter_view_copy_0.001_R0_seed1.json`。結果は `tmp/large_table/results/filter_view_<mode>_<p>_<R0|R3>_seed<種>.json`（と `_memory.json`）。

**結果**（時間は ms。p50 は 3 回の中央値、p95 は 3 回の中央値と（最小〜最大）、最大は読んだ回の中の最大、ピークメモリは 3 回の最大。「> 1000」は 1 秒を超えて止めた回）

`table`（写しが無い。#75 より前と同じ読み方）：

| `f00` の上限 | 状態の行数（割合） | 先読み | p50 | p95 中央値（最小〜最大） | 最大 | ピークメモリ GiB | 1 秒超えで止めた回 | 300ms 以下 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 50,003,604（50.0036%） | R0 | 80.3 | 99.5（95.9〜109.5） | 124.0 | 0.60 | 0 | 満たす |
| 0.5 | 50,003,604（50.0036%） | R3 | 142.0 | 173.7（168.1〜185.0） | 223.8 | 0.67 | 0 | 満たす |
| 0.1 | 10,003,206（10.0032%） | R0 | 92.2 | 109.7（95.7〜110.0） | 158.0 | 0.52 | 0 | 満たす |
| 0.1 | 10,003,206（10.0032%） | R3 | 143.7 | 180.1（176.3〜181.3） | 230.0 | 0.86 | 0 | 満たす |
| 0.01 | 1,000,335（1.0003%） | R0 | 93.1 | 124.5（110.8〜126.1） | 157.7 | 0.68 | 0 | 満たす |
| 0.01 | 1,000,335（1.0003%） | R3 | 220.3 | 263.1（256.2〜264.1） | 337.3 | 0.94 | 0 | 満たす |
| 0.001 | 100,190（0.1002%） | R0 | 317.6 | 393.7（388.7〜394.7） | 477.0 | 1.77 | 0 | 満たさない |
| 0.001 | 100,190（0.1002%） | R3 | > 1000 | > 1000（> 1000〜> 1000） | 6,174.0 | 1.84 | 3 | 満たさない |
| 0.0001 | 10,013（0.0100%） | R0 | 677.0 | 742.7（741.4〜754.7） | 855.1 | 1.54 | 0 | 満たさない |
| 0.0001 | 10,013（0.0100%） | R3 | > 1000 | > 1000（> 1000〜> 1000） | 15,662.7 | 1.60 | 3 | 満たさない |

`copy`（写しから読む。選んだ案）：

| `f00` の上限 | 状態の行数（割合） | 先読み | p50 | p95 中央値（最小〜最大） | 最大 | ピークメモリ GiB | 1 秒超えで止めた回 | 300ms 以下 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 50,003,604（50.0036%） | R0 | 46.9 | 48.6（48.6〜48.8） | 61.6 | 0.57 | 0 | 満たす |
| 0.5 | 50,003,604（50.0036%） | R3 | 94.3 | 102.5（101.5〜120.4） | 151.6 | 0.68 | 0 | 満たす |
| 0.1 | 10,003,206（10.0032%） | R0 | 46.9 | 48.4（48.4〜48.6） | 49.4 | 0.50 | 0 | 満たす |
| 0.1 | 10,003,206（10.0032%） | R3 | 94.7 | 108.7（108.1〜118.3） | 130.6 | 0.89 | 0 | 満たす |
| 0.01 | 1,000,335（1.0003%） | R0 | 47.2 | 48.7（48.7〜48.9） | 51.2 | 0.70 | 0 | 満たす |
| 0.01 | 1,000,335（1.0003%） | R3 | 125.1 | 148.0（145.6〜151.2） | 158.0 | 0.91 | 0 | 満たす |
| 0.001 | 100,190（0.1002%） | R0 | 78.0 | 81.2（80.7〜93.8） | 108.7 | 0.99 | 0 | 満たす |
| 0.001 | 100,190（0.1002%） | R3 | > 1000 | > 1000（> 1000〜> 1000） | 1,180.5 | 1.28 | 3 | 満たさない |
| 0.0001 | 10,013（0.0100%） | R0 | 123.9 | 141.4（140.1〜141.9） | 160.7 | 0.69 | 0 | 満たす |
| 0.0001 | 10,013（0.0100%） | R3 | > 1000 | > 1000（> 1000〜> 1000） | 2,634.2 | 0.75 | 3 | 満たさない |

`building`（写しを裏で作っている間。フィルタだけの読み出しは元のデータから読む）と `result`（結果全体を書く試作）：

| 計測 | `f00` の上限 | 先読み | p50 | p95 中央値（最小〜最大） | 最大 | ピークメモリ GiB | ほかに記録したもの |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `building` | 0.001 | R0 | 331.0 | 395.4（394.7〜419.6） | 503.2 | 4.21 | 200 回すべてが作っている間に始まった。写しはリーダーを作ってから 101.5（101.3〜105.7）秒にできた |
| `building` | 0.0001 | R0 | 707.3 | 844.6（772.2〜872.8） | 1,101.5 | 3.14 | 同じく 200 回すべて。写しは 180.8（173.0〜183.6）秒にできた |
| `result` | 0.001 | R0 | 8.8 | 11.0（10.2〜12.8） | 38.4 | 0.70 | 作る時間 11.0（10.8〜11.2）秒、ファイル 29.1MiB |
| `result` | 0.0001 | R0 | 6.2 | 7.4（7.1〜7.6） | 36.3 | 0.66 | 作る時間 10.8（10.7〜10.8）秒、ファイル 2.9MiB |

計測の前と途中の使用率（%。各回の平均の、回の中央値と（最小〜最大））：

| 計測 | 回 | 前の CPU | 途中の CPU | 前のディスク | 途中のディスク | ほかの重い処理が現れた回 |
| --- | --- | --- | --- | --- | --- | --- |
| `table` | 30 | 5.1（2.6〜8.3） | 17.6（10.9〜93.9） | 0.9（0.4〜5.4） | 5.2（1.4〜9.2） | 1（`grep` のコマンドの文） |
| `copy` | 30 | 6.3（3.2〜10.6） | 23.3（7.2〜85.1） | 1.0（0.5〜8.6） | 4.6（1.0〜21.1） | 1（まとめのスクリプト） |
| `building` | 6 | 4.7（4.0〜6.8） | 78.8（72.6〜85.5） | 2.4（1.2〜4.0） | 15.9（11.5〜18.7） | 1（`gh pr comment` のコマンドの文） |
| `result` | 6 | 8.3（3.5〜12.1） | 55.9（52.8〜59.8） | 2.8（0.4〜4.4） | 46.6（45.5〜48.1） | 0 |

- `table` は #61 の値（0.1% の R0 で p95 376.6ms、0.01% で 738.6ms）とほぼ同じ。
- 写しを裏で作っている間（`building`）は、フィルタだけの読み出しは元のデータから読み、裏の写し作りと取り合うので、写しが無いとき（`table`）より遅い（0.1% で 395.4ms、0.01% で 844.6ms）。読み出しが続く間は写し作りが待つ（#73）ので、写しは 200 回を読み終わってから 34.1〜36.5 秒後にできた（読み終わったのは 0.1% で 67.0〜70.0 秒、0.01% で 138.9〜147.4 秒。0.01% は 1 回が遅いので、読み終わるのが遅い）。ピークメモリは写し作りを含む。
- `copy` の 1% 未満の R3 は 1 秒を超える（写しからでも、R3 は 2,100 行を区間に分けて読むので区間が多い）。1% 未満では先読みしないので（`FILTER_READ_AHEAD_MIN_FRACTION = 0.01`）、画面の読み出しには当たらない。写しからの閾値も 0.01 のまま（`summarize_filter_view_reads` は `copy` から求めた閾値も 0.01 と出す）なので、閾値は変えない。
- 結果全体を書く案は、読み出しが一番速い（p95 7〜11ms）が、条件ごとに約 11 秒とディスクを使う（上の「比べた案」の最悪の場合）。

**選んだ案と理由**（[auto]。Issue #75 の仕様）

- 写しから読む。1% 未満の R0 の p95（3 回の中央値）は 0.1% で 81.2ms、0.01% で 141.4ms で、300ms 以下。足すディスクと作る時間は無い（写しは並べ替えのためにすでにある）。1% 以上の割合でも、写しから読むほうが元のデータからより速い。
- 結果全体を書く案は読み出しは速いが、条件ごとに約 11 秒の作成と、残る行に比例するディスク（50% で約 14GiB）が要り、写しから読む案で 300ms を満たすので選ばない。
- 写しが無い間（裏で作っている間を含む）のフィルタだけの状態は、今のまま 300ms を超える（記録だけ。「#75 で決めたこと」の「最悪の場合」）。

**確かめ**（Issue #75 の受け入れ条件）

- 残る行が 0.1%・0.01% のフィルタの R0 の p95（3 回の中央値）：写しから 81.2ms・141.4ms ≤ 300ms（`sparse: ... pass`）。
- 残る行が 1% 以上のフィルタの p95 は悪くならない：0.5・0.1・0.01 の R0・R3 のどれも、写しからの p95 の中央値が、元のデータからの中央値の 1.1 倍以下で、300ms 以下（`not slower: ... pass`。1.1 倍は、回の間のばらつきの分の余裕）。写しが無い間は、#75 より前と同じ読み方。
- `uv run -m benchmarks.large_table.summarize_filter_view_reads` は 8 つの確かめに `pass` を出し、終了コード 0 で終わる。

### 100,000 列の表の写しのメモリ（#91）

並列の E2E（`-n logical`、12 worker）を繰り返したとき、1 行 × 100,000 列の表のテスト（`test_list_of_100000_columns_draws_only_the_items_in_view`）の worker が `MemoryError` で落ち、ほかの worker の Chrome が `Target crashed` で落ちた。その表のリーダーのプロセスのメモリを、写しの作り方ごとに測った。

- 条件：Windows 11、32GB、Python 3.13、`tmp/` の一時のスクリプトで `very_wide_frame()` の `LargeTableReader` を作り、`info()` の後に 8 秒待って `close()` した。値は `GetProcessMemoryInfo` のコミット（`PagefileUsage`）とその最大。

| `copy_mode` | 8 秒後のコミット | コミットの最大 | 作業セットの最大 |
|---|---|---|---|
| `"never"` | 364MB | 366MB | 364MB |
| `"background"` | 23,848MB | 24,699MB | 963MB |

- `"background"` では、`close()` の後もコミットは 23,848MB のまま減らなかった（そのプロセスが終わるまで残る）。
- E2E のほかの表は小さい：縦長（1,000,000 行 × 7 列）は 8 秒後 376MB、横長（200 行 × 2,000 列）は 196MB（同じ測り方、`"background"`）。
- 部品の側の扱い：100,000 列の表の写しが 24GB を確保することは、この Issue では直さない（別の Issue の候補）。E2E では、その表のリーダーを `copy_mode="never"` にした（「列の索引（2-4）」の「検査」）。

### ゲート①の判定

基準は 3 つ：読み出しの p95 ≤ 300ms、`f00` の作成の時間の中央値 ≤ 60 秒、`f00` のピークメモリの最大 ≤ 4GiB。
p95 は 1-1 で選んだ読み出しの案 R3 の p95（縦長 95.9ms と横長 58.1ms の大きいほう）で、どのキャッシュの案でも同じ 95.9ms。

| 組 | p95 | `f00` の作成の時間（中央値） | `f00` のピークメモリ（最大） | 超えた基準の数 | 止める条件 |
| --- | --- | --- | --- | --- | --- |
| R3 + A | 95.9ms | 2.5 秒 | 2.64GiB | 0 | 当たらない |
| R3 + B | 95.9ms | 1.8 秒 | 2.70GiB | 0 | 当たらない |
| R3 + C | 95.9ms | 3.6 秒 | 2.88GiB | 0 | 当たらない |

**選んだ案：推奨案。API は「範囲で読む（案 R）」、先読みは R3（上下に 1,000 行ずつ・左右に 50 列ずつ）、キャッシュは「A：行番号だけの Parquet（zstd）」**

- 理由：最終の判定の選び方の 1 による。1-1 で選んだ案が推奨案「範囲で読む」で p95 が 95.9ms（≤ 300ms）、キャッシュ A が `f00` で 2.5 秒（≤ 60 秒）・2.64GiB（≤ 4GiB）を満たす。
- B は作成が A より 0.7 秒速いが、選び方の 1 は A が基準を満たせば A に決めるので、比べない（B の速さは、選び方の 2 で同数のときにだけ使う）。
- 止める条件（どの組も p95 > 1 秒、ピーク > 8GiB、または作成 > 180 秒）には当たらないので、まとめ役には聞かずに進める。
- `uv run -m benchmarks.large_table.summarize_sort_cache` がこの選び方を当てはめ、`chosen: R3 + A (rule 1: ...)` を出す。

## 版

- 版は `VERSION` だけに書き、`pyproject.toml` は hatch の dynamic version（`[tool.hatch.version]` の `path = "VERSION"`）でそれを読む。ribuka/polars-helpers の `pyproject.toml` と同じ形。（まとめ役の指示）
  - 理由：版を書く場所を 1 か所にし、`pyproject.toml` と `VERSION` の食い違いを無くすため。
- `[tool.uv]` の `cache-keys` に `VERSION` を入れ、`VERSION` が変わると uv がパッケージを入れ直すようにする。
- `release.yml` も `VERSION` からタグ（`v<版>`）を作る。
