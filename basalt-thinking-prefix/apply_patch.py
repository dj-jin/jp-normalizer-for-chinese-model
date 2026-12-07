"""Basalt (v0.6.2 / v0.7.0 / v0.7.1 確認済み) へ `--thinking-prefix` / `thinking-prefix` を追加するパッチ適用ツール。

使い方:
  適用:     python apply_patch.py --basalt-dir "C:\\Basalt\\basalt-v0.7.1-windows-x64"
  確認のみ: python apply_patch.py --basalt-dir "C:\\Basalt\\basalt-v0.7.1-windows-x64" --check
  元に戻す: python apply_patch.py --basalt-dir "C:\\Basalt\\basalt-v0.7.1-windows-x64" --revert

特徴:
- Python 標準ライブラリのみで動作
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

PATCH_SPEC: dict[str, Hunks] = {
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
            '                    help="text appended right after an open <think>\\\\n to seed thinking language/opening (empty = off)")\n',
        ),
    ],
    "serve/frontend.py": [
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
    ],
    "serve/server.py": [
        (
            "Service 初期化時に thinking_prefix を引き継ぐ",
            "    svc.thinking_loop_tokens = a.thinking_loop_tokens\n",
            "    svc.thinking_loop_tokens = a.thinking_loop_tokens\n"
            "    svc.thinking_prefix = a.thinking_prefix or \"\"\n",
        ),
    ],
    "serve/service.py": [
        (
            "Service.__init__ に thinking_prefix と thread-local 状態を追加",
            "        self.thinking_loop_tokens = 256                  # one token repeated this often in the thinking ends it (0: off)\n",
            "        self.thinking_loop_tokens = 256                  # one token repeated this often in the thinking ends it (0: off)\n"
            "        self.thinking_prefix: str = \"\"                   # text appended right after <think>\\n when thinking is on (empty: off)\n"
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
            "        \"\"\"Thinking prefix to append after an open <think>\\n, or '' when disabled or inapplicable.\"\"\"\n"
            "        if kwargs.get(\"enable_thinking\", True) is False:\n"
            "            return \"\"\n"
            "        prefix = kwargs.get(\"thinking_prefix\") if \"thinking_prefix\" in kwargs else self.thinking_prefix\n"
            "        if not prefix:\n"
            "            return \"\"\n"
            "        if prompt is not None and not prompt.endswith(\"<think>\\n\"):\n"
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
            "_prepare_text で <think>\\n の直後に thinking_prefix を付与",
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
            "_prepare (ids 経路) で <think>\\n の直後に thinking_prefix を付与",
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
            "                open_ids = self.tok.encode(\"<think>\\n\", parse_special=True)\n"
            "                if open_ids and ids[-len(open_ids):] == open_ids:\n"
            "                    ids = ids + self.tok.encode(prefix, parse_special=False)\n"
            "                    self._applied_thinking_prefix.text = prefix\n",
        ),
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
    ],
}


def _normalize_nl(text: str) -> tuple[str, str]:
    eol = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), eol


def apply_to_dir(basalt_dir: Path, *, check_only: bool = False) -> tuple[bool, list[str]]:
    logs: list[str] = []
    planned: list[tuple[Path, str, str]] = []

    for rel, hunks in PATCH_SPEC.items():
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
    for rel in PATCH_SPEC:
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
