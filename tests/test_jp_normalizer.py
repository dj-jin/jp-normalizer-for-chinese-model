import importlib.util
import json
import re
import sys
import types
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
HUGGING_OPEN_RE = re.compile(r"^[ \t]*\$\$[ \t]*(\S[^\n]*?)[ \t]*\r?$", re.MULTILINE)
HUGGING_CLOSE_RE = re.compile(r"^[ \t]*(\S[^\n]*?)\$\$[ \t]*\r?$", re.MULTILINE)
SINGLE_DOLLAR_RE = re.compile(r"(?<!\$)\$(?!\$)")


def load_plugin():
    pkg_name = "jp_normalizer_for_chinese_model"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(PLUGIN_DIR)]
    sys.modules[pkg_name] = pkg

    for sub in ("char_set", "detector"):
        spec = importlib.util.spec_from_file_location(f"{pkg_name}.{sub}", PLUGIN_DIR / f"{sub}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f"{pkg_name}.{sub}"] = mod
        spec.loader.exec_module(mod)

    spec = importlib.util.spec_from_file_location(pkg_name, PLUGIN_DIR / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = mod
    spec.loader.exec_module(mod)
    mod._load_words()
    return mod


class FakeDiffLLM:
    def __init__(self, fn):
        self._fn = fn

    def complete(self, messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        edits = self._fn(payload["text"], payload.get("hints", ""))
        return types.SimpleNamespace(text=json.dumps({"edits": edits}, ensure_ascii=False))


def make_ctx(fn):
    return types.SimpleNamespace(llm=FakeDiffLLM(fn))


def no_edits(text, hints=""):
    return []


def wrap_red(s: str) -> str:
    return "\u200b" + rf"$$\footnotesize\textcolor{{#ef4444}}{{\text{{{s}}}}}$$" + "\u200b"


def assert_math_safe(text: str):
    assert not SINGLE_DOLLAR_RE.search(text), f"Single dollar found: {text!r}"
    assert not HUGGING_OPEN_RE.search(text), f"Hugging open math matched: {text!r}"
    assert not HUGGING_CLOSE_RE.search(text), f"Hugging close math matched: {text!r}"


def assert_footer_clean(mod, footer: str):
    assert "\n" not in footer and "\r" not in footer, f"Footer contains newline: {footer!r}"
    assert footer.startswith("\u200b" + r"$$\scriptsize\textcolor{#888888}{\text{[日本語検査] ") and footer.endswith(
        r"}}$$" + "\u200b"
    ), f"Unexpected footer format: {footer!r}"
    assert "#ef4444" not in footer, f"Footer should not contain red highlight: {footer!r}"
    assert_math_safe(footer)
    det = mod.detector.detect(mod.protect(footer).masked)
    assert not any(x["severity"] == "suspected" for x in det["odd"]), f"Footer flagged as suspected: {det}"


def assert_details_footer(mod, footer: str, expected_summary_prefix: str | None = None):
    assert "\n\n" not in footer, f"Details footer must not contain blank lines: {footer!r}"
    assert footer.startswith("<details><summary><small>[日本語検査] ") and footer.endswith("</details>"), (
        f"Unexpected details footer format: {footer!r}"
    )
    assert "#ef4444" not in footer, f"Footer should not contain red highlight: {footer!r}"
    assert_math_safe(footer)
    m = re.match(r"^<details><summary><small>([^<]+)</small></summary>", footer)
    assert m is not None, f"Missing outer summary: {footer!r}"
    outer_summary = m.group(1)
    if expected_summary_prefix is not None:
        assert expected_summary_prefix in outer_summary, f"Expected {expected_summary_prefix!r} in {outer_summary!r}"
    det = mod.detector.detect(mod.protect(outer_summary).masked)
    assert not any(x["severity"] == "suspected" for x in det["odd"]), f"Outer summary flagged as suspected: {det}"
    assert outer_summary.count("<") == 0 and outer_summary.count(">") == 0
    opens = len(re.findall(r"<details(?:\s[^>]*)?>", footer))
    closes = len(re.findall(r"</details>", footer))
    assert opens == closes and opens >= 2, f"Unbalanced or non-nested details ({opens} vs {closes}): {footer!r}"
    return outer_summary


def main():
    mod = load_plugin()
    # Avoid writing audit logs inside the repository during unit test runs
    mod._audit = lambda event: None

    # Case 1: Spotless pass-through (1-shot full-text check returns edits=[], compact 1-line footer)
    res1 = mod.gate_text(make_ctx(no_edits), "これは自然な日本語のテストです。")
    assert res1 is not None
    body1, footer1 = res1.rsplit("\n\n", 1)
    assert body1 == "これは自然な日本語のテストです。"
    assert "置換:無し / 校閲:問題なし(" in footer1, footer1
    assert "外国語文字" not in footer1 and "要確認" not in footer1
    assert r"\textcolor" not in body1
    assert_footer_clean(mod, footer1)

    # Case 2: Deterministic replacement + LLM finds no further edits
    res2 = mod.gate_text(make_ctx(no_edits), "设置を確認してください。")
    assert res2 is not None
    body2, footer2 = res2.rsplit("\n\n", 1)
    assert body2 == "設定を確認してください。"
    outer2 = assert_details_footer(mod, footer2, "[日本語検査] 置換:1件 / 校閲:問題なし(")
    assert "设置" not in outer2
    assert "<summary><small>置換 (1件)</small></summary>" in footer2
    assert "<code>设置</code> → <code>設定</code> (1回)" in footer2
    assert "<summary><small>校閲 (問題なし・" in footer2
    assert "外国語文字" not in footer2 and "要確認" not in footer2

    # Case 3: Deterministic WORDS (程序->プログラム) + foreign char (这个) + curated false-friend (脚本) in hidden hints
    seen3 = []

    def fix3(t, h):
        seen3.append(h)
        return [{"before": "这个問題のプログラムと脚本", "after": "この問題のプログラムとスクリプト"}]

    res3 = mod.gate_text(make_ctx(fix3), "这个問題の程序と脚本を確認してください。")
    assert res3 is not None
    body3, footer3 = res3.rsplit("\n\n", 1)
    assert body3 == "この問題のプログラムとスクリプトを確認してください。", body3
    assert "脚本" in seen3[0], f"Curated word 脚本 should be passed in hidden hints: {seen3}"
    outer3 = assert_details_footer(mod, footer3)
    assert "置換:1件 / 校閲:1件修正(" in outer3, outer3
    assert "外国語文字" not in footer3 and "要確認" not in footer3
    assert "这" not in outer3 and "程序" not in outer3
    assert "<code>程序</code> → <code>プログラム</code> (1回)" in footer3
    assert "<summary><small>校閲 (1件修正・" in footer3

    # Case 4: Everyday Japanese words (更新/表示/理由/可能) -> NO hidden hint noise, 1-line clean footer when LLM returns edits=[]
    seen4 = []

    def check4(t, h):
        seen4.append(h)
        return []

    res4 = mod.gate_text(make_ctx(check4), "ファイルの内容を更新し、理由を表示することが可能です。")
    assert res4 is not None
    body4, footer4 = res4.rsplit("\n\n", 1)
    assert body4 == "ファイルの内容を更新し、理由を表示することが可能です。"
    assert seen4 == [""], f"Everyday Japanese words must NOT be sent as hints: {seen4!r}"
    assert "置換:無し / 校閲:問題なし(" in footer4, footer4
    assert "<details>" not in footer4 and "外国語文字" not in footer4 and "要確認" not in footer4
    assert_footer_clean(mod, footer4)

    # Case 5: Mixed language remains after edits -> fails twice -> only unconverted spans highlighted in red
    res5 = mod.gate_text(make_ctx(no_edits), "还是有问题です。")
    assert res5 is not None
    body5, footer5 = res5.rsplit("\n\n", 1)
    expected_body5 = f"{wrap_red('还')}是有{wrap_red('问题')}です。"
    assert body5 == expected_body5, f"got {body5!r}"
    assert_math_safe(body5)
    assert_details_footer(mod, footer5, "[日本語検査] 置換:無し / 校閲:失敗(2回)")
    assert "未変換の文字・語句が残存" in footer5

    # Case 6: Deterministic replacement + protected code block + remaining foreign chars
    src6 = "设置は还是有问题です。\n```py\n# 还是有问题\n```\n終わり。"
    res6 = mod.gate_text(make_ctx(no_edits), src6)
    assert res6 is not None
    body6, footer6 = res6.rsplit("\n\n", 1)
    expected_body6 = f"設定は{wrap_red('还')}是有{wrap_red('问题')}です。\n```py\n# 还是有问题\n```\n終わり。"
    assert body6 == expected_body6, f"got {body6!r}"
    assert_math_safe(body6)
    assert_details_footer(mod, footer6, "[日本語検査] 置換:1件 / 校閲:失敗(2回)")
    assert "<code>设置</code> → <code>設定</code> (1回)" in footer6

    # Case 7: Everyday Japanese word (更新) on LLM timeout twice -> NOT falsely highlighted in red
    def fail_llm(t, h=""):
        raise TimeoutError("timed out")

    res7 = mod.gate_text(make_ctx(fail_llm), "ファイルの内容を更新します。")
    assert res7 is not None
    body7, footer7 = res7.rsplit("\n\n", 1)
    assert body7 == "ファイルの内容を更新します。", f"Everyday word 更新 should not be highlighted red: {body7!r}"
    assert_details_footer(mod, footer7, "[日本語検査] 置換:無し / 校閲:失敗(2回)")
    assert "timed out" in footer7

    # Case 8: Deterministic replacement for 解释器 / 日志 / 内存 / 接口 / 字符串
    res8 = mod.gate_text(make_ctx(no_edits), "解释器の日志と内存と接口と字符串を確認します。")
    assert res8 is not None
    body8, footer8 = res8.rsplit("\n\n", 1)
    assert body8 == "インタープリターのログとメモリとインターフェースと文字列を確認します。", body8
    assert_details_footer(mod, footer8, "[日本語検査] 置換:5件 / 校閲:問題なし(")

    # Case 9: English mix (isolatedな) is visible & in hidden hints while inline code/compound identifiers remain protected
    seen9 = []

    def inspect9(text, hints):
        seen9.append((text, hints))
        return [{"before": "isolatedな仮想環境", "after": "独立した仮想環境"}]

    res9 = mod.gate_text(make_ctx(inspect9), "他の案件とisolatedな仮想環境で `isolated` や config.toml や file_pathな Pythonな venvを 使う。")
    assert res9 is not None
    body9, footer9 = res9.rsplit("\n\n", 1)
    assert body9 == "他の案件と独立した仮想環境で `isolated` や config.toml や file_pathな Pythonな venvを 使う。", body9
    assert len(seen9) == 1
    assert "isolatedな" in seen9[0][0] and "isolatedな" in seen9[0][1]
    assert "`isolated`" not in seen9[0][0], "inline code must be protected"
    assert "config.toml" not in seen9[0][0], "dotted identifier must be protected"
    assert "file_path" not in seen9[0][0], "snake_case identifier must be protected"
    assert_details_footer(mod, footer9, "校閲:1件修正(")

    # Case 10: Unnatural idioms (発番, 出力形, 返却形) are sent in hidden hints (while 更新 is NOT) & fixed via diff edits
    seen10 = []

    def fix10(t, h):
        seen10.append(h)
        return [
            {"before": "発番", "after": "バージョン番号"},
            {"before": "出力形", "after": "出力形式"},
            {"before": "返却形", "after": "返却形式"},
        ]

    res10 = mod.gate_text(make_ctx(fix10), "更新日時や発番を持たせ、出力形と返却形を揃える。")
    body10, footer10 = res10.rsplit("\n\n", 1)
    assert body10 == "更新日時やバージョン番号を持たせ、出力形式と返却形式を揃える。", body10
    assert "発番" in seen10[0] and "出力形" in seen10[0] and "返却形" in seen10[0]
    assert "更新" not in seen10[0], f"更新 should be filtered out of hints: {seen10[0]!r}"
    assert_details_footer(mod, footer10, "校閲:3件修正(")

    # Case 11: Highlight failure on curated idiom 出力形 does NOT highlight valid 出力形式 in same sentence
    res11 = mod.gate_text(make_ctx(fail_llm), "出力形は直すが出力形式は正しい。")
    body11, footer11 = res11.rsplit("\n\n", 1)
    expected_body11 = f"{wrap_red('出力形')}は直すが出力形式は正しい。"
    assert body11 == expected_body11, f"got {body11!r}"
    assert_math_safe(body11)
    assert_details_footer(mod, footer11, "[日本語検査] 置換:無し / 校閲:失敗(2回)")

    # Case 12: Strip echoed [日本語検査] lines (legacy KaTeX, <small>, and current 2-part footer)
    echoed_old = (
        "おはようございます！今日はどんなことをしましょうか？\n\n"
        r"$\scriptsize\textcolor{#888888}{\text{[日本語検査]}}" + "\n"
        r"\scriptsize\textcolor{#888888}{\text{置換:無し}}" + "\n"
        r"\scriptsize\textcolor{#888888}{\text{/ 外国語文字:無し}}" + "\n"
        r"\scriptsize\textcolor{#888888}{\text{/ 差し戻し:無し}}$"
    )
    res12a = mod.gate_text(make_ctx(no_edits), echoed_old)
    body12a, footer12a = res12a.rsplit("\n\n", 1)
    assert body12a == "おはようございます！今日はどんなことをしましょうか？", f"got {body12a!r}"
    assert res12a.count("[日本語検査]") == 1
    assert_footer_clean(mod, footer12a)

    echoed_small = "次のメッセージです。\n\n<small>[日本語検査] 置換:1件 / 校閲:問題なし(1秒)</small>"
    res12b = mod.gate_text(make_ctx(no_edits), echoed_small)
    body12b, footer12b = res12b.rsplit("\n\n", 1)
    assert body12b == "次のメッセージです。", f"got {body12b!r}"
    assert res12b.count("[日本語検査]") == 1
    assert_footer_clean(mod, footer12b)

    # Case 13: register(ctx) registers llm_request middleware and transform_llm_output(hold_stream=True)
    def no_llm(t, h=""):
        raise AssertionError("LLM should not be called")

    registered_hooks = []
    registered_sections = []
    registered_middlewares = []

    class FakePluginCtx:
        def __init__(self):
            self.llm = FakeDiffLLM(no_llm)

        def register_hook(self, name, cb, *, hold_stream=False):
            registered_hooks.append((name, cb, hold_stream))

        def register_system_prompt_section(self, section_id, content, *, position="after_memory", max_chars=2000):
            registered_sections.append((section_id, content, position, max_chars))

        def register_middleware(self, kind, cb):
            registered_middlewares.append((kind, cb))

    mod.register(FakePluginCtx())
    assert registered_sections == []
    by_name = {name: (cb, hold) for name, cb, hold in registered_hooks}
    assert "pre_llm_call" not in by_name
    assert "transform_llm_output" in by_name and by_name["transform_llm_output"][1] is True
    mw_cb = {kind: cb for kind, cb in registered_middlewares}["llm_request"]

    orig_req = {
        "model": "qwen38-fn",
        "messages": [
            {"role": "system", "content": "English system prompt"},
            {"role": "user", "content": "お願いします"},
            {"role": "assistant", "reasoning_content": "The user said please.", "content": "何をお手伝いしましょうか？"},
        ],
    }
    mw_res = mw_cb(request=orig_req)
    assert mw_res is not None and mw_res.get("source") == "jp-normalizer-for-chinese-model"
    assert mw_res["request"]["messages"][0]["content"] == mod._LANGUAGE_POLICY_HEAD + "\n\nEnglish system prompt"
    assert mw_res["request"]["messages"][2]["reasoning_content"] == "The user said please."
    assert mw_cb(request=mw_res["request"]) is None

    # Case 14: 1-shot full-text diff parameters (temperature=1.0, timeout=600.0) & fallback progress notifications
    class RecordingHandle:
        def __init__(self, msg_id, events):
            self.ok = True
            self.message_id = msg_id
            self._events = events

        def edit(self, text):
            self._events.append(("edit", self.message_id, text))
            return {"ok": True, "message_id": self.message_id, "edited": True}

    class RecordingDiffLLM:
        def __init__(self, fn, calls, payloads):
            self._fn = fn
            self._calls = calls
            self._payloads = payloads

        def complete(self, messages, **kwargs):
            self._calls.append(kwargs)
            payload = json.loads(messages[1]["content"])
            self._payloads.append(payload)
            edits = self._fn(payload["text"], payload.get("hints", ""))
            return types.SimpleNamespace(text=json.dumps({"edits": edits}, ensure_ascii=False))

    class ProgressCtx:
        def __init__(self, fn):
            self.events = []
            self.llm_calls = []
            self.llm_payloads = []
            self.llm = RecordingDiffLLM(fn, self.llm_calls, self.llm_payloads)

        def post_message(self, text):
            msg_id = f"mock-msg-{len(self.events) + 1}"
            self.events.append(("post", msg_id, text))
            return RecordingHandle(msg_id, self.events)

    clean_mid = "ここは全く問題ない中間の段落です。"
    long_mixed = ("これは問題ない文章です。" * 20) + "还是有问题です。\n\n" + clean_mid + "\n\n" + ("これも問題ない文章です。" * 20) + "这里也有问题です。"
    pctx_multi = ProgressCtx(lambda t, h: [
        {"before": "还是有问题です。", "after": "まだ課題が残っています。"},
        {"before": "这里也有问题です。", "after": "ここにも課題があります。"},
    ])
    res14 = mod.gate_text(pctx_multi, long_mixed, session_id="s-multi")
    assert res14 is not None
    body14, footer14 = res14.rsplit("\n\n", 1)
    assert clean_mid in body14 and "まだ課題が残っています。" in body14 and "ここにも課題があります。" in body14
    assert len(pctx_multi.llm_calls) == 1
    assert pctx_multi.llm_calls[0]["temperature"] == 1.0
    assert pctx_multi.llm_calls[0]["timeout"] == 600.0
    assert pctx_multi.llm_calls[0]["max_tokens"] is None
    assert pctx_multi.events[0][0] == "post" and "全文確認" in pctx_multi.events[0][2]
    assert pctx_multi.events[-1][0] == "edit" and "2箇所修正" in pctx_multi.events[-1][2]
    assert "<strong>箇所 1/2</strong>" in footer14 and "<strong>箇所 2/2</strong>" in footer14

    pctx_fail = ProgressCtx(fail_llm)
    res14_fail = mod.gate_text(pctx_fail, "还是有问题です。", session_id="s-fail")
    assert res14_fail is not None and wrap_red("还") in res14_fail
    assert any("日本語を全文校閲しています" in ev[2] and "(1回目" in ev[2] for ev in pctx_fail.events)
    assert any("日本語を再校閲しています" in ev[2] and "(2回目" in ev[2] for ev in pctx_fail.events)
    assert pctx_fail.events[-1][0] == "edit" and "日本語の校閲に失敗しました" in pctx_fail.events[-1][2]

    # Case 15: Live Desktop inline tool card ONLY (tool.start -> tool.progress -> tool.complete in 1 call)
    emitted = []
    orig_pub = mod._publish_session_event
    try:
        mod._publish_session_event = lambda sid, ev_type, payload: (emitted.append((sid, ev_type, payload)) or True)
        pctx_live = ProgressCtx(lambda t, h: [
            {"before": "还是有问题です。", "after": "まだ課題が残っています。"},
            {"before": "这里也有问题です。", "after": "ここにも課題があります。"},
        ])
        res15 = mod.gate_text(pctx_live, long_mixed, session_id="local-live-1")
        assert res15 is not None
        assert len(pctx_live.llm_calls) == 1
        assert pctx_live.events == []
        ev_types = [e[1] for e in emitted]
        assert ev_types[0] == "tool.start" and ev_types[-1] == "tool.complete", ev_types
        assert "tool.progress" in ev_types, ev_types
        assert emitted[0][2]["name"] == "日本語校閲"
        assert "全文校閲中 (1回目" in emitted[1][2]["message"]
        assert emitted[-2][1] == "tool.progress" and emitted[-2][2]["percent"] == 100
        assert emitted[-1][2]["is_error"] is False and "2箇所修正" in emitted[-1][2]["result"]
    finally:
        mod._publish_session_event = orig_pub

    # Case 16: Strip plugin markup (footers + nested red KaTeX highlights) from assistant history
    nested_katex = (
        "\u200b"
        r"$$\footnotesize\textcolor{#dc2626}{\text{システムの更新方法を確認し、出力形を整えました。まだ"
        + "\u200b"
        + r"$$\footnotesize\textcolor{#ef4444}{\text{问题}}$$"
        + "\u200b"
        r"が残っています。}}$$"
        + "\u200b\n\n"
        + "\u200b"
        + r"$$\scriptsize\textcolor{#888888}{\text{[日本語検査] 置換:無し / 校閲:失敗(2回)}}$$"
        + "\u200b"
    )
    code_keep = "```tex\n" + wrap_red("还") + "\n```"
    hist_markup_req = {
        "model": "qwen38-fn",
        "messages": [
            {"role": "system", "content": mod._LANGUAGE_POLICY_HEAD + "\n\nEnglish system"},
            {"role": "user", "content": "1回目"},
            {"role": "assistant", "reasoning_content": "日本語で考える。", "content": nested_katex + "\n\n" + code_keep},
            {"role": "user", "content": "続けて"},
        ],
    }
    res16_mw = mw_cb(request=hist_markup_req)
    assert res16_mw is not None
    m16 = res16_mw["request"]["messages"]
    assert m16[2]["reasoning_content"] == "日本語で考える。"
    assert m16[2]["content"] == "システムの更新方法を確認し、出力形を整えました。まだ问题が残っています。\n\n" + code_keep

    # Case 17: Both nested <details> sections (置換/校閲) + HTML/$ escaping + clean stripping while preserving user <details> & code fences
    user_details = "<details><summary>補足</summary>普通の説明です。</details>"
    code_details = "```html\n<details><summary><small>[日本語検査] 置換:1件 / 校閲:問題なし(0秒)</small></summary></details>\n```"
    src17 = f"{user_details}\n\n设置で $100 の <tag> と这个脚本を確認します。\n\n{code_details}"
    ctx17 = make_ctx(lambda t, h: [{"before": "$100 の <tag> と这个脚本", "after": "$100 の <tag> とこのスクリプト"}])
    res17 = mod.gate_text(ctx17, src17)
    assert res17 is not None
    body17, footer17 = res17.rsplit("\n\n", 1)
    assert body17 == f"{user_details}\n\n設定で $100 の <tag> とこのスクリプトを確認します。\n\n{code_details}", body17
    assert_details_footer(mod, footer17, "置換:1件 / 校閲:1件修正(")
    assert "<summary><small>置換 (1件)</small></summary>" in footer17
    assert "外国語文字" not in footer17 and "要確認" not in footer17
    assert "<summary><small>校閲 (1件修正・" in footer17
    assert "&#36;100" in footer17 and "&lt;tag&gt;" in footer17

    hist17_req = {
        "model": "qwen38-fn",
        "messages": [
            {"role": "system", "content": mod._LANGUAGE_POLICY_HEAD + "\n\nEnglish system"},
            {"role": "user", "content": "確認して"},
            {"role": "assistant", "content": res17},
            {"role": "user", "content": "次へ"},
        ],
    }
    res17_mw = mw_cb(request=hist17_req)
    assert res17_mw is not None
    stripped17 = res17_mw["request"]["messages"][2]["content"]
    assert stripped17 == body17
    assert mw_cb(request=res17_mw["request"]) is None

    # Case 18: Internal platforms (subagent / curator): deterministic WORDS replacement ONLY, ZERO LLM calls, NO footer
    assert mod.gate_text(make_ctx(no_llm), "これは自然な日本語のテストです。", platform="subagent") is None
    assert mod.gate_text(make_ctx(no_llm), "これは自然な日本語のテストです。", platform="curator") is None
    assert mod.gate_text(make_ctx(no_llm), "设置を確認してください。", platform="subagent") == "設定を確認してください。"
    assert mod.gate_text(make_ctx(no_llm), "ファイルの内容を更新し、isolatedな出力形を使う。", platform="subagent") is None
    assert mod.gate_text(make_ctx(no_llm), "还是有问题です。", platform="curator") is None
    assert mod.gate_text(make_ctx(no_llm), "设置は还是有问题です。", session_id="sub-1", platform="subagent") == "設定は还是有问题です。"
    transform_cb = by_name["transform_llm_output"][0]
    assert transform_cb(response_text="还是有问题です。", session_id="s-sub", platform="subagent") is None
    assert transform_cb(response_text="设置を確認してください。", session_id="s-sub", platform="curator") == "設定を確認してください。"

    # Case 19: Real-world prose English mix + Hangul + stray self-apology block deleted in 1 diff pass while code stays protected
    apology = "※作成中に気づいた点：本文中に誤って韓国語・英語の断片が混ざってしまいました。corrected 版は以下の通りです。"
    src19 = (
        "このご相談をなかったことにさせていただきたい와는少しも思ってございません。\n"
        "お budgets のご要望にお応えできるよう、お立場を悪くするsuchようなことがございませんよう、config.toml と `isolated` を維持します。\n\n"
        + apology
    )
    seen19 = []

    def fix19(text, hints):
        seen19.append(text)
        return [
            {"before": "させていただきたい와는少しも", "after": "させていただきたいとは少しも"},
            {"before": "お budgets のご要望", "after": "ご予算のご要望"},
            {"before": "悪くするsuchようなこと", "after": "悪くするようなこと"},
            {"before": apology, "after": ""},
        ]

    res19 = mod.gate_text(make_ctx(fix19), src19)
    assert res19 is not None
    body19, footer19 = res19.rsplit("\n\n", 1)
    expected_body19 = (
        "このご相談をなかったことにさせていただきたいとは少しも思ってございません。\n"
        "ご予算のご要望にお応えできるよう、お立場を悪くするようなことがございませんよう、config.toml と `isolated` を維持します。"
    )
    assert body19 == expected_body19, f"got:\n{body19!r}"
    assert len(seen19) == 1
    assert "budgets" in seen19[0] and "suchような" in seen19[0] and "corrected" in seen19[0]
    assert "config.toml" not in seen19[0] and "`isolated`" not in seen19[0]
    assert_details_footer(mod, footer19, "校閲:4件修正(")
    assert "<em>(削除)</em>" in footer19

    res12c = mod.gate_text(make_ctx(no_edits), "テストです。\n\n" + footer1)
    body12c, _ = res12c.rsplit("\n\n", 1)
    assert body12c == "テストです。"

    # Case 20: replace-words.json is loaded cleanly and supports custom entries via set_replacements
    json_map = json.loads((PLUGIN_DIR / "replace-words.json").read_text(encoding="utf-8"))
    assert isinstance(json_map, dict) and len(json_map) >= 59
    assert json_map["程序"] == "プログラム" and json_map["日志"] == "ログ"
    orig_reps = dict(mod.detector._REPLACEMENTS)
    try:
        mod.detector.set_replacements({**orig_reps, "风刺": "風刺"})
        res20 = mod.gate_text(make_ctx(no_llm), "この风刺はとても鋭い。", platform="subagent")
        assert res20 == "この風刺はとても鋭い。", res20
    finally:
        mod.detector.set_replacements(orig_reps)

    # Case 21: Background review / detached fork threads inheriting platform="desktop" emit NO progress card and NO LLM call
    import threading
    emitted21 = []
    orig_pub21 = mod._publish_session_event
    try:
        mod._publish_session_event = lambda sid, ev_type, payload: (emitted21.append((sid, ev_type, payload)) or True)
        bg_out = {}

        def _bg_worker():
            bg_out["clean"] = mod.gate_text(make_ctx(no_llm), "还是有问题です。", session_id="local-bg", platform="desktop")
            bg_out["dict"] = mod.gate_text(make_ctx(no_llm), "设置を確認しました。", session_id="local-bg", platform="desktop")

        th = threading.Thread(target=_bg_worker, name="bg-review")
        th.start()
        th.join(timeout=5)
        assert not th.is_alive()
        assert bg_out["clean"] is None, bg_out
        assert bg_out["dict"] == "設定を確認しました。", bg_out
        assert emitted21 == [], emitted21
        assert mod.gate_text(make_ctx(no_llm), "还是有问题です。", session_id="local-bg", platform="background_review") is None
        assert mod.gate_text(make_ctx(no_llm), "还是有问题です。", session_id="local-bg", platform="plugin_fork:demo") is None
        assert emitted21 == [], emitted21
    finally:
        mod._publish_session_event = orig_pub21

    # Case 22: _DIFF_EDITS_SCHEMA is strict and _correct_diff uses fast path when available and falls back cleanly otherwise
    assert mod._DIFF_EDITS_SCHEMA["required"] == ["edits"]
    assert mod._DIFF_EDITS_SCHEMA["additionalProperties"] is False
    item_schema = mod._DIFF_EDITS_SCHEMA["properties"]["edits"]["items"]
    assert item_schema["required"] == ["before", "after"] and item_schema["additionalProperties"] is False
    orig_fast = mod._call_diff_llm_fast
    try:
        mod._call_diff_llm_fast = lambda ctx, msgs, *, max_tokens, timeout: '{"edits":[{"before":"还是有问题","after":"まだ問題があります"}]}'
        res22 = mod.gate_text(make_ctx(no_llm), "还是有问题です。")
        assert res22 is not None and res22.startswith("まだ問題がありますです。\n\n"), res22
        mod._call_diff_llm_fast = lambda ctx, msgs, *, max_tokens, timeout: None
        res22_fb = mod.gate_text(make_ctx(lambda t, h: [{"before": "还是有问题", "after": "まだ課題があります"}]), "还是有问题です。")
        assert res22_fb is not None and res22_fb.startswith("まだ課題がありますです。\n\n"), res22_fb
    finally:
        mod._call_diff_llm_fast = orig_fast

    # Case 23: Partial edit match keeps matched edits and carries progress into attempt 2 to finish remaining items
    calls23 = []

    def partial_then_finish(text, hints):
        calls23.append(text)
        if len(calls23) == 1:
            return [
                {"before": "还是有问题です。", "after": "まだ問題があります。"},
                {"before": "存在しない誤抜粋", "after": "無視されるべき"},
            ]
        # Attempt 2 must receive the already-patched text from attempt 1!
        assert "まだ問題があります。" in text and "还是有问题" not in text, text
        return [{"before": "非常感谢します。", "after": "深く感謝します。"}]

    res23 = mod.gate_text(make_ctx(partial_then_finish), "还是有问题です。\n非常感谢します。")
    assert res23 is not None
    body23, footer23 = res23.rsplit("\n\n", 1)
    assert body23 == "まだ問題があります。\n深く感謝します。", body23
    assert len(calls23) == 2
    assert_details_footer(mod, footer23, "置換:無し / 校閲:2件修正(")
    assert "<strong>箇所 1/2</strong> (1回目・修正済)" in footer23
    assert "<strong>箇所 2/2</strong> (2回目・修正済)" in footer23

    # Case 24: Multi-pass cumulative loop continues up to 10 attempts while making progress (and stops after 2 no-progress failures)
    steps24 = [
        ("还是有问题", "まだ問題があります"),
        ("非常感谢", "深く感謝"),
        ("服务器", "サーバー"),
        ("数据库", "データベース"),
    ]
    seen24 = []

    def one_by_one(text, hints):
        idx = len(seen24)
        seen24.append(text)
        b, a = steps24[idx]
        return [{"before": b, "after": a}]

    src24 = "1. 还是有问题です。\n2. 非常感谢します。\n3. 服务器を確認。\n4. 数据库を更新。"
    res24 = mod.gate_text(make_ctx(one_by_one), src24)
    assert res24 is not None
    body24, footer24 = res24.rsplit("\n\n", 1)
    assert body24 == "1. まだ問題がありますです。\n2. 深く感謝します。\n3. サーバーを確認。\n4. データベースを更新。", body24
    assert len(seen24) == 4
    assert_details_footer(mod, footer24, "置換:無し / 校閲:4件修正(")
    assert "<strong>箇所 4/4</strong> (4回目・修正済)" in footer24
    assert mod._MAX_REVIEW_ATTEMPTS == 50
    many_recs = [{"part": i, "total": 35, "attempt": 1, "before": f"a{i}", "after": f"b{i}", "changed": True, "error": ""} for i in range(1, 36)]
    many_footer = mod._format_footer(0, llm_ran=True, chunks_reviewed=35, changed=True, elapsed_s=10, review_records=many_recs)
    assert "箇所 35/35" in many_footer and "ほか" not in many_footer

    # Case 25: max_tokens=None (follow server context), timeout=600.0, tick=5.0s, and _JsonEditStreamCounter handles chunked JSON & escapes
    assert mod._DIFF_MAX_TOKENS is None
    assert mod._DIFF_TIMEOUT_SECONDS == 600.0
    assert mod._PROGRESS_TICK_SECONDS == 5.0
    assert pctx_multi.llm_calls[0]["max_tokens"] is None
    counter = mod._JsonEditStreamCounter()
    sample_json = '{"edits":[{"before":"a { } \\"b\\"","after":"c"},{"before":"d","after":"e"},{"before":"f","after":""}]}'
    for ch in sample_json:
        counter.feed(ch)
    assert counter.completed_edits == 3, counter.completed_edits
    assert counter.chars == len(sample_json), counter.chars

    # Case 26: _ReviewProgress periodic ticker emits document-character percentage updates (0 -> 25 -> 75 -> 99 -> 100) and stops on finish()
    import time as _time
    emitted26 = []
    orig_pub26 = mod._publish_session_event
    try:
        mod._publish_session_event = lambda sid, etype, payload: (emitted26.append((sid, etype, dict(payload))) or True)
        prog26 = mod._ReviewProgress(make_ctx(no_llm), "local-prog-test", initial_targets=200, tick_seconds=0.03)
        prog26.report(title="日本語を全文校閲しています", chars=10000, attempt=1, started_at=_time.monotonic())
        prog26.on_stream_progress(50, 1200, char_pos=2500)
        _time.sleep(0.06)
        prog26.on_stream_progress(150, 3600, char_pos=7500)
        _time.sleep(0.06)
        prog26.on_stream_progress(200, 4800, char_pos=10000)
        _time.sleep(0.06)
        prog26.finish("日本語の校閲が完了しました · 200箇所修正(1秒)", failed=False)
        count_after_finish = len(emitted26)
        _time.sleep(0.08)
        assert len(emitted26) == count_after_finish, "Ticker emitted after finish()!"
        percents = [p["percent"] for _, et, p in emitted26 if et == "tool.progress"]
        msgs26 = [p["message"] for _, et, p in emitted26 if et == "tool.progress"]
        assert percents[0] == 0, percents
        assert any(pct == 25 for pct in percents), percents
        assert any(pct == 75 for pct in percents), percents
        assert any(pct == 99 for pct in percents), percents
        assert percents[-1] == 100, percents
        assert any("2,500/10,000文字" in m for m in msgs26), msgs26
        assert emitted26[-1][1] == "tool.complete", emitted26[-1]
        # Also verify missed_followup=True vs False phase labels
        emitted26b = []
        mod._publish_session_event = lambda sid, etype, payload: (emitted26b.append((sid, etype, dict(payload))) or True)
        prog_m = mod._ReviewProgress(make_ctx(no_llm), "local-prog-miss", initial_targets=10, tick_seconds=5.0)
        prog_m.set_remaining_targets(2)
        prog_m.report(title="修正漏れを修正しています", chars=1000, attempt=2, started_at=_time.monotonic(), missed_followup=True)
        prog_m.report(title="日本語を再校閲しています", chars=1000, attempt=3, started_at=_time.monotonic(), missed_followup=False)
        prog_m.finish("完了", failed=False)
        prog_msgs = [p["message"] for _, et, p in emitted26b if et == "tool.progress"]
        assert any("修正漏れを修正中 (残り2件" in m for m in prog_msgs), prog_msgs
        assert any("再校閲中 (3回目" in m for m in prog_msgs), prog_msgs
    finally:
        mod._publish_session_event = orig_pub26

    # Case 27: Full-text diff mode sends unannotated text (no pointer tags) with raised JSON limit & timeout, and tracks last_before
    seen_payloads27 = []
    orig_fast27 = mod._call_diff_llm_fast
    try:
        def _capture_fast27(ctx, msgs, *, max_tokens, timeout, on_stream_progress=None, source_text=""):
            seen_payloads27.append((msgs, max_tokens, timeout, source_text))
            return '{"edits":[{"before":"安全漏洞の観点","after":"セキュリティ脆弱性の観点"},{"before":"isolatedなへの対策","after":"独立した設定への対策"}]}'

        mod._call_diff_llm_fast = _capture_fast27
        src27 = "001. 点検では、安全漏洞の観点。002. isolatedなへの対策。"
        res27 = mod.gate_text(make_ctx(no_llm), src27)
        assert res27 is not None and res27.startswith("001. 点検では、セキュリティ脆弱性の観点。002. 独立した設定への対策。\n\n"), res27
        assert len(seen_payloads27) == 1
        msgs27, mt27, to27, st27 = seen_payloads27[0]
        assert mt27 is None and to27 == 600.0
        assert "《#" not in msgs27[1]["content"] and st27 == src27
        assert not hasattr(mod, "_extract_pointer_spans")
        counter27 = mod._JsonEditStreamCounter()
        counter27.feed('{"edits":[{"before":"安全漏洞の観点","after":"セキュリティ脆弱性の観点"}]}')
        assert counter27.completed_edits == 1 and counter27.last_before == "安全漏洞の観点", counter27.last_before
    finally:
        mod._call_diff_llm_fast = orig_fast27

    # Case 28: _apply_diff_edits bulk-replaces phrases >= 4 chars (non-empty) and keeps single-replace for < 4 chars or deletions
    src28 = "1. 安全漏洞の観点を確認。発番も確認。\n2. 安全漏洞の観点を再確認。発番も再確認。\n※メモ\n※メモ"
    patched28, applied28 = mod._apply_diff_edits(
        src28,
        [
            ("安全漏洞の観点", "セキュリティ脆弱性の観点"),
            ("発番", "バージョン番号"),
            ("※メモ", ""),
        ],
    )
    assert patched28.count("セキュリティ脆弱性の観点") == 2, patched28
    assert patched28.count("バージョン番号") == 1 and patched28.count("発番") == 1, patched28
    assert patched28.count("※メモ") == 1, patched28
    assert len(applied28) == 4, applied28

    # Case 29: Pass 2 (missed_followup) sends only local excerpt (±1 context line) instead of full document
    lines29 = [f"{i:02d}. これは問題のない自然な日本語の検証レポート行です。" for i in range(1, 21)]
    lines29[0] = "01. 还是有问题の観点を確認しました。"
    lines29[18] = "19. 响应时间の懸念を確認しました。"
    src29 = "\n".join(lines29)
    seen29 = []

    def pass1_then_local_pass2(text, hints):
        seen29.append(text)
        if len(seen29) == 1:
            return [{"before": "还是有问题の観点", "after": "残存課題の観点"}]
        return [{"before": "响应时间の懸念", "after": "応答時間の懸念"}]

    res29 = mod.gate_text(make_ctx(pass1_then_local_pass2), src29)
    assert res29 is not None
    body29, footer29 = res29.rsplit("\n\n", 1)
    assert "01. 残存課題の観点を確認しました。" in body29
    assert "19. 応答時間の懸念を確認しました。" in body29
    assert len(seen29) == 2
    assert len(seen29[1]) < len(seen29[0]) * 0.4, f"Pass 2 should send local excerpt, got {len(seen29[1])} vs {len(seen29[0])}"
    assert "18. " in seen29[1] and "19. " in seen29[1] and "20. " in seen29[1] and "05. " not in seen29[1], seen29[1]
    assert_details_footer(mod, footer29, "校閲:2件修正(")

    # Case 30: _call_diff_llm_fast sends max_tokens=0 (safe on Basalt v0.6.2/v0.7.0 even without fit-max-tokens) and falls back cleanly
    class PluginLlm:
        _sync_caller = None

    seen_ebs30 = []
    orig_agent_mod = sys.modules.get("agent")
    orig_aux_mod = sys.modules.get("agent.auxiliary_client")
    orig_pllm_mod = sys.modules.get("agent.plugin_llm")
    try:
        fake_agent = types.ModuleType("agent")
        fake_aux = types.ModuleType("agent.auxiliary_client")
        fake_pllm = types.ModuleType("agent.plugin_llm")
        fake_aux._read_main_provider = lambda: "custom"

        def _fake_call_llm(**kwargs):
            eb = kwargs.get("extra_body") or {}
            seen_ebs30.append(dict(eb))
            if eb.get("max_tokens") == 0 and len(seen_ebs30) == 1:
                raise RuntimeError("server rejected max_tokens=0")
            return iter([{"choices": [{"delta": {"content": '{"edits":[]}'}}]}])

        fake_aux.call_llm = _fake_call_llm
        fake_pllm._extract_text = lambda r: r
        sys.modules["agent"] = fake_agent
        sys.modules["agent.auxiliary_client"] = fake_aux
        sys.modules["agent.plugin_llm"] = fake_pllm
        out30 = mod._call_diff_llm_fast(
            types.SimpleNamespace(llm=PluginLlm()),
            [{"role": "user", "content": "{}"}],
            max_tokens=mod._DIFF_MAX_TOKENS,
            timeout=mod._DIFF_TIMEOUT_SECONDS,
        )
        assert out30 == '{"edits":[]}', out30
        assert len(seen_ebs30) == 2
        assert seen_ebs30[0].get("max_tokens") == 0, seen_ebs30[0]
        assert "max_tokens" not in seen_ebs30[1], seen_ebs30[1]
    finally:
        for k, v in (("agent", orig_agent_mod), ("agent.auxiliary_client", orig_aux_mod), ("agent.plugin_llm", orig_pllm_mod)):
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    # Case 31: _apply_diff_edits blocks edits that break balanced Markdown **bold** pairs while allowing valid fixes
    src31 = (
        "複数のリクエストを効かにさばく方式です。\n"
        "- **静的**: **全リクエストが終わるまで**次のバッチを開始できない。途中で生成が終わりたリクエストがある。"
    )
    patched31, applied31 = mod._apply_diff_edits(
        src31,
        [
            ("リクエストを効かにさばく", "リクエストを効率的にさばく"),
            ("終わるまで**次のバッチを開始できない", "終わるまで次のバッチを開始できない"),
            ("生成が終わりたリクエスト", "生成が終わったリクエスト"),
        ],
    )
    assert "効率的にさばく" in patched31, patched31
    assert "生成が終わったリクエスト" in patched31, patched31
    assert "**全リクエストが終わるまで**次のバッチを開始できない" in patched31, patched31
    assert len(applied31) == 2, applied31
    # Standalone edit that would break balanced bold is skipped cleanly without raising ValueError
    patched31_only, applied31_only = mod._apply_diff_edits(
        "**全リクエストが終わるまで**次のバッチを開始できない。",
        [("終わるまで**次のバッチ", "終わるまで次のバッチ")],
    )
    assert patched31_only == "**全リクエストが終わるまで**次のバッチを開始できない。" and applied31_only == []
    # Fixing an ALREADY broken odd ** count (odd -> even) is still allowed
    patched31_fix, applied31_fix = mod._apply_diff_edits(
        "**全リクエストが終わるまで次のバッチを開始できない。",
        [("**全リクエストが終わるまで", "**全リクエストが終わるまで**")],
    )
    assert patched31_fix == "**全リクエストが終わるまで**次のバッチを開始できない。" and len(applied31_fix) == 1

    # Case 32: _apply_diff_edits protects full Markdown structure (~~strike~~, table |, links ](, headings/lists)
    md32 = (
        "## 静态の見出し\n"
        "| 項目 | 静态バッチング |\n"
        "- ~~古い記述~~ を確認\n"
        "[公式リンク](__JP_KEEP_0__)\n"
    )
    patched32, applied32 = mod._apply_diff_edits(
        md32,
        [
            ("## 静态の見出し", "静的な見出し"),           # blocked: strips heading ##
            ("静态バッチング |", "静的バッチング"),         # blocked: drops table |
            ("古い記述~~ を確認", "古い記述を確認"),        # blocked: breaks ~~ pair
            ("公式リンク](__JP_KEEP_0__)", "公式リンク"),  # blocked: drops ](
            ("静态バッチング", "静的バッチング"),           # allowed: preserves table |
        ],
    )
    assert "## 静态の見出し" in patched32, patched32
    assert "| 項目 | 静的バッチング |" in patched32, patched32
    assert "- ~~古い記述~~ を確認" in patched32, patched32
    assert "[公式リンク](__JP_KEEP_0__)" in patched32, patched32
    assert len(applied32) == 1, applied32

    # Case 33: 請求数 -> リクエスト数 deterministic replacement, 請求 in MAP hints (with 請求書 excluded)
    res33_det = mod.gate_text(make_ctx(no_edits), "バッチ内の請求数を見ます。")
    assert res33_det is not None and res33_det.startswith("バッチ内のリクエスト数を見ます。\n\n"), res33_det
    seen33 = []
    res33_hint = mod.gate_text(make_ctx(lambda t, h: (seen33.append(h) or [{"before": "API請求を送ります", "after": "APIリクエストを送ります"}])), "API請求を送ります。")
    assert res33_hint is not None and res33_hint.startswith("APIリクエストを送ります。\n\n"), res33_hint
    assert "請求 → リクエスト" in seen33[0], seen33
    seen33_inv = []
    res33_inv = mod.gate_text(make_ctx(lambda t, h: (seen33_inv.append(h) or [])), "請求書を発行しました。")
    assert res33_inv is not None and res33_inv.startswith("請求書を発行しました。\n\n"), res33_inv
    assert seen33_inv == [""], f"請求書 should NOT trigger 請求 hint: {seen33_inv}"
    assert mod._highlight_unconverted("請求書を発行しました。") == "請求書を発行しました。"

    print("ALL 33 TESTS PASSED")


if __name__ == "__main__":
    main()
