# Basalt 用 `thinking-prefix` パッチ

中国系の思考モデル（Qwen3.8-FN など）に Hermes Agent の英語プロンプトを渡すと、内部の思考（`<think>`）が英語や中国語で始まりやすくなります。その結果、回答の本文にも外国語が多く混ざり、あとから校閲する時間も増えてしまいます。

このパッチを Basalt（v0.6.2 / v0.7.0 で動作確認済み）へ当てると、**思考の書き出し（`<think>\n` の直後）に `日本語で考える。ここでは、` のような日本語を待ち時間 0 秒で自動挿入**できるようになります。頭の中から日本語モードに入るため、外国語の混入がぐっと減ります。

## 適用手順

### 1. 事前チェック（ファイルはまだ書き換わりません）

```bash
python basalt-thinking-prefix/apply_patch.py --basalt-dir "C:\Basalt\basalt-v0.7.0-windows-x64" --check
```

### 2. パッチを当てる

元のファイルは自動で `.bak` としてバックアップされます。何度実行しても、適用済みの箇所は自動でスキップされるので安全です。

```bash
python basalt-thinking-prefix/apply_patch.py --basalt-dir "C:\Basalt\basalt-v0.7.0-windows-x64"
```

### 3. `basalt_config.local.json` に設定を足して再起動する

モデル設定に `"thinking-prefix"` を追加します（全体例：[basalt_config.example.json](./basalt_config.example.json)）。Basalt v0.6.2 では校閲時にメイン会話の KV キャッシュが消えないよう `"parallel": 2` も併記してください（v0.7.0 以降は動的スロット化により `"parallel"` 不要）。

```json
{
  "alias": "qwen38-fn",
  "parallel": 2,
  "fit-max-tokens": true,
  "thinking-prefix": "日本語で考える。ここでは、"
}
```

保存して Basalt を再起動すれば完了です。

## 必要なときだけ一時的に変える・オフにする

API リクエストの `chat_template_kwargs` を使うと、そのリクエストだけ個別に設定を変えられます。

- その回だけオフにする：`"chat_template_kwargs": {"thinking_prefix": ""}`
- その回だけ別の書き出しにする：`"chat_template_kwargs": {"thinking_prefix": "整理すると、"}`
- 思考オフ（`enable_thinking: false`）のリクエストでは自動的にスキップされます。

## 元に戻したいとき

次のコマンドで、自動バックアップ（`.bak`）から元の状態へきれいに戻せます。

```bash
python basalt-thinking-prefix/apply_patch.py --basalt-dir "C:\Basalt\basalt-v0.6.2-windows-x64" --revert
```
