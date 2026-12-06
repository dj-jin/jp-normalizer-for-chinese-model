# jp-normalizer-for-chinese-model

Qwen3.8-FN や DeepSeek などの中国系モデルを **Hermes Agent ＋ Basalt** で日本語運用すると、ときどき簡体字や韓国語、不自然な英語が文章に混ざってしまいます。

このリポジトリは、そうした外国語の混入を防ぎ、**普段の応答スピードを落とさずに自然な日本語だけを表示するための「Basalt 用パッチ ＋ Hermes Agent プラグイン」のセット**です。

追加のライブラリは一切不要で、Python 標準機能だけで動きます。

---

## どんな悩みを解決するの？

中国系モデルは日本語がとても上手ですが、長文や敬語・難しい質問になると、次のような崩れが急に混ざることがあります。

- **簡体字や中国語 IT 用語が混ざる**（例：`设置`、`文件`、`程序`、`日志`、`氛围`、`风刺`）
- **韓国語やロシア語が一瞬だけ混ざる**（例：`させていただきたい와는`）
- **日本語の途中に変な英語が紛れる**（例：`お budgets のご要望`、`suchようなこと`、`isolatedな`、`corrected 版`）
- **不自然な省略語や翻訳調になる**（例：`出力形`、`返却形`、`発番`）
- **モデルが末尾に勝手な言い訳を足す**（例：`※作成中に気づいた点：本文中に誤って…`）

---

## なぜ「Basalt ＋ Hermes」の 2 つセットなのか？

片方だけだと「外国語がたくさん出てしまい、あとから直すのに何分も待たされる」状態になりがちです。
そこで、**「入口で防ぐ」＋「出口で仕上げる」** の 2 段構えにしています。

```text
[あなたの質問]
      │
      ▼
① Basalt パッチ（入口・待ち時間 0 秒）
   思考の書き出しに「日本語で考える。ここでは、」を自動挿入
   → 頭の中からほぼ 100% 日本語になり、外国語の混入が激減！
      │
      ▼
② Hermes プラグイン（出口）
   ・裏方の作業（subagent 等） → 決まった単語だけ 0 秒で置き換え（待ち時間なし）
   ・ユーザーへの最終回答だけ → 残った崩れを 1 回でチェック＆修正して表示
      │
      ▼
[自然な日本語の回答]
```

---

## Hermes プラグインの 4 つの特徴

1. **最初から日本語で答えるよう誘導 ＋ 履歴をきれいに保つ**
   - リクエストごとに「日本語で考え、日本語で答える」ルールをシステム指示の先頭へ自動で入れます。
   - 次のターンで過去の会話をモデルへ渡すときは、前回の検査フッターや赤字表示を自動で取り除くため、モデルがログを真似したり混乱したりしません。
2. **裏方エージェントでは待たされない（0 秒処理）**
   - ユーザーに直接見せない裏側の処理（`subagent`・`curator`・`background_review` など）では、AI による校閲や進捗表示を行わず、決まった中国語単語の置き換え（`设置 → 設定` など）だけを瞬時に行います。
3. **最終回答は「直す場所だけ」を 1 回で修正（コード内は完全保護）**
   - **コードブロック（` ```...``` `）・インラインコード（`` `config.toml` `` や `` `file_path` `` 等）・コマンド・URL・ファイルパスの中は、プログラムやコマンドが壊れないよう意図的に一切書き換えません**（コード内の文字列やコメントに外国語や英語が含まれていてもそのまま維持されます）。あわせて Markdown の構造（`**太字**`・`~~打ち消し~~` のペア、表の `|`、リンクの `](`、見出し・箇条書き・引用の行頭記号）を壊す編集も自動ブロックします。
   - その一方で、コードの外側の日本語本文に紛れた不自然な英語（`budgets`、`such` 等）や外国語、勝手な言い訳メモはそのまま見つけて直します。
   - 本文を丸ごと書き直させるのではなく、**「修正する箇所の前後（助詞・名詞を含む短い文節）だけ」** を AI に返してもらい、Python が一瞬で差し替えます（問題なければ数トークンで即終了。4文字以上の同一文節は全箇所へ 0 ms 一括適用）。
   - 校閲時だけ **途中メモ（`<think>`）の書き出しを省いた即答モード ＋ `json_schema` 構造化出力**（`temperature=1.0`・出力上限引き上げ・600秒タイムアウト）をストリーミング実行し、長文の途中打ち切りを防ぎつつ **5 秒ごとの文書文字位置％** をリアルタイム表示します。
   - 一部の修正抜粋が一致しなかった場合や修正漏れが残った場合も、一致した修正はすべて生かし、**2 周目以降は残存箇所の該当行（＋前後 1 行）だけを局所抽出**して「`修正漏れを修正中`」として高速回収します（最大 50 回まで段階的に継続。進捗ゼロの失敗が 2 回続いた場合や外国語文字が残った場合だけ未修正箇所を赤字表示）。
   - もっと超長文で 50 回でも足りない場合は、`__init__.py` 先頭付近の `_MAX_REVIEW_ATTEMPTS = 50` の数字を増やせば上限を引き上げられます（進捗ゼロ時の自動停止回数はすぐ下の `_MAX_NO_PROGRESS_ATTEMPTS = 2` で調整できます）。
4. **普段は 1 行、直したときだけクリックで詳細を開けるスッキリ表示**
   - 問題がなかったときは、邪魔にならない 1 行表示だけです：
     ```text
     [日本語検査] 置換:無し / 校閲:問題なし(8秒)
     ```
   - 単語の置き換えや校閲での修正があったときだけ、**クリックで開ける入れ子の折りたたみ表示**になります。外側の `[日本語検査]` をクリックすると **「置換」** と **「校閲」** が別々に並び、それぞれをクリックして中身を確認できます：
     ```text
     ▼ [日本語検査] 置換:1件 / 校閲:2件修正(10秒)
       ▼ 置換 (1件)
         ・设置 → 設定 (1回)
       ▼ 校閲 (2件修正・10秒)
         ・箇所 1/2 (1回目・修正済)
           前: お budgets のご要望
           後: ご予算のご要望
         ・箇所 2/2 (1回目・削除)
           前: ※作成中に気づいた点：本文中に誤って…
           後: (削除)
     ```
   - ※この折りたたみログは画面上ではそのまま残って後から確認できますが、次のターンで AI へ送る直前に裏側で自動で取り除かれるため、AI の会話履歴が汚れることはありません。

---

## 対象環境

- **Hermes Agent（v0.23.6） ＋ Basalt（v0.6.2 / v0.7.0） ＋ Qwen3.8-Flash-Next 等の中国系モデル専用**です。
- 他の推論サーバー（llama.cpp / vLLM / LM Studio / Ollama 等）やクラウド API での動作はサポート対象外です。MIT ライセンスですので、別環境へ対応させたい場合はご自由に Fork・改変してください。

### 他環境向けに Fork・移植する際の注意点ガイド

別の推論サーバー（llama.cpp / vLLM / LM Studio / Ollama / 各種クラウド API）や別モデル向けに移植する場合は、以下の 5 点でハマりやすいので参考にしてください。

#### 1. 校閲がタイムアウトする・長考して終わらない（最重要）
- **起きやすい症状**：校閲に 1〜2 分かかる、`Request timed out` でリトライを繰り返す、または JSON 形式が崩れて失敗する。
- **原因**：Hermes 本体の `auxiliary_client` は、`custom` プロバイダへ標準の `max_tokens` を送らずに切り捨てる仕様があります。そのため校閲時に `<think>`（途中メモの書き出し）が止まらないと、モデルが上限なしで延々と考え続けてしまいます。
- **見る場所と直し方**：`__init__.py` の **`_call_diff_llm_fast()`** を確認してください。現在は Basalt 向けに `extra_body` へ次の 3 つを直接渡して解決しています。
  - `"chat_template_kwargs": {"enable_thinking": False}`（校閲だけ途中メモ書き出しを省いて即答させる）
  - `"response_format": {"type": "json_schema", ...}`（出力を `{"edits":[...]}` の JSON 形式に厳密固定する）
  - `"max_tokens": max_tokens`（Hermes 側の切り捨てを回避して出力上限を確実に届ける）
- **移植先ごとの目安**：
  - **llama.cpp / vLLM**：そのまま動くことが多いですが、バージョンによっては `enable_thinking` の代わりに `reasoning_effort: "none"` や `thinking_budget_tokens` へ書き換えてください。
  - **クラウド API（OpenAI / Anthropic / OpenRouter 等）**：現在は `provider == "custom"` のときだけ `_call_diff_llm_fast()` が動く設計です。クラウド API で高速化したい場合は、その分岐を調整し、各 API がサポートする JSON モード・`reasoning_effort` に合わせてください。

#### 2. 入口の `thinking-prefix` パッチを新しい Basalt や他サーバーへ対応させるとき
- **起きやすい症状**：プラグイン単体でも外国語は修正できますが、入口の防御がないとメイン会話で簡体字や英語が増え、出口の校閲で直す量が増えて遅くなります。
- **Basalt が新しいバージョン（v0.6.3 以降など）に上がった場合**：
  1. まずは **`python .../apply_patch.py --basalt-dir "<新Basaltのフォルダ>" --check`** を実行してみてください（ファイルは変更されません）。
  2. すべて `[適用予定]` と出れば、新バージョンでもそのまま適用できます。
  3. もし一部に `[不一致]` が出た場合は、Basalt 本体のコードが変わっています。`apply_patch.py` は次の 4 ファイルへ機能を追加しているだけなので、新バージョンの該当箇所に合わせて調整すれば追従できます：
     - `serve/config.py`：設定項目 `thinking-prefix` と CLI 引数 `--thinking-prefix` を追加
     - `serve/frontend.py`：リクエスト単位の `chat_template_kwargs.thinking_prefix` を受け付ける処理
     - `serve/server.py`：起動時に設定値を `Service` へ渡す処理
     - `serve/service.py`：`<think>\n` の直後に文字列を挿入し、ストリーム先頭の `reasoning_content` として送出する処理
  4. ※もし将来の Basalt 本体に同様の公式機能が追加された場合は、このパッチ自体を当てる必要はなくなります。

> **AI コーディングエージェント（Codex / Claude Code / Cursor 等）に新 Basalt への追従を任せるときのコピペ指示**：
> ```text
> このリポジトリの basalt-thinking-prefix/apply_patch.py を、新しいバージョンの Basalt（フォルダパス：<新Basaltのパス>）に対応させてください。
> 1. まず --check を実行して [不一致] の箇所を確認する
> 2. 新 Basalt の serve/{config,frontend,server,service}.py を読み、apply_patch.py の 4 つの役割（設定項目追加・リクエスト単位の上書き受付・Service への引き渡し・<think>\n 直後への文字列挿入とストリーム先頭の reasoning_content 送出）を新コードに合わせて更新する
> 3. もし新 Basalt 本体に同等の公式機能が既に実装されている場合は、パッチ不要である旨を報告する
> 4. 更新後、tests/test_basalt_thinking_prefix.py と対象 4 ファイルの py_compile が通ることを確認する
> ```

- **Basalt 以外のサーバー（llama.cpp / vLLM / Ollama 等）へ移植する場合**：
  - サーバー側のチャットテンプレート（`.jinja` 等）で `<think>\n` の直後に短い日本語（例：`日本語で考える。ここでは、`）を事前挿入し、あわせてストリーム先頭の `reasoning_content` として補完すると同じ効果が得られます。

> **AI コーディングエージェントに他サーバー向けの Fork・移植を任せるときのコピペ指示**：
> ```text
> このリポジトリ（jp-normalizer-for-chinese-model）を <使いたいサーバー名（例：llama.cpp / vLLM）> と <使いたいモデル名> 向けに移植してください。
> README の「他環境向けに Fork・移植する際の注意点ガイド」を確認し、特に __init__.py の _call_diff_llm_fast()（校閲時の即答モード・JSON 構造化制約・max_tokens の渡し方）と、入口の日本語思考プリフィル方法を対象サーバーの仕様に合わせて調整してください。
> 最後に tests/test_jp_normalizer.py が全件パスすることを確認してください。
> ```

#### 3. サーバーの同時実行スロット数は「2 以上」にする
- **起きやすい症状**：校閲自体は数秒で終わるのに、次のターンでメイン会話の読み込みが毎回最初からやり直しになり、極端に遅くなる。
- **原因**：校閲はメイン会話とは別の LLM リクエストとして飛ぶため、推論サーバーが 1 スロット（`parallel: 1`）しかないと、校閲のたびにメイン会話の記憶（KV キャッシュ）が追い出されてしまいます。
- **直し方**：移植先でも同時処理スロットを **2 以上** にしてください（例：Basalt v0.6.2 の `"parallel": 2`、llama.cpp の `-np 2` など。Basalt v0.7.0 以降は動的スロット化されたため `"parallel"` は不要で、必要に応じて `engine.conversation-cache-mib` を設定します）。

#### 4. モデルごとの `temperature` と校閲ルールを調整する
- **起きやすい症状**：同じ表現を延々と繰り返すループに入る、または意図しない言い換えが増える。
- **見る場所と直し方**：
  - Qwen3.8 系は低い `temperature`（`0.3` 等）で思考ループに入りやすいため、`__init__.py` の `_correct_diff()` / `_call_diff_llm_fast()` で `temperature=1.0` を指定しています。別モデル（DeepSeek・GLM・Gemma 等）へ移植する場合は、そのモデルの推奨温度に合わせてください。
  - 校閲の厳しさや修正ルールを変えたい場合は、`__init__.py` の `_CORRECTION_DIFF_SYSTEM`（校閲 AI への指示文）と `replace-words.json`（0 秒で機械置換する単語辞書）を調整してください。

#### 5. Hermes 本体がバージョンアップしたときの確認・追従方法
- **基本の挙動**：通常は `hermes update` をしてもプラグインはそのまま動きます。まずはアップデート後に `hermes plugins list` で `enabled` になっているか、チャットで校閲が数秒で動くかを確認してください。
- **もし動かなくなった・急に遅くなった・進捗カードが変になった場合**：
  このプラグインが Hermes 本体の内部 API とつながっているのは `__init__.py` の次の 4 箇所だけです。症状に合わせて該当箇所を確認してください：
  1. **プラグイン自体が読み込まれない／校閲が動かない** → `register()`（`transform_llm_output` フック・`llm_request` ミドルウェアの登録）
  2. **校閲が急に遅くなった・タイムアウトするようになった** → `_call_diff_llm_fast()`（`agent.auxiliary_client.call_llm` / `_read_main_provider`・`agent.plugin_llm._extract_text` の呼び出し。名前が変わると高速モードがスキップされ標準呼び出しへ落ちます）
  3. **返答後に「日本語校閲」カードだけが単独で出るようになった**（v0.23.6 では対応済み） → `_detect_internal_origin()`（`agent.turn_facade.detached_fork_origin()`・`agent.thread_scoped_output`・裏方スレッド名の判定）
  4. **校閲中の「日本語校閲」進捗カードが表示されなくなった** → `_publish_session_event()`（`gateway.session_plugin_rpc.publish_session_event`）

> **AI コーディングエージェント（Codex / Claude Code / Cursor 等）に新 Hermes への追従を任せるときのコピペ指示**：
> ```text
> Hermes Agent を新バージョンへアップデートしたので、このプラグイン（jp-normalizer-for-chinese-model）の __init__.py を最新版の Hermes に合わせて点検・修正してください。
> 1. Hermes 本体のソースコードを確認し、__init__.py の 4 箇所（register のフック/ミドルウェア登録、_call_diff_llm_fast の auxiliary_client 呼び出し、_detect_internal_origin の裏方フォーク/スレッド判定、_publish_session_event の進捗イベント送信）が新 Hermes の API と一致しているか確認する
> 2. 変更があった箇所だけ新 Hermes に合わせて修正する（校閲時の enable_thinking=False ＋ json_schema ＋ max_tokens の高速動作と、メイン会話の思考設定に触れない方針は維持すること）
> 3. 最後に tests/test_jp_normalizer.py が全件パスし、Hermes の PluginManager でエラーなくロードできることを確認する
> ```

---

## かんたん導入手順（2 ステップ）

### Step 1：Hermes Agent にプラグインを入れる

```bash
hermes plugins install dj-jin/jp-normalizer-for-chinese-model --enable
```

これでプラグイン本体と Basalt 用パッチが一式まとめて入ります（別途 `git clone` する必要はありません）。

- インストール先（Windows）：`%LOCALAPPDATA%\hermes\plugins\jp-normalizer-for-chinese-model\`
- インストール先（macOS / Linux）：`~/.hermes/plugins/jp-normalizer-for-chinese-model/`

※手動で入れる場合は、このリポジトリ一式を上記の場所へコピーし、`config.yaml` の `plugins.enabled` に `jp-normalizer-for-chinese-model` を追加してください。
※もしインストールや有効化の途中で `invalid peer certificate: UnknownIssuer` のような英語のエラーが出た場合は、下の [インストール時に証明書エラーが出るとき](#インストール時に証明書エラーが出るとき) をご覧ください。

### Step 2：Basalt に `thinking-prefix` パッチを当てる

Step 1 で入ったフォルダの中の `apply_patch.py` を、Basalt のフォルダに対して実行します。
実行前に元のファイルは自動で `.bak` としてバックアップされるため、あとからいつでも元に戻せます。

```powershell
# Windows (PowerShell) の例（Basalt v0.6.2 / v0.7.0 両対応）
# 1. まずは事前チェック（ファイルは変更されません）
python "$env:LOCALAPPDATA\hermes\plugins\jp-normalizer-for-chinese-model\basalt-thinking-prefix\apply_patch.py" --basalt-dir "C:\Basalt\basalt-v0.7.0-windows-x64" --check

# 2. 問題なければ適用
python "$env:LOCALAPPDATA\hermes\plugins\jp-normalizer-for-chinese-model\basalt-thinking-prefix\apply_patch.py" --basalt-dir "C:\Basalt\basalt-v0.7.0-windows-x64"
```

> ※macOS / Linux では `~/.hermes/plugins/jp-normalizer-for-chinese-model/basalt-thinking-prefix/apply_patch.py` を指定してください。手動で `git clone` したフォルダから直接実行することもできます。

次に、Basalt の設定ファイル（`basalt_config.local.json`）へ `"thinking-prefix"` と `"parallel": 2` を書き足します（設定例：[basalt-thinking-prefix/basalt_config.example.json](./basalt-thinking-prefix/basalt_config.example.json)、詳しい説明：[basalt-thinking-prefix/README.md](./basalt-thinking-prefix/README.md)）。

```json
{
  "alias": "qwen38-fn",
  "parallel": 2,
  "fit-max-tokens": true,
  "thinking-prefix": "日本語で考える。ここでは、"
}
```

> **ちょっとしたコツ**: Basalt v0.6.2 では `"parallel": 2` 以上にしておくと、校閲を別の枠で処理してくれるためメイン会話の記憶（KV キャッシュ）が消えずに済みます。Basalt v0.7.0 以降では `"parallel"` は不要（動的スロット）なので削除し、RAM に余裕があれば `engine.conversation-cache-mib` の設定をおすすめします。

最後に **Basalt** と **Hermes（または Hermes Desktop）** を再起動すれば導入完了です！

---

## あわせて設定すると便利な項目（セッション名の中国語化を防ぐ）

Hermes がチャット履歴のタイトルを自動で付ける処理は、プラグインの外側で動いています。
`config.yaml` に次の 3 行を足しておくと、セッション名もきちんと日本語で付くようになります。

```yaml
auxiliary:
  title_generation:
    language: "Japanese (日本語のみで書き、中国語や簡体字は使わないこと)"
```

---

## よく出る単語を自分で追加したいとき

- **待ち時間 0 秒で自動置換する単語**: 同梱の [replace-words.json](./replace-words.json) を開いて `"元の語句": "置き換え後"` を書き足すだけです（Python コードを触る必要はありません）。
  ```json
  {
    "设置": "設定",
    "程序": "プログラム",
    "日志": "ログ"
  }
  ```
- **校閲 AI にこっそり注意を促す語句（日本語でも使う紛らわしい語など）**: `detector.py` の `MAP` で調整できます。

---

## 動作テストの実行

Python 3.10 以降があれば、追加インストールなしでテストを実行できます。

```bash
python tests/test_jp_normalizer.py
python tests/test_basalt_thinking_prefix.py
```

---

## ファイル構成

```text
jp-normalizer-for-chinese-model/
├── plugin.yaml                           # Hermes プラグインの設定情報
├── __init__.py                           # Hermes プラグイン本体
├── detector.py                           # 外国語文字の検出と単語の自動置換
├── char_set.py                           # 日本語で使わない漢字（簡体字など）の一覧
├── replace-words.json                    # 0 秒で自動置換する単語辞書（初期 61 語）
├── basalt-thinking-prefix/               # Basalt 用 thinking-prefix パッチ一式
│   ├── README.md                         # Basalt 側の詳しい手順
│   ├── apply_patch.py                    # 自動適用・チェック・復元ツール
│   └── basalt_config.example.json        # Basalt 設定ファイルの記入例
├── tests/
│   ├── test_jp_normalizer.py             # プラグインの単体テスト（33ケース）
│   └── test_basalt_thinking_prefix.py    # Basalt パッチ適用ツールのテスト
├── README.md
├── LICENSE
└── .gitignore
```

---

## インストール時に証明書エラーが出るとき

`hermes plugins install` や `hermes plugins enable` を実行したときに、次のようなメッセージが出て止まってしまうことがあります。

```text
invalid peer certificate: UnknownIssuer
```

**原因はプラグインの不具合ではありません。**
パソコンに入っている **ウイルス対策ソフト（Norton など）の通信チェック機能** や **会社・学校のネットワーク（プロキシ）** が通信の安全確認を行う際、通信の証明書を独自のものに差し替えるため、Hermes の裏側で動くツール（`uv`）が「知らない証明書だ」と警戒して止まってしまう現象です。

**直し方（そのままコピーして実行するだけ）**

「パソコン（OS）が信頼している証明書をそのまま使ってよい」と伝える設定（`UV_NATIVE_TLS=true`）を 1 行足して実行すれば解決します。

- **Windows（PowerShell）の場合**
  ```powershell
  $env:UV_NATIVE_TLS = "true"
  hermes plugins install dj-jin/jp-normalizer-for-chinese-model --enable
  ```
- **Windows（コマンドプロンプト）の場合**
  ```cmd
  set UV_NATIVE_TLS=true
  hermes plugins install dj-jin/jp-normalizer-for-chinese-model --enable
  ```
- **macOS / Linux の場合**
  ```bash
  UV_NATIVE_TLS=true hermes plugins install dj-jin/jp-normalizer-for-chinese-model --enable
  ```

> **※すでにインストール自体は終わっていて、最後の有効化（`--enable`）だけ失敗していた場合**は、上の 2 行目（macOS / Linux は後半）を `hermes plugins enable jp-normalizer-for-chinese-model` に変えて実行してください。

---

## アンインストール（元に戻す手順）

いつでも次の 2 ステップで元の状態に戻せます（同梱の `apply_patch.py` をそのまま使えるよう、先に Basalt 側を戻してからプラグインを削除するのがおすすめです）。

1. **Basalt パッチを元に戻す**（適用時に自動作成された `.bak` から復元されます）
   ```powershell
   # Windows (PowerShell) の例（macOS / Linux は ~/.hermes/plugins/... を指定）
   python "$env:LOCALAPPDATA\hermes\plugins\jp-normalizer-for-chinese-model\basalt-thinking-prefix\apply_patch.py" --basalt-dir "C:\Basalt\basalt-v0.6.2-windows-x64" --revert
   ```
   あわせて、`basalt_config.local.json` に追加した `"thinking-prefix"` の行を削除します。
2. **Hermes プラグインを削除する**
   ```bash
   hermes plugins uninstall jp-normalizer-for-chinese-model
   ```
   最後に Basalt と Hermes を再起動すれば完了です。

---

## ライセンス

MIT License — Copyright (c) 2026 DJ Jin
