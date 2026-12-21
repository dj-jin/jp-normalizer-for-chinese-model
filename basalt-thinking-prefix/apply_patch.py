"""Basalt (v0.6.2〜v0.10.0 確認済み) へ `--thinking-prefix` / `thinking-prefix` を追加するパッチ適用ツール。

使い方:
  適用:     python apply_patch.py --basalt-dir "C:\\Basalt\\basalt-v0.10.0-windows-x64"
  確認のみ: python apply_patch.py --basalt-dir "C:\\Basalt\\basalt-v0.10.0-windows-x64" --check
  元に戻す: python apply_patch.py --basalt-dir "C:\\Basalt\\basalt-v0.10.0-windows-x64" --revert

特徴:
- Python 標準ライブラリのみで動作
- Basalt v0.6.2〜v0.7.1（旧構成）と v0.7.3〜v0.10.0（data/flags.toml ＋ service_* 分割構成）を自動判別
- `<think>\\n`（Qwen 系）・`<think>`（DeepSeek-V4.1）・`<ernie:think>` / `<ernie:think>\\n`（ERNIE-5.5）に対応
- 適用前に各ファイルの `.bak` バックアップを自動作成
- すでに適用済みの場合はスキップ（何度実行しても安全）
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

Anchor = str | tuple[str, ...]
Replacement = str | tuple[str, ...]
Hunk = tuple[str, Anchor, Replacement]
Hunks = list[Hunk]

_COMMON_FRONTEND_HUNKS: Hunks = [
    (
        "chat_template_kwargs.thinking_prefix の受付を追加",
        "    kwargs.update(preserve_kwargs(template_kw.get(\"preserve_reasoning\")))\n"
        "    return _late_system_to_user(messages), tools, kwargs\n",
        "    kwargs.update(preserve_kwargs(template_kw.get(\"preserve_reasoning\")))\n"
        "    if \"thinking_prefix\" in template_kw:\n"
        "        tp = template_kw[\"thinking_prefix\"]\n"
        "        if tp is not None and not isinstance(tp, str):\n"
        "            raise ValueError(f\"chat_template_kwargs.thinking_prefix must be a string, not {type(tp).__name__}\")\n"
        "        kwargs[\"thinking_prefix\"] = tp or \"\"\n"
        "    return _late_system_to_user(messages), tools, kwargs\n",
    ),
]

_COMMON_SERVER_HUNKS: Hunks = [
    (
        "Service 初期化時に thinking_prefix を引き継ぐ",
        "    svc.thinking_loop_tokens = a.thinking_loop_tokens\n",
        "    svc.thinking_loop_tokens = a.thinking_loop_tokens\n"
        "    svc.thinking_prefix = a.thinking_prefix or \"\"\n",
    ),
]

_COMMON_RUN_HUNKS: Hunks = [
    (
        "run() で付与した thinking_prefix を reasoning_content としてストリーム先頭へ送出",
        (
            "        if forced_now:                                  # the parser reads it as if the model had written it\n"
            "            opening, force = parser.feed(opening_text), None\n",
            "        if forced_now:                                  # the parser reads it as if the model had written it\n"
            "            opening, force = parser.feed(self.as_written(opening_text)), None\n",
        ),
        (
            "        if forced_now:                                  # the parser reads it as if the model had written it\n"
            "            opening, force = parser.feed(opening_text), None\n"
            "        think_prefix = getattr(self._applied_thinking_prefix, \"text\", \"\") or \"\"\n"
            "        self._applied_thinking_prefix.text = \"\"\n"
            "        think_opening = parser.feed(think_prefix) if (think_prefix and thinking) else []\n",
            "        if forced_now:                                  # the parser reads it as if the model had written it\n"
            "            opening, force = parser.feed(self.as_written(opening_text)), None\n"
            "        think_prefix = getattr(self._applied_thinking_prefix, \"text\", \"\") or \"\"\n"
            "        self._applied_thinking_prefix.text = \"\"\n"
            "        think_opening = parser.feed(think_prefix) if (think_prefix and thinking) else []\n",
        ),
    ),
    (
        "最初のトークン生成時に think_opening イベントを出力",
        "                                n += 1\n"
        "                                if t in self.stop_ids:\n",
        "                                n += 1\n"
        "                                if think_opening:\n"
        "                                    for ev in think_opening:\n"
        "                                        yield \"event\", ev\n"
        "                                    think_opening = []\n"
        "                                if t in self.stop_ids:\n",
    ),
]

# Basalt v0.6.2 / v0.7.0 / v0.7.1 (旧 4 ファイル構成)
PATCH_SPEC_LEGACY: dict[str, Hunks] = {
    "serve/config.py": [
        (
            "MODEL_OPTIONS に thinking-prefix を追加",
            '"grammar", "reasoning-effort", "reasoning-budget-tokens", "thinking-loop-tokens", "answer-room",',
            '"grammar", "reasoning-effort", "reasoning-budget-tokens", "thinking-loop-tokens", "thinking-prefix", "answer-room",',
        ),
        (
            "CLI 引数 --thinking-prefix を追加",
            '    ap.add_argument("--thinking-loop-tokens", type=budget_count, default=256, metavar="N",\n'
            '                    help="end the thinking and let the model answer when it repeats one token this many times in a "\n'
            '                         "row inside the thinking (0 = never)")\n',
            '    ap.add_argument("--thinking-loop-tokens", type=budget_count, default=256, metavar="N",\n'
            '                    help="end the thinking and let the model answer when it repeats one token this many times in a "\n'
            '                         "row inside the thinking (0 = never)")\n'
            '    ap.add_argument("--thinking-prefix", default="", metavar="TEXT",\n'
            '                    help="text appended right after an open <think>, <think>\\\\n, or <ernie:think> to seed thinking language/opening (empty = off)")\n',
        ),
    ],
    "serve/frontend.py": _COMMON_FRONTEND_HUNKS,
    "serve/server.py": _COMMON_SERVER_HUNKS,
    "serve/service.py": [
        (
            "Service.__init__ に thinking_prefix と thread-local 状態を追加",
            "        self.thinking_loop_tokens = 256                  # one token repeated this often in the thinking ends it (0: off)\n",
            "        self.thinking_loop_tokens = 256                  # one token repeated this often in the thinking ends it (0: off)\n"
            "        self.thinking_prefix: str = \"\"                   # text appended right after <think> / <think>\\n / <ernie:think> when thinking is on (empty: off)\n"
            "        self._applied_thinking_prefix = threading.local()  # this request's applied thinking prefix (passed from prepare to run)\n",
        ),
        (
            "template 呼び出し前に thinking_prefix を除外",
            (
                "    def render_prompt(self, messages, tools, kwargs) -> str:\n"
                "        \"\"\"Render the template. With `effort_end`, a non-default effort is rendered as the default up to the answer\n"
                "        (same prefix, cache kept) and follows as a short system turn right before it.\"\"\"\n"
                "        kwargs = self.minimal_off(kwargs)\n",
                "    def template_args(self, kwargs) -> dict:\n"
                "        \"\"\"The request's template kwargs as the model's template takes them.\"\"\"\n"
                "        kwargs = self.minimal_off(kwargs)\n",
            ),
            (
                "    def render_prompt(self, messages, tools, kwargs) -> str:\n"
                "        \"\"\"Render the template. With `effort_end`, a non-default effort is rendered as the default up to the answer\n"
                "        (same prefix, cache kept) and follows as a short system turn right before it.\"\"\"\n"
                "        if \"thinking_prefix\" in kwargs:\n"
                "            kwargs = {k: v for k, v in kwargs.items() if k != \"thinking_prefix\"}\n"
                "        kwargs = self.minimal_off(kwargs)\n",
                "    def template_args(self, kwargs) -> dict:\n"
                "        \"\"\"The request's template kwargs as the model's template takes them.\"\"\"\n"
                "        if \"thinking_prefix\" in kwargs:\n"
                "            kwargs = {k: v for k, v in kwargs.items() if k != \"thinking_prefix\"}\n"
                "        kwargs = self.minimal_off(kwargs)\n",
            ),
        ),
        (
            "_thinking_prefix_for 追加と prepare 初期化",
            "    def prepare(self, messages, tools, kwargs, max_new=None, force=None, image_access=None):\n"
            "        \"\"\"Return (ids, thinking, max_new); an unset or non-positive max_new means the rest of the context.\n"
            "        `force` (frontend.forced_call): the opening of the call the reply must make.  Without thinking it ends the\n"
            "        prompt; with thinking, run() writes it once the thinking is over.  `image_access`: what this request's\n"
            "        connection may name as an image; without one, the remote policy.\"\"\"\n"
            "        self.embeddings.path = None\n",
            "    def _thinking_prefix_for(self, kwargs: dict, prompt: str | None = None) -> str:\n"
            "        \"\"\"Thinking prefix to append after an open <think>, <think>\\\\n, or <ernie:think>, or '' when disabled or inapplicable.\"\"\"\n"
            "        if kwargs.get(\"enable_thinking\", True) is False:\n"
            "            return \"\"\n"
            "        prefix = kwargs.get(\"thinking_prefix\") if \"thinking_prefix\" in kwargs else self.thinking_prefix\n"
            "        if not prefix:\n"
            "            return \"\"\n"
            "        if prompt is not None and not prompt.endswith((\"<think>\\n\", \"<think>\", \"<ernie:think>\\n\", \"<ernie:think>\")):\n"
            "            return \"\"\n"
            "        return prefix\n\n"
            "    def prepare(self, messages, tools, kwargs, max_new=None, force=None, image_access=None):\n"
            "        \"\"\"Return (ids, thinking, max_new); an unset or non-positive max_new means the rest of the context.\n"
            "        `force` (frontend.forced_call): the opening of the call the reply must make.  Without thinking it ends the\n"
            "        prompt; with thinking, run() writes it once the thinking is over.  `image_access`: what this request's\n"
            "        connection may name as an image; without one, the remote policy.\"\"\"\n"
            "        self.embeddings.path = None\n"
            "        self._applied_thinking_prefix.text = \"\"\n",
        ),
        (
            "_prepare_text で思考開始タグの直後に thinking_prefix を付与",
            (
                "        text, plain = self.render_text(messages, tools, kwargs)\n"
                "        tail = self.dialect.nothink_lead + force if force and kwargs.get(\"enable_thinking\", True) is False else \"\"\n",
                "        text, plain = self.render_text(messages, tools, kwargs)\n"
                "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
                "        tail = (self.dialect.nothink_lead + force) if (force and not thinking) else \"\"\n",
                "        text, plain, cuts = self.render_text(messages, tools, kwargs)\n"
                "        tail = self.dialect.nothink_lead + force if force and kwargs.get(\"enable_thinking\", True) is False else \"\"\n",
            ),
            (
                "        text, plain = self.render_text(messages, tools, kwargs)\n"
                "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
                "        if force and not thinking:\n"
                "            tail = self.dialect.nothink_lead + force\n"
                "        else:\n"
                "            prefix = self._thinking_prefix_for(kwargs, text)\n"
                "            tail = prefix\n"
                "            self._applied_thinking_prefix.text = prefix\n",
                "        text, plain = self.render_text(messages, tools, kwargs)\n"
                "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
                "        if force and not thinking:\n"
                "            tail = self.dialect.nothink_lead + force\n"
                "        else:\n"
                "            prefix = self._thinking_prefix_for(kwargs, text)\n"
                "            tail = prefix\n"
                "            self._applied_thinking_prefix.text = prefix\n",
                "        text, plain, cuts = self.render_text(messages, tools, kwargs)\n"
                "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
                "        if force and not thinking:\n"
                "            tail = self.dialect.nothink_lead + force\n"
                "        else:\n"
                "            prefix = self._thinking_prefix_for(kwargs, text)\n"
                "            tail = prefix\n"
                "            self._applied_thinking_prefix.text = prefix\n",
            ),
        ),
        (
            "_prepare (ids 経路) で思考開始タグの直後に thinking_prefix を付与",
            "        ids = self.encode_prompt(messages, tools, kwargs, spliced)\n"
            "        if force and kwargs.get(\"enable_thinking\", True) is False:\n"
            "            ids = ids + self.tok.encode(self.dialect.nothink_lead + force, parse_special=True)\n",
            "        ids = self.encode_prompt(messages, tools, kwargs, spliced)\n"
            "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
            "        if force and not thinking:\n"
            "            ids = ids + self.tok.encode(self.dialect.nothink_lead + force, parse_special=True)\n"
            "        elif thinking:\n"
            "            prefix = self._thinking_prefix_for(kwargs)\n"
            "            if prefix:\n"
            "                for _open_tag in (\"<think>\\n\", \"<think>\", \"<ernie:think>\\n\", \"<ernie:think>\"):\n"
            "                    open_ids = self.tok.encode(_open_tag, parse_special=True)\n"
            "                    if open_ids and ids[-len(open_ids):] == open_ids:\n"
            "                        ids = ids + self.tok.encode(prefix, parse_special=False)\n"
            "                        self._applied_thinking_prefix.text = prefix\n"
            "                        break\n",
        ),
        *_COMMON_RUN_HUNKS,
    ],
}

# Basalt v0.7.3〜v0.10.0 (data/flags.toml ＋ service_core.py / service_prompt.py 分割構成)
PATCH_SPEC_SPLIT: dict[str, Hunks] = {
    "data/flags.toml": [
        (
            "flags.toml に thinking-prefix オプションを追加",
            "thinking-loop-tokens.doc = {type = \"integer\", default = \"`256`\", text = \"End thinking when one token repeats this many times in a row; `0` turns it off.\"}\n"
            "thinking-max-codeblocks.flag = {value = \"N\", type = \"budget\", default = 0, scope = \"entry\"}\n",
            "thinking-loop-tokens.doc = {type = \"integer\", default = \"`256`\", text = \"End thinking when one token repeats this many times in a row; `0` turns it off.\"}\n"
            "thinking-prefix.flag = {value = \"TEXT\", default = \"\", scope = \"entry\"}\n"
            "thinking-prefix.help = \"text appended right after an open <think>, <think>\\\\n, or <ernie:think> to seed thinking language/opening (empty = off)\"\n"
            "thinking-prefix.doc = {type = \"string\", default = \"empty (off)\", text = \"Text appended right after an open `<think>`, `<think>\\\\n`, or `<ernie:think>` to seed thinking language/opening.\"}\n"
            "thinking-max-codeblocks.flag = {value = \"N\", type = \"budget\", default = 0, scope = \"entry\"}\n",
        ),
    ],
    "serve/frontend.py": _COMMON_FRONTEND_HUNKS,
    "serve/server.py": _COMMON_SERVER_HUNKS,
    "serve/service_core.py": [
        (
            "ServiceCore.__init__ に thinking_prefix と thread-local 状態を追加",
            "        self.thinking_loop_tokens = 256                  # one token repeated this often in the thinking ends it (0: off)\n",
            "        self.thinking_loop_tokens = 256                  # one token repeated this often in the thinking ends it (0: off)\n"
            "        self.thinking_prefix: str = \"\"                   # text appended right after <think> / <think>\\n / <ernie:think> when thinking is on (empty: off)\n"
            "        self._applied_thinking_prefix = threading.local()  # this request's applied thinking prefix (passed from prepare to run)\n",
        ),
    ],
    "serve/service_prompt.py": [
        (
            "template_args で thinking_prefix を除外",
            "    def template_args(self, kwargs) -> dict:\n"
            "        \"\"\"The request's template kwargs as the model's template takes them.\"\"\"\n"
            "        kwargs = self.minimal_off(kwargs)\n",
            "    def template_args(self, kwargs) -> dict:\n"
            "        \"\"\"The request's template kwargs as the model's template takes them.\"\"\"\n"
            "        if \"thinking_prefix\" in kwargs:\n"
            "            kwargs = {k: v for k, v in kwargs.items() if k != \"thinking_prefix\"}\n"
            "        kwargs = self.minimal_off(kwargs)\n",
        ),
        (
            "_thinking_prefix_for 追加と prepare 初期化",
            "    def prepare(self, messages, tools, kwargs, max_new=None, force=None, image_access=None):\n"
            "        \"\"\"Return (ids, thinking, max_new); an unset or non-positive max_new means the rest of the context.\n"
            "        `force` (frontend.forced_call): the opening of the call the reply must make.  Without thinking it ends the\n"
            "        prompt; with thinking, run() writes it once the thinking is over.  `image_access`: what this request's\n"
            "        connection may name as an image; without one, the remote policy.\"\"\"\n"
            "        self.embeddings.path = None\n",
            "    def _thinking_prefix_for(self, kwargs: dict, prompt: str | None = None) -> str:\n"
            "        \"\"\"Thinking prefix to append after an open <think>, <think>\\\\n, or <ernie:think>, or '' when disabled or inapplicable.\"\"\"\n"
            "        if kwargs.get(\"enable_thinking\", True) is False:\n"
            "            return \"\"\n"
            "        prefix = kwargs.get(\"thinking_prefix\") if \"thinking_prefix\" in kwargs else self.thinking_prefix\n"
            "        if not prefix:\n"
            "            return \"\"\n"
            "        if prompt is not None and not prompt.endswith((\"<think>\\n\", \"<think>\", \"<ernie:think>\\n\", \"<ernie:think>\")):\n"
            "            return \"\"\n"
            "        return prefix\n\n"
            "    def prepare(self, messages, tools, kwargs, max_new=None, force=None, image_access=None):\n"
            "        \"\"\"Return (ids, thinking, max_new); an unset or non-positive max_new means the rest of the context.\n"
            "        `force` (frontend.forced_call): the opening of the call the reply must make.  Without thinking it ends the\n"
            "        prompt; with thinking, run() writes it once the thinking is over.  `image_access`: what this request's\n"
            "        connection may name as an image; without one, the remote policy.\"\"\"\n"
            "        self.embeddings.path = None\n"
            "        self._applied_thinking_prefix.text = \"\"\n",
        ),
        (
            "_prepare_text で思考開始タグの直後に thinking_prefix を付与",
            "        text, plain, cuts = self.render_text(messages, tools, kwargs)\n"
            "        tail = self.dialect.nothink_lead + force if force and kwargs.get(\"enable_thinking\", True) is False else \"\"\n",
            "        text, plain, cuts = self.render_text(messages, tools, kwargs)\n"
            "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
            "        if force and not thinking:\n"
            "            tail = self.dialect.nothink_lead + force\n"
            "        else:\n"
            "            prefix = self._thinking_prefix_for(kwargs, text)\n"
            "            tail = prefix\n"
            "            self._applied_thinking_prefix.text = prefix\n",
        ),
        (
            "_prepare (ids 経路) で思考開始タグの直後に thinking_prefix を付与",
            (
                # Basalt v0.7.3 (encode_prompt 直接呼び出し)
                "        ids = self.encode_prompt(messages, tools, kwargs, spliced)\n"
                "        if force and kwargs.get(\"enable_thinking\", True) is False:\n"
                "            ids = ids + self.tok.encode(self.dialect.nothink_lead + force, parse_special=True)\n",
                # Basalt v0.10.0 (_prompt_ids 経由)
                "        ids = self._prompt_ids(messages, tools, kwargs, force, image_access, media)\n"
                "        return self._fit(ids, kwargs, max_new, force=force)\n",
            ),
            (
                "        ids = self.encode_prompt(messages, tools, kwargs, spliced)\n"
                "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
                "        if force and not thinking:\n"
                "            ids = ids + self.tok.encode(self.dialect.nothink_lead + force, parse_special=True)\n"
                "        elif thinking:\n"
                "            prefix = self._thinking_prefix_for(kwargs)\n"
                "            if prefix:\n"
                "                for _open_tag in (\"<think>\\n\", \"<think>\", \"<ernie:think>\\n\", \"<ernie:think>\"):\n"
                "                    open_ids = self.tok.encode(_open_tag, parse_special=True)\n"
                "                    if open_ids and ids[-len(open_ids):] == open_ids:\n"
                "                        ids = ids + self.tok.encode(prefix, parse_special=False)\n"
                "                        self._applied_thinking_prefix.text = prefix\n"
                "                        break\n",
                "        ids = self._prompt_ids(messages, tools, kwargs, force, image_access, media)\n"
                "        thinking = kwargs.get(\"enable_thinking\", True) is not False\n"
                "        if thinking:\n"
                "            prefix = self._thinking_prefix_for(kwargs)\n"
                "            if prefix:\n"
                "                for _open_tag in (\"<think>\\n\", \"<think>\", \"<ernie:think>\\n\", \"<ernie:think>\"):\n"
                "                    open_ids = self.tok.encode(_open_tag, parse_special=True)\n"
                "                    if open_ids and ids[-len(open_ids):] == open_ids:\n"
                "                        ids = ids + self.tok.encode(prefix, parse_special=False)\n"
                "                        self._applied_thinking_prefix.text = prefix\n"
                "                        break\n"
                "        return self._fit(ids, kwargs, max_new, force=force)\n",
            ),
        ),
    ],
    "serve/service.py": _COMMON_RUN_HUNKS,
}

# 後方互換エクスポート（既定は現行の分割構成）
PATCH_SPEC: dict[str, Hunks] = PATCH_SPEC_SPLIT


def select_spec(basalt_dir: Path) -> dict[str, Hunks]:
    """Basalt のディレクトリ構成から適用対象スペック（分割構成 / 旧構成）を選択する。"""
    if (basalt_dir / "data" / "flags.toml").is_file() and (basalt_dir / "serve" / "service_prompt.py").is_file():
        return PATCH_SPEC_SPLIT
    return PATCH_SPEC_LEGACY


def _normalize_nl(text: str) -> tuple[str, str]:
    eol = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), eol


def apply_to_dir(basalt_dir: Path, *, check_only: bool = False) -> tuple[bool, list[str]]:
    logs: list[str] = []
    planned: list[tuple[Path, str, str]] = []
    spec = select_spec(basalt_dir)

    for rel, hunks in spec.items():
        target_path = basalt_dir / rel
        if not target_path.is_file():
            logs.append(f"[エラー] ファイルが見つかりません: {target_path}")
            return False, logs

        raw = target_path.read_text(encoding="utf-8")
        content, eol = _normalize_nl(raw)
        file_changed = False

        for desc, old_spec, new_spec in hunks:
            candidates = (old_spec,) if isinstance(old_spec, str) else old_spec
            replacements = (new_spec,) * len(candidates) if isinstance(new_spec, str) else new_spec
            if any(rep in content for rep in replacements):
                logs.append(f"[済] {rel}: {desc}")
                continue
            matched = [(cand, rep) for cand, rep in zip(candidates, replacements) if content.count(cand) == 1]
            if len(matched) != 1:
                counts = [content.count(cand) for cand in candidates]
                logs.append(
                    f"[エラー] {rel}: '{desc}' の適用箇所を一意に特定できません (一致数={counts})。"
                    "Basalt のバージョン差異がある可能性があります。"
                )
                return False, logs
            content = content.replace(matched[0][0], matched[0][1], 1)
            file_changed = True
            logs.append(f"[適用予定] {rel}: {desc}" if check_only else f"[適用] {rel}: {desc}")

        if file_changed:
            planned.append((target_path, content, eol))

    if check_only:
        return True, logs

    for target_path, content, eol in planned:
        bak = target_path.with_suffix(target_path.suffix + ".bak")
        if not bak.exists():
            shutil.copy2(target_path, bak)
            logs.append(f"[バックアップ] {bak.name}")
        out = content.replace("\n", eol)
        with target_path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(out)

    return True, logs


def revert_dir(basalt_dir: Path) -> tuple[bool, list[str]]:
    logs: list[str] = []
    restored = 0
    spec = select_spec(basalt_dir)
    for rel in spec:
        target_path = basalt_dir / rel
        bak = target_path.with_suffix(target_path.suffix + ".bak")
        if bak.is_file():
            shutil.copy2(bak, target_path)
            bak.unlink()
            logs.append(f"[復元] {rel} ← {bak.name}")
            restored += 1
        else:
            logs.append(f"[スキップ] {rel}: バックアップ ({bak.name}) が見つかりません")
    if restored == 0:
        logs.append("[案内] 復元対象のバックアップはありませんでした。")
    return True, logs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Basalt へ --thinking-prefix パッチを適用・復元します。")
    ap.add_argument("--basalt-dir", required=True, help="Basalt の展開先ディレクトリ (serve/ を含むフォルダ)")
    ap.add_argument("--check", action="store_true", help="ファイルを変更せず適用可否のみ確認")
    ap.add_argument("--revert", action="store_true", help=".bak バックアップから元のファイルへ復元")
    args = ap.parse_args(argv)

    basalt_dir = Path(args.basalt_dir).expanduser().resolve()
    if not (basalt_dir / "serve").is_dir():
        print(f"[エラー] '{basalt_dir}' の直下に serve/ フォルダが見つかりません。", file=sys.stderr)
        return 1

    if args.revert:
        ok, logs = revert_dir(basalt_dir)
    else:
        ok, logs = apply_to_dir(basalt_dir, check_only=args.check)

    for line in logs:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
