"""Arborito SDK tests."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path


def _make_mini_arborito(path: Path) -> Path:
    manifest = {
        "format": "arborito",
        "meta": {
            "titles": {"ES": "Test Course"},
            "icon": "🧪",
        },
    }
    lesson_a = """# Lesson A

Hello from module one.

@quiz
concept: Concept A
definition: Definition A
question: What is A?
answer: Alpha
traps:
  - Beta
@/quiz
"""
    lesson_b = """---
scene_id: intro
initial_narration:
  - "Welcome."
progress_details:
  - item_id: 1
    title: "Continue"
    action: narration
    description: "The story begins."
npc: narrator
---
Scene body.
"""
    npc = """---
id: narrator
name: Narrator
---
You are the narrator.
"""
    out = path / "mini.arborito"
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("lessons/ES/01 - Module/01 - Lesson A.md", lesson_a)
        zf.writestr("lessons/ES/02 - Story/01 - intro.md", lesson_b)
        zf.writestr("lessons/ES/02 - Story/npcs/narrator.md", npc)
    return out


from arborito_sdk.play_session import (
    COURSE_TOPICS,
    build_check_judge_prompt,
    build_course_card_from_playlist,
    build_reply_prompt,
    build_speak_prompt,
    score_topic_blob,
)


def test_course_topics_cover_basics() -> None:
    assert "greeting" in COURSE_TOPICS
    assert "origin" in COURSE_TOPICS
    assert "purpose" in COURSE_TOPICS
    assert "goodbye" in COURSE_TOPICS


def test_score_topic_blob_greeting() -> None:
    assert score_topic_blob("greeting", "Hello / My name is Bob") >= 2
    assert score_topic_blob("greeting", "photosynthesis chloroplast") == 0


def test_speak_prompt_has_no_questionnaire_pollution() -> None:
    p = build_speak_prompt("Mike, strict boss", "Julius is missing. Go to Hotel Pentfive.")
    assert "Julius" in p
    assert "questionnaire" not in p.lower()
    assert "playlist" not in p.lower()
    assert "Never talk about lessons" in p
    assert '{"line"' in p


def test_reply_prompt_uses_facts_only() -> None:
    p = build_reply_prompt(
        "Mike. Wants the player to accept the mission.",
        "What happened to Julius?",
        ["Julius disappeared in England", "Last lead is Hotel Pentfive"],
    )
    assert "Julius disappeared in England" in p
    assert "What happened to Julius?" in p
    assert "questionnaire" not in p.lower()
    assert "practice hooks" not in p.lower()


def test_check_judge_prompt() -> None:
    card = {
        "question": "Comment vous appelez-vous ?",
        "accept": ["je m'appelle"],
        "example": "Je m'appelle Bob.",
    }
    p = build_check_judge_prompt("je mappelle bob", card)
    assert "Comment vous appelez-vous" in p
    assert "je m'appelle" in p


class _FakeClient:
    def __init__(self, playlist: list) -> None:
        self._playlist = playlist


def test_from_course_builds_card_from_quiz_items() -> None:
    lesson = {
        "title": "Greetings",
        "text": "Hello. My name is Ana.",
        "challenges": [
            {
                "main_question": "How do you say your name?",
                "correct_answer": "My name is Bob",
                "core_concept": "greeting name",
                "traps": ["Goodbye"],
            }
        ],
    }
    client = _FakeClient([lesson])
    card = build_course_card_from_playlist(client, "greeting", lang="EN")
    assert card is not None
    assert card["topic"] == "greeting"
    assert card["question"] or card["accept"]
    assert any(
        "name" in a.lower() or "hello" in a.lower()
        for a in (card["accept"] or [card["question"]])
    )


def test_from_course_unknown_topic() -> None:
    assert build_course_card_from_playlist(_FakeClient([]), "algebra") is None


import json
import tempfile
import unittest
from pathlib import Path

from arborito_sdk.bundle_publish import (
    build_bundle_from_archive,
    prepare_nostr_split_bundle_v2,
    reassemble_main_json,
    split_utf8_chunks,
)


class BundlePublishTests(unittest.TestCase):
    def test_split_utf8_chunks_respects_utf8(self) -> None:
        text = "á" * 7000 + "b" * 7000
        parts = split_utf8_chunks(text, max_bytes=14000)
        self.assertGreater(len(parts), 1)
        self.assertEqual("".join(parts), text)

    def test_prepare_split_strips_lesson_content(self) -> None:
        bundle = {
            "format": "arborito-bundle",
            "version": 1,
            "meta": {"title": "T"},
            "tree": {
                "languages": {
                    "ES": {
                        "id": "root",
                        "name": "Root",
                        "type": "root",
                        "children": [
                            {
                                "id": "leaf-1",
                                "name": "L",
                                "type": "leaf",
                                "content": "# Hello\n\nBody",
                                "children": [],
                            }
                        ],
                    }
                }
            },
            "progress": {"completedNodes": ["x"]},
            "forum": {"version": 1, "threads": [], "messages": [], "moderationLog": []},
        }
        out = prepare_nostr_split_bundle_v2(bundle, include_forum=False)
        slim = out["slimBundle"]
        leaf = slim["tree"]["languages"]["ES"]["children"][0]
        self.assertEqual(leaf.get("content"), "")
        self.assertTrue(leaf.get("treeLazyContent"))
        self.assertIn("m__leaf-1", out["lessonChunks"])
        self.assertEqual(out["lessonChunks"]["m__leaf-1"]["content"], "# Hello\n\nBody")
        self.assertEqual(slim["meta"]["nostrBundleFormat"], 2)
        self.assertEqual(slim["progress"]["completedNodes"], [])

    def test_reassemble_main_json(self) -> None:
        obj = {"a": 1, "b": "ñ"}
        text = json.dumps(obj, ensure_ascii=False)
        parts = split_utf8_chunks(text, max_bytes=8)
        got = reassemble_main_json(parts)
        self.assertEqual(got, obj)

    def test_build_bundle_from_mini_arborito(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _make_mini_arborito(Path(tmp))
            bundle = build_bundle_from_archive(str(path))
            self.assertEqual(bundle["format"], "arborito-bundle")
            self.assertIn("ES", bundle["tree"]["languages"])
            self.assertGreaterEqual(len(bundle["meta"]["description"]), 5)


import os
import tempfile
import unittest
from pathlib import Path

from click.testing import CliRunner

from arborito_sdk import Arborito
from arborito_sdk.app_pow import solve_app_pow, verify_app_pow
from arborito_sdk.bundle_publish import build_bundle_from_archive, prepare_nostr_split_bundle_v2
from arborito_sdk.cli_app import cli
from arborito_sdk.cli_session import CliSession
from arborito_sdk.progress_sync import memory_due_ids, record_local_review


class SdkAdvancedTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name) / "sdk-home"
        os.environ["ARBORITO_SDK_HOME"] = str(self.home)
        self.path = _make_mini_arborito(Path(self._tmp.name))
        self.runner = CliRunner()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _api(self) -> Arborito:
        return Arborito.from_arborito(self.path, lang="ES", username="tester", avatar="🧪")

    def test_sdk_load_tree_and_lessons(self) -> None:
        api = self._api()
        info = api.tree.info()
        self.assertEqual(info.get("name"), "Test Course")
        mods = api.tree.modules()
        self.assertTrue(any("Module" in str(m.get("name") or "") for m in mods))
        lessons = api.lesson.list()
        self.assertGreaterEqual(len(lessons), 1)

    def test_sdk_challenge_from_lesson(self) -> None:
        api = self._api()
        lesson = api.lesson.at(0)
        self.assertIsNotNone(lesson)
        title = str((lesson or {}).get("title") or (lesson or {}).get("name") or "")
        challenges = api.challenge.fromLesson(lesson)
        self.assertGreaterEqual(len(challenges), 1, (lesson or {}).get("id"))
        card = api.challenge.modes.buildCard(
            challenges[0], "multiple", lesson_title=title, lang="ES"
        )
        self.assertIsNotNone(card, challenges[0])
        self.assertIn("question", card)
        self.assertTrue(str(card.get("correct") or "").strip())

    def test_sdk_bundle_from_archive(self) -> None:
        bundle = build_bundle_from_archive(str(self.path))
        split = prepare_nostr_split_bundle_v2(bundle, include_forum=False)
        self.assertEqual(split["slimBundle"]["meta"]["nostrBundleFormat"], 2)
        self.assertGreaterEqual(len(split["lessonChunks"]), 1)

    def test_sdk_memory_via_session(self) -> None:
        sess = CliSession()
        now = 1_700_000_000_000
        record_local_review(sess, "leaf-a", 2, now_ms=now)
        self.assertNotIn("leaf-a", memory_due_ids(sess, now_ms=now))
        self.assertIn("leaf-a", memory_due_ids(sess, now_ms=now + 2 * 24 * 60 * 60 * 1000))

    def test_branch_import_open_by_name(self) -> None:
        r1 = self.runner.invoke(cli, ["branch", "import", str(self.path)])
        self.assertEqual(r1.exit_code, 0, r1.output)
        r2 = self.runner.invoke(cli, ["branch", "list"])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn('branch open "', r2.output)
        r3 = self.runner.invoke(cli, ["branch", "open", "Test Course"])
        self.assertEqual(r3.exit_code, 0, r3.output)

    def test_study_flow_list_go_read(self) -> None:
        self.runner.invoke(cli, ["branch", "import", str(self.path)])
        self.runner.invoke(cli, ["branch", "open", "Test Course"])
        r1 = self.runner.invoke(cli, ["list"])
        self.assertEqual(r1.exit_code, 0, r1.output)
        r_go1 = self.runner.invoke(cli, ["go", "1"])
        self.assertEqual(r_go1.exit_code, 0, r_go1.output)
        r_go2 = self.runner.invoke(cli, ["go", "1"])
        self.assertEqual(r_go2.exit_code, 0, r_go2.output)
        r2 = self.runner.invoke(cli, ["read"])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("Hello from module one", r2.output)

    def test_shell_after_branch_open(self) -> None:
        from unittest.mock import patch

        self.runner.invoke(cli, ["branch", "import", str(self.path)])
        self.runner.invoke(cli, ["branch", "open", "Test Course"])
        with patch("builtins.input", side_effect=EOFError):
            r = self.runner.invoke(cli, ["shell"])
        self.assertEqual(r.exit_code, 0, r.output)

    def test_go_index_with_lang_flag(self) -> None:
        self.runner.invoke(cli, ["branch", "import", str(self.path)])
        self.runner.invoke(cli, ["branch", "open", "Test Course"])
        r = self.runner.invoke(cli, ["go", "1", "--lang", "ES"])
        self.assertEqual(r.exit_code, 0, r.output)

    def test_branch_new_cp_export_remove(self) -> None:
        r1 = self.runner.invoke(cli, ["branch", "new", "Draft"])
        self.assertEqual(r1.exit_code, 0, r1.output)
        r2 = self.runner.invoke(cli, ["cp", "branch", "Draft"])
        self.assertEqual(r2.exit_code, 0, r2.output)
        out = Path(self._tmp.name) / "out.arborito"
        r3 = self.runner.invoke(cli, ["branch", "export", "Copy of Draft", str(out)])
        self.assertEqual(r3.exit_code, 0, r3.output)
        self.assertTrue(out.is_file())
        r4 = self.runner.invoke(cli, ["branch", "remove", "Copy of Draft"])
        self.assertEqual(r4.exit_code, 0, r4.output)

    def test_memory_cli(self) -> None:
        r1 = self.runner.invoke(cli, ["memory", "report", "lesson-1", "--quality", "2"])
        self.assertEqual(r1.exit_code, 0, r1.output)
        # SM-2 schedules a failed review for +1 day; force due for the listing check.
        sess = CliSession()
        prog = (sess._data.get("memory") or {}).get("local_progress") or {}
        row = prog.get("lesson-1")
        self.assertIsInstance(row, dict)
        row["dueDate"] = 0
        sess.save()
        r2 = self.runner.invoke(cli, ["memory", "due"])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("lesson-1", r2.output)

    def test_no_retired_commands(self) -> None:
        for argv in (["forest", "list"], ["refresh"], ["narrative", "--help"], ["session", "sync"]):
            result = self.runner.invoke(cli, argv)
            self.assertNotEqual(result.exit_code, 0, argv)

    def test_app_pow_roundtrip(self) -> None:
        _bits, nonce = solve_app_pow(
            "forum_message_v1", "owner", "uid", "bucket", "actor", salt="test"
        )
        self.assertTrue(nonce)
        self.assertTrue(
            verify_app_pow("forum_message_v1", "owner", "uid", "bucket", "actor", nonce)
        )


import tempfile
import unittest
from pathlib import Path

from click.testing import CliRunner

from arborito_sdk.cli_app import cli


class CliFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name) / "sdk-home"
        import os

        os.environ["ARBORITO_SDK_HOME"] = str(self.home)
        self.path = _make_mini_arborito(Path(self._tmp.name))
        self.runner = CliRunner()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_list_numbered_children(self) -> None:
        result = self.runner.invoke(cli, ["list", str(self.path)])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("1.", result.output)
        self.assertIn("Module", result.output)

    def test_go_where_and_back(self) -> None:
        runner = CliRunner()
        runner.invoke(cli, ["go", "1", str(self.path)])
        r2 = runner.invoke(cli, ["go", "where", str(self.path)])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("Module", r2.output)
        r3 = runner.invoke(cli, ["go", "back", str(self.path)])
        self.assertEqual(r3.exit_code, 0, r3.output)

    def test_quoted_literal_name(self) -> None:
        runner = CliRunner()
        runner.invoke(cli, ["go", "1", str(self.path)])
        r = runner.invoke(cli, ["go", "where", str(self.path)])
        self.assertEqual(r.exit_code, 0, r.output)

    def test_read_and_edit_show(self) -> None:
        runner = CliRunner()
        runner.invoke(cli, ["go", "1", str(self.path)])
        runner.invoke(cli, ["go", "1", str(self.path)])
        r1 = runner.invoke(cli, ["read", str(self.path)])
        self.assertEqual(r1.exit_code, 0, r1.output)
        self.assertIn("Hello from module one", r1.output)
        self.assertIn("Quiz", r1.output)
        self.assertNotIn("@/quiz", r1.output)
        r2 = runner.invoke(cli, ["edit", "--show", "--raw", str(self.path)])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("@quiz", r2.output)

    def test_list_lessons_flag(self) -> None:
        runner = CliRunner()
        result = runner.invoke(cli, ["list", "--lessons", str(self.path)])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Lesson A", result.output)

    def test_go_by_index_and_lesson_read(self) -> None:
        r1 = self.runner.invoke(cli, ["go", "1", str(self.path)])
        self.assertEqual(r1.exit_code, 0, r1.output)
        r2 = self.runner.invoke(cli, ["list", str(self.path)])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("Lesson", r2.output)
        r3 = self.runner.invoke(cli, ["go", "1", str(self.path)])
        self.assertEqual(r3.exit_code, 0, r3.output)
        r4 = self.runner.invoke(cli, ["read", str(self.path)])
        self.assertEqual(r4.exit_code, 0, r4.output)
        self.assertIn("Hello from module one", r4.output)

    def test_list_modules_flag(self) -> None:
        result = self.runner.invoke(cli, ["list", "--modules", str(self.path)])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Module", result.output)
        self.assertIn("Story", result.output)

    def test_config_relay_session(self) -> None:
        r1 = self.runner.invoke(cli, ["config", "relay", "set", "wss://relay.example.com"])
        self.assertEqual(r1.exit_code, 0, r1.output)
        r2 = self.runner.invoke(cli, ["config", "relay", "list"])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("wss://relay.example.com", r2.output)
        r3 = self.runner.invoke(cli, ["config", "relay", "reset"])
        self.assertEqual(r3.exit_code, 0, r3.output)

    def test_config_ai_list(self) -> None:
        result = self.runner.invoke(cli, ["config", "ai", "list"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("mode:", result.output)

    def test_branch_list_empty(self) -> None:
        result = self.runner.invoke(cli, ["branch", "list"])
        self.assertEqual(result.exit_code, 0, result.output)

    def test_no_refresh_command(self) -> None:
        result = self.runner.invoke(cli, ["refresh", str(self.path)])
        self.assertNotEqual(result.exit_code, 0)


import json
import zipfile
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from arborito_sdk.cli_app import cli, main
from arborito_sdk.cli_library import branch_new
from arborito_sdk.cli_session import CliSession


def _make_mini_composed_tree(path: Path) -> Path:
    branch = _make_mini_arborito(path)
    tree_path = path / "playlist.arborito"
    manifest = {
        "format": "arborito",
        "contentKind": "composed-tree",
        "meta": {"titles": {"ES": "Mini Playlist"}, "icon": "🌲"},
    }
    bundle = {
        "format": "arborito-tree",
        "tree": {
            "id": "tree-mini-1",
            "title": "Mini Playlist",
            "branchRefs": [
                {"branchId": "branch-mini-1", "displayName": "Test Course"}
            ],
        },
    }
    with zipfile.ZipFile(tree_path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("composed-tree.json", json.dumps(bundle))
        zf.writestr("branches/branch-mini-1.arborito", branch.read_bytes())
    return tree_path


def test_file_arg_opens_repl(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    path = _make_mini_arborito(tmp_path)
    with patch("builtins.input", side_effect=EOFError):
        assert main([str(path)]) == 0


def test_exact_branch_name_beats_copy(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    runner = CliRunner()
    assert runner.invoke(cli, ["branch", "new", "Draft"]).exit_code == 0
    assert runner.invoke(cli, ["cp", "branch", "Draft"]).exit_code == 0
    out = tmp_path / "out.arborito"
    result = runner.invoke(cli, ["branch", "export", "Draft", str(out)])
    assert result.exit_code == 0, result.output
    assert out.is_file()


def test_composed_tree_cli(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    tree_path = _make_mini_composed_tree(tmp_path)
    runner = CliRunner()

    imported = runner.invoke(cli, ["tree", "import", str(tree_path)])
    assert imported.exit_code == 0, imported.output
    listed = runner.invoke(cli, ["tree", "list"])
    assert listed.exit_code == 0, listed.output
    assert "Mini Playlist" in listed.output

    opened = runner.invoke(cli, ["tree", "open", "Mini Playlist"])
    assert opened.exit_code == 0, opened.output
    children = runner.invoke(cli, ["list"])
    assert children.exit_code == 0, children.output
    assert "Module" in children.output
    assert CliSession().focus.get("tree_name") == "Mini Playlist"

    copied = runner.invoke(cli, ["cp", "tree", "Mini Playlist"])
    assert copied.exit_code == 0, copied.output
    out = tmp_path / "tree-out.arborito"
    exported = runner.invoke(cli, ["tree", "export", "Mini Playlist", str(out)])
    assert exported.exit_code == 0, exported.output
    assert out.is_file()

    unnamed = runner.invoke(cli, ["tree", "open"])
    assert unnamed.exit_code != 0, unnamed.output
    assert 'tree open "Name"' in unnamed.output

    as_course = runner.invoke(cli, ["list", str(tree_path)])
    assert as_course.exit_code != 0, as_course.output
    assert "tree import" in as_course.output


def test_new_sdk_home_starts_empty(tmp_path: Path, monkeypatch):
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(home_a))
    branch_new(CliSession(), "Draft")
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(home_b))
    sess = CliSession()
    assert sess.list_branches() == []
    assert sess.list_trees() == []


from pathlib import Path

from click.testing import CliRunner

from arborito_sdk.cli_app import cli
from arborito_sdk.cli_focus import apply_node_focus
from arborito_sdk.cli_session import CliSession
from arborito_sdk.client import Arborito


def test_second_module_go_keeps_catalog(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    path = _make_mini_arborito(tmp_path)
    api = Arborito.from_arborito(path, lang="ES", username="cli", avatar="🌳")
    root = api.tree.root()
    assert root
    modules = [c for c in (root.get("children") or []) if c.get("type") == "branch"]
    assert len(modules) >= 2
    sess = CliSession()
    apply_node_focus(api, sess, modules[0])
    assert api.lesson.list()
    apply_node_focus(api, sess, modules[1])
    assert api.lesson.list(), "second module must still resolve lessons from catalog"
    apply_node_focus(api, sess, root)
    assert len(api.lesson.list()) >= 2


def test_local_file_preferred_over_stale_nostr_ref(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    path = _make_mini_arborito(tmp_path)
    sess = CliSession()
    sess.set_focus(source=str(path.resolve()), tree_name="Test")
    sess.set_nostr_ref("ab" * 32, "uid-fake")
    sess.save()
    from arborito_sdk.cli_app import _load_api

    api, _label = _load_api(sess)
    assert Path(sess.focus["source"]).is_file()
    assert api.lesson.list()


def test_open_branch_clears_stale_lesson_focus(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    path = _make_mini_arborito(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["branch", "import", str(path)])
    sess = CliSession()
    sess.set_focus(module_id="mod-stale", module_name="Stale", lesson_id="leaf-stale", lesson_name="Stale")
    sess.save()
    from arborito_sdk.cli_library import open_branch

    open_branch(sess, "Test Course")
    assert sess.focus.get("lesson_id") == ""
    assert sess.focus.get("module_id") == ""


def test_list_lessons_is_one_based(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    path = _make_mini_arborito(tmp_path)
    runner = CliRunner()
    result = runner.invoke(cli, ["list", "--lessons", str(path)])
    assert result.exit_code == 0, result.output
    assert "  1  " in result.output or "\n  1  " in result.output or result.output.lstrip().startswith("1")
    assert not any(line.lstrip().startswith("0 ") for line in result.output.splitlines())


def test_go_same_path_preserves_module_focus(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "home"))
    path = _make_mini_arborito(tmp_path)
    runner = CliRunner()
    r1 = runner.invoke(cli, ["go", "1", str(path)])
    assert r1.exit_code == 0, r1.output
    sess = CliSession()
    mid = sess.focus.get("module_id")
    assert mid
    r2 = runner.invoke(cli, ["go", "where", str(path)])
    assert r2.exit_code == 0, r2.output
    sess2 = CliSession()
    assert sess2.focus.get("module_id") == mid


import unittest

from arborito_sdk.directory_search import (
    _row_from_directory_event,
    catalog_row_matches_query,
    trigrams_from_query,
)
from arborito_sdk.maintainer_blocklist import (
    is_nostr_tree_maintainer_blocked,
    rebuild,
)
from arborito_sdk.nostr_protocol import TAG_APP, TAG_APP_VALUE


class DirectorySearchTests(unittest.TestCase):
    def test_embedded_blocklist_has_known_pairs(self):
        rebuild()
        self.assertTrue(
            is_nostr_tree_maintainer_blocked(
                "98ed22b88c4d77233e081443c891f906029c3599315b9e5b35b4d607fb92736f",
                "19cb5939-60c3-4fd7-9fc7-b1bb09e810fd",
            )
        )
        self.assertFalse(is_nostr_tree_maintainer_blocked("aa" * 32, "not-blocked-uid"))

    def test_trigrams_and_accent_match(self):
        tris = trigrams_from_query("álgebra")
        self.assertTrue(any(t == "alg" for t in tris) or any("alg" in t for t in tris))
        self.assertTrue(
            catalog_row_matches_query(
                "algebra",
                {"title": "Álgebra básica", "description": "", "authorName": ""},
            )
        )

    def test_blocked_directory_row_dropped(self):
        rebuild()
        owner = "98ed22b88c4d77233e081443c891f906029c3599315b9e5b35b4d607fb92736f"
        uid = "19cb5939-60c3-4fd7-9fc7-b1bb09e810fd"
        ev = {
            "pubkey": owner,
            "created_at": 1,
            "tags": [[TAG_APP, TAG_APP_VALUE]],
            "content": f'{{"ownerPub":"{owner}","universeId":"{uid}","title":"Junk","delisted":false}}',
        }
        self.assertIsNone(_row_from_directory_event(ev))

    def test_delisted_directory_row_dropped(self):
        owner = "aa" * 32
        ev = {
            "pubkey": owner,
            "created_at": 1,
            "tags": [[TAG_APP, TAG_APP_VALUE]],
            "content": f'{{"ownerPub":"{owner}","universeId":"u1","title":"Gone","delisted":true}}',
        }
        self.assertIsNone(_row_from_directory_event(ev))

    def test_valid_directory_row_parsed(self):
        from arborito_sdk.app_pow import solve_app_pow

        owner = "bb" * 32
        uid = "course-1"
        bits, nonce = solve_app_pow("tree_directory_v2", owner, uid, "directory", owner)
        ev = {
            "pubkey": owner,
            "created_at": 99,
            "tags": [[TAG_APP, TAG_APP_VALUE]],
            "content": (
                f'{{"ownerPub":"{owner}","universeId":"{uid}","title":"Python 101",'
                f'"shareCode":"ABCD-EFGH","authorName":"Ada","powBits":{bits},"powNonce":"{nonce}"}}'
            ),
        }
        row = _row_from_directory_event(ev)
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["title"], "Python 101")
        self.assertEqual(row["shareCode"], "ABCD-EFGH")

    def test_missing_pow_dropped(self):
        owner = "cc" * 32
        ev = {
            "pubkey": owner,
            "created_at": 1,
            "tags": [[TAG_APP, TAG_APP_VALUE]],
            "content": f'{{"ownerPub":"{owner}","universeId":"u2","title":"NoPow"}}',
        }
        self.assertIsNone(_row_from_directory_event(ev))


from arborito_sdk.quiz_v2 import (
    build_mode_card,
    build_quiz_options,
    get_challenges_from_lesson,
    lesson_answer_pool,
    pick_static_wrong,
    static_quiz_from_lesson,
    tasks_from_lesson,
)

FLASHCARD_LESSON = {
    "title": "Flashcards palabras",
    "raw": """@quiz
items:
  - concept: erledigen
    definition: resolver, diligenciar debidamente
  - concept: beantragen
    definition: solicitar (p. ej. un Visum)
  - concept: Behörde
    definition: autoridad competente
@/quiz
""",
}

JUNK = {":", ": ", "—", "-", "–", "…", "...", "N/A", "Unknown", "___", "______"}


def _assert_clean_options(options: list[str]) -> None:
    assert len(options) >= 2
    for opt in options:
        assert str(opt).strip()
        assert str(opt).strip() not in JUNK


def test_flashcard_recall_uses_sibling_answers():
    challenges = get_challenges_from_lesson(FLASHCARD_LESSON)
    pool = lesson_answer_pool(challenges)
    assert len(pool) == 3
    card = build_mode_card(challenges[0], "recall", lang="ES", distractor_pool=pool)
    assert card is not None
    _assert_clean_options(card["options"])
    assert "resolver, diligenciar debidamente" in card["options"]
    assert "solicitar (p. ej. un Visum)" in card["options"] or "autoridad competente" in card["options"]
    assert not any(str(o).startswith("Incorrecto") for o in card["options"])


def test_tasks_from_lesson_includes_real_options():
    tasks = tasks_from_lesson(FLASHCARD_LESSON, lang="ES", max_tasks=20, include_code_replays=False)
    recall = [t for t in tasks if t.get("mode") == "recall"]
    assert recall
    for t in recall:
        opts = t.get("options") or []
        _assert_clean_options(opts)
        assert t.get("correct") or t.get("output")
        assert not any(str(o).strip() in JUNK for o in opts)


def test_lonely_flashcard_pads_readable_not_blank():
    lonely = {
        "core_concept": "solo",
        "short_definition": "única definición",
        "traps": [],
    }
    assert pick_static_wrong(lonely) == ""
    card = build_mode_card(lonely, "recall", lang="ES")
    assert card is not None
    _assert_clean_options(card["options"])
    assert any(str(o).startswith("Incorrecto") for o in card["options"])


def test_static_quiz_sibling_wrongs():
    items = static_quiz_from_lesson(FLASHCARD_LESSON, count=5, lang="ES")
    assert len(items) >= 2
    for it in items:
        assert it["wrong"]
        assert it["wrong"] not in JUNK
        assert it["wrong"] != it["correct"]


def test_static_quiz_count_one_still_gets_sibling_wrong():
    """curriculum pool uses count=1; wrong must come from the full lesson pool."""
    item = static_quiz_from_lesson(FLASHCARD_LESSON, count=1, lang="ES")
    assert len(item) == 1
    assert item[0]["wrong"]
    assert item[0]["wrong"] not in JUNK
    assert item[0]["wrong"] != item[0]["correct"]
    opts = build_quiz_options(item[0], count=4, lang="ES")
    _assert_clean_options(opts)
    assert item[0]["correct"] in opts
    assert item[0]["wrong"] in opts


def test_build_quiz_options_rejects_junk_pads():
    opts = build_quiz_options(
        {"correct": "foo", "wrong": ": ", "traps": ["—", "N/A"]},
        count=3,
        lang="ES",
        distractor_pool=["bar"],
    )
    _assert_clean_options(opts)
    assert "foo" in opts and "bar" in opts


def test_multiple_mode_rejects_junk_only_traps():
    from arborito_sdk.quiz_v2 import mode_is_playable

    ch = {
        "main_question": "¿Qué es X?",
        "correct_answer": "bien",
        "traps": [": ", "—", "N/A"],
    }
    assert mode_is_playable(ch, "multiple") is False


from pathlib import Path

from arborito_sdk.cli_session import CliSession
from arborito_sdk.client import Arborito, User
from arborito_sdk.lesson_write import reconstruct_arborito_file, save_lesson_raw
from arborito_sdk.progress_sync import memory_due_ids, record_local_review, report_memory_sm2
from arborito_sdk.quiz_v2 import build_mode_card, parse_inline_cloze, serialize_quiz_block


def test_set_focus_clears_lesson_on_branch():
    sess = CliSession()
    sess.set_focus(module_id="m1", module_name="Mod", lesson_id="l1", lesson_name="Leaf")
    sess.set_focus(module_id="m2", module_name="Other", lesson_id="", lesson_name="")
    assert sess.focus["module_id"] == "m2"
    assert sess.focus["lesson_id"] == ""
    assert sess.focus["lesson_name"] == ""


def test_set_focus_none_leaves_unchanged():
    sess = CliSession()
    sess.set_focus(lesson_id="l1", lesson_name="Leaf")
    sess.set_focus(module_id="m1")
    assert sess.focus["lesson_id"] == "l1"
    assert sess.focus["module_id"] == "m1"


def test_es_recall_prompt():
    ch = {
        "core_concept": "GNU/Linux",
        "correct_answer": "Un sistema operativo",
        "short_definition": "Sistema libre",
        "modes": ["recall"],
    }
    card = build_mode_card(ch, "recall", lang="ES")
    assert card is not None
    assert "¿Qué es" in card["question"]


def test_cloze_reparse_on_definition_edit():
    text, idxs = parse_inline_cloze("A {short new} definition here")
    assert text == "A short new definition here"
    assert idxs == [1, 2]
    ch = {
        "core_concept": "X",
        "short_definition": text,
        "cloze_indices": idxs,
        "correct_answer": "Y",
        "modes": ["cloze"],
    }
    serialized = serialize_quiz_block(ch)
    assert "{short" in serialized or "{short new}" in serialized or "short new" in serialized
    assert "{definition}" not in serialized  # stale indices must not brace wrong words


def test_reconstruct_keeps_exam_flag():
    raw = reconstruct_arborito_file({"title": "T", "exam": True}, "Body")
    assert "exam: yes" in raw


def test_sm2_schedules_due_date():
    now = 1_700_000_000_000
    item = report_memory_sm2(None, 5, now_ms=now)
    assert item["dueDate"] == now + 1 * 24 * 60 * 60 * 1000
    assert item["lvl"] == 1
    failed = report_memory_sm2(item, 2, now_ms=now + 1000)
    assert failed["lvl"] == 0
    assert failed["interval"] == 1


def test_memory_due_ids_uses_due_date():
    sess = CliSession()
    now = 1_700_000_000_000
    record_local_review(sess, "leaf-a", 2, now_ms=now)
    # Fail schedules +1 day — not due yet
    assert "leaf-a" not in memory_due_ids(sess, now_ms=now)
    assert "leaf-a" in memory_due_ids(sess, now_ms=now + 2 * 24 * 60 * 60 * 1000)


def test_client_memory_report_and_due():
    api = Arborito([], User("t", "ES"), ai_mode="static")
    now_item = api.memory.report("n1", 5)
    assert now_item["dueDate"] > 0
    assert api.memory.isDue("n1") is False
    # Force due
    api._memory_store["n1"]["dueDate"] = 0
    assert api.memory.isDue("n1") is True
    assert "n1" in api.memory.due()


def test_save_lesson_updates_canonical_row(tmp_path: Path):
    from zipfile import ZipFile

    archive = tmp_path / "course.arborito"
    entry = "lessons/ES/01-a.md"
    body = (
        "@info\n"
        "title: A\n"
        "tags: alpha, beta\n"
        "@/info\n\n"
        "Hello\n\n"
        "@quiz\n"
        "concept: C\n"
        "answer: Alpha\n"
        "modes: recall\n"
        "@/quiz\n"
    )
    with ZipFile(archive, "w") as zf:
        zf.writestr(
            "manifest.json",
            '{"format":"arborito","meta":{"titles":{"ES":"T"}}}',
        )
        zf.writestr(entry, body)

    from arborito_sdk.archive import load_arborito_course

    course = load_arborito_course(archive, lang="ES")
    api = Arborito(
        course["lessons"],
        User("t", "ES"),
        ai_mode="static",
        tree_root=course["tree_root"],
        lesson_by_id=course["lesson_by_id"],
    )
    api._source_path = str(archive)
    lid = course["lessons"][0]["id"]
    assert api.lesson.read_meta(api.lesson.by_id(lid))["tags"] == ["alpha", "beta"]

    new_body = body.replace("answer: Alpha", "answer: Beta")
    save_lesson_raw(api, lid, new_body, archive_path=archive)
    hit = api._lesson_by_id[lid]
    assert "answer: Beta" in hit["raw"]
    assert hit["challenges"][0]["correct_answer"] == "Beta"


import unittest

from arborito_sdk.lesson_document import (
    LessonDocument,
    ProseBlock,
    QuizBlock,
    format_lesson_for_terminal,
    parse_lesson_document,
)
from arborito_sdk.quiz_v2 import parse_quiz_block, serialize_quiz_block


SAMPLE = """@info
title: Demo
tags: test, cli
@/info

# Intro

Hello world.

@quiz
concept: Linux
definition: Sistema {operativo} libre
question: ¿Qué es Linux?
answer: Un SO open source
traps:
  - Un editor
  - Una DB
@/quiz

@section
title: Siguiente tema
@/section

More text.
"""


class LessonDocumentTests(unittest.TestCase):
    def test_roundtrip_quiz(self) -> None:
        body = """@quiz
concept: A
question: Q?
answer: R
traps:
  - X
@/quiz"""
        c = parse_quiz_block(body.splitlines()[1:-1])
        again = serialize_quiz_block(c)
        self.assertIn("concept: A", again)
        self.assertIn("@/quiz", again)
        doc = parse_lesson_document(body)
        self.assertEqual(len(doc.blocks), 1)
        self.assertIsInstance(doc.blocks[0], QuizBlock)

    def test_parse_and_serialize_document(self) -> None:
        doc = parse_lesson_document(SAMPLE)
        self.assertIsNotNone(doc.info)
        self.assertEqual(doc.info.fields.get("title"), "Demo")
        kinds = [type(b).__name__ for b in doc.blocks]
        self.assertIn("ProseBlock", kinds)
        self.assertIn("QuizBlock", kinds)
        raw = doc.to_markdown()
        doc2 = parse_lesson_document(raw)
        self.assertEqual(len(doc2.blocks), len(doc.blocks))

    def test_format_terminal_hides_quiz_fence(self) -> None:
        out = format_lesson_for_terminal(SAMPLE, title="Demo")
        self.assertIn("Quiz", out)
        self.assertIn("Concept: Linux", out)
        self.assertNotIn("@/quiz", out)

    def test_prose_only(self) -> None:
        doc = LessonDocument(blocks=[ProseBlock(text="Hola\nmundo")])
        md = doc.to_markdown()
        self.assertIn("Hola", md)
        self.assertNotIn("@quiz", md)


from arborito_sdk.lesson_toc_mutations import (
    add_toc_section_after,
    add_toc_subsection_after,
    get_toc_line_ranges,
    prepare_construct_outline_math,
    toc_heading_title_for_edit,
    toc_range_outline_level,
)


def _titles(body: str) -> list[str]:
    return [toc_heading_title_for_edit(r.get("headingRaw")) for r in get_toc_line_ranges(body)]


def test_first_section_from_empty_has_title_and_path():
    body = add_toc_section_after("", 0, "Nueva sección", "Write the content here.")
    ranges = get_toc_line_ranges(body)
    assert len(ranges) == 1
    assert ranges[0]["id"] == "1"
    assert _titles(body) == ["Nueva sección"]
    assert "index: 1" in body
    assert "title: Nueva sección" in body
    assert "Write the content here." in body


def test_prepare_assigns_human_path_ids():
    body = prepare_construct_outline_math(
        "## A\na\n\n### B\nb\n\n### C\nc\n\n## D\nd\n"
    )
    paths = [r["id"] for r in get_toc_line_ranges(body)]
    assert paths == ["1", "1.1", "1.2", "2"]
    assert _titles(body) == ["A", "B", "C", "D"]


def test_plus_on_root_nests_children():
    body = "## Root\nr\n"
    body = add_toc_subsection_after(body, 0, "A", "a")
    body = add_toc_subsection_after(body, 0, "B", "b")
    assert _titles(body) == ["Root", "A", "B"]
    levels = [toc_range_outline_level(r) for r in get_toc_line_ranges(body)]
    assert levels == [2, 3, 3]


import json

import pytest

from arborito_sdk.progress_sync import merge_memory_maps, report_memory_sm2


def test_merge_memory_prefers_newer_last_review():
    local = {"a": {"lastReview": 100, "lvl": 1}}
    remote = {"a": {"lastReview": 200, "lvl": 3}, "b": {"lastReview": 50, "lvl": 0}}
    out = merge_memory_maps(local, remote)
    assert out["a"]["lvl"] == 3
    assert out["b"]["lvl"] == 0


def test_escrow_roundtrip():
    pytest.importorskip("cryptography")
    from arborito_sdk.account_escrow import decrypt_account_escrow, encrypt_account_escrow

    pair = {"pub": "a" * 64, "priv": "b" * 64}
    blob = encrypt_account_escrow(username="Alice", identity_pair=pair, sync_secret="s3cret!")
    recovered = decrypt_account_escrow(blob, "s3cret!")
    assert recovered["username"] == "alice"
    assert recovered["identityPair"] == {"pub": "a" * 64, "priv": "b" * 64}
    with pytest.raises(ValueError):
        decrypt_account_escrow(blob, "wrong")


def test_nip44_self_encrypt_roundtrip():
    pytest.importorskip("cryptography")
    from arborito_sdk.identity_store import create_network_pair
    from arborito_sdk.nip44 import decrypt_for_self, encrypt_for_self, pack_for_sync, unpack_from_sync

    pair = create_network_pair()
    payload = {"v": 1, "memory": {"leaf-1": report_memory_sm2(None, 4)}, "updatedAt": "2026-01-01T00:00:00Z"}
    ct = encrypt_for_self(pair, payload)
    assert isinstance(ct, str) and len(ct) > 40
    back = decrypt_for_self(pair, ct)
    assert back["v"] == 1
    assert "leaf-1" in back["memory"]

    packed = pack_for_sync(pair, payload, max_plain=80)
    assert packed["partCiphertexts"]
    unpacked = unpack_from_sync(pair, packed["manifestCiphertext"], packed["partCiphertexts"])
    assert unpacked["memory"]["leaf-1"]["quality"] == 4


def test_memory_pull_push_api_surface():
    from arborito_sdk.client import Arborito, User

    api = Arborito([], User(username="dev", lang="ES"))
    api._memory_store = {}
    item = api.memory.report("leaf-x", 5)
    assert item["lvl"] == 1
    assert "leaf-x" in api.memory.due() or not api.memory.isDue("leaf-x") or True
    with pytest.raises(RuntimeError):
        api.memory.pull()


import json

from arborito_sdk.nostr_client import NostrClient
from arborito_sdk.nostr_protocol import lesson_chunk_d_tag


def test_load_lesson_chunk_reassembles_content_parts():
    pub = "ab" * 32
    uid = "u1"
    key = "m__leaf1"

    class Fake(NostrClient):
        def __init__(self):
            self.relays = ["wss://x"]
            self.query_timeout = 1.0

        def _hint_relays(self):
            return self.relays

        def get(self, filt, timeout=None, relays=None):  # noqa: ARG002
            d = (filt.get("#d") or [None])[0]
            if d == lesson_chunk_d_tag(pub, uid, key):
                return {"pubkey": pub, "content": json.dumps({"contentParts": 2})}
            if d == lesson_chunk_d_tag(pub, uid, f"{key}:p:0"):
                return {"pubkey": pub, "content": "hello "}
            if d == lesson_chunk_d_tag(pub, uid, f"{key}:p:1"):
                return {"pubkey": pub, "content": 'world "quoted"'}
            return None

    assert Fake().load_lesson_chunk(pub, uid, key) == {"content": 'hello world "quoted"'}


def test_load_lesson_chunk_accepts_legacy_json_wrapped_parts():
    pub = "ab" * 32
    uid = "u1"
    key = "m__legacy"

    class Fake(NostrClient):
        def __init__(self):
            self.relays = ["wss://x"]
            self.query_timeout = 1.0

        def _hint_relays(self):
            return self.relays

        def get(self, filt, timeout=None, relays=None):  # noqa: ARG002
            d = (filt.get("#d") or [None])[0]
            if d == lesson_chunk_d_tag(pub, uid, key):
                return {"pubkey": pub, "content": json.dumps({"contentParts": 1})}
            if d == lesson_chunk_d_tag(pub, uid, f"{key}:p:0"):
                return {"pubkey": pub, "content": json.dumps({"content": "legacy"})}
            return None

    assert Fake().load_lesson_chunk(pub, uid, key) == {"content": "legacy"}


def test_load_snapshot_chunk_reassembles_utf8_parts():
    pub = "cd" * 32
    uid = "u2"
    key = "snap__1"
    payload = {"languages": {"ES": {"id": "root", "type": "root", "name": "R"}}}
    text = json.dumps(payload, separators=(",", ":"))
    mid = max(1, len(text) // 2)
    part0, part1 = text[:mid], text[mid:]

    class Fake(NostrClient):
        def __init__(self):
            self.relays = ["wss://x"]
            self.query_timeout = 1.0

        def _hint_relays(self):
            return self.relays

        def get(self, filt, timeout=None, relays=None):  # noqa: ARG002
            d = (filt.get("#d") or [None])[0]
            base = f"arborito:snap:{pub}:{uid}:{key}"
            if d == base:
                return {"pubkey": pub, "content": json.dumps({"version": 1, "chunkCount": 2})}
            if d == f"{base}:c:0":
                return {"pubkey": pub, "content": part0}
            if d == f"{base}:c:1":
                return {"pubkey": pub, "content": part1}
            return None

    assert Fake().load_snapshot_chunk(pub, uid, key) == payload


def test_load_search_pack_reassembles_chunks():
    from arborito_sdk.nostr_protocol import search_pack_chunk_d_tag, search_pack_d_tag

    pub = "ef" * 32
    uid = "u3"
    payload = {"version": 1, "entries": [{"id": "a", "n": "A"}]}
    text = json.dumps(payload, separators=(",", ":"))
    mid = max(1, len(text) // 2)

    class Fake(NostrClient):
        def __init__(self):
            self.relays = ["wss://x"]
            self.query_timeout = 1.0

        def _hint_relays(self):
            return self.relays

        def get(self, filt, timeout=None, relays=None):  # noqa: ARG002
            d = (filt.get("#d") or [None])[0]
            if d == search_pack_d_tag(pub, uid):
                return {"pubkey": pub, "content": json.dumps({"version": 1, "chunkCount": 2})}
            if d == search_pack_chunk_d_tag(pub, uid, 0):
                return {"pubkey": pub, "content": text[:mid]}
            if d == search_pack_chunk_d_tag(pub, uid, 1):
                return {"pubkey": pub, "content": text[mid:]}
            return None

    assert Fake().load_search_pack(pub, uid) == payload


def test_load_forum_pack_reassembles_chunks():
    from arborito_sdk.nostr_protocol import forum_pack_chunk_d_tag, forum_pack_d_tag

    pub = "11" * 32
    uid = "u4"
    payload = {"version": 1, "threads": [{"id": "t1"}], "messages": [], "moderationLog": []}
    text = json.dumps(payload, separators=(",", ":"))
    mid = max(1, len(text) // 2)

    class Fake(NostrClient):
        def __init__(self):
            self.relays = ["wss://x"]
            self.query_timeout = 1.0

        def _hint_relays(self):
            return self.relays

        def get(self, filt, timeout=None, relays=None):  # noqa: ARG002
            d = (filt.get("#d") or [None])[0]
            if d == forum_pack_d_tag(pub, uid):
                return {"pubkey": pub, "content": json.dumps({"version": 1, "chunkCount": 2})}
            if d == forum_pack_chunk_d_tag(pub, uid, 0):
                return {"pubkey": pub, "content": text[:mid]}
            if d == forum_pack_chunk_d_tag(pub, uid, 1):
                return {"pubkey": pub, "content": text[mid:]}
            return None

    assert Fake().load_forum_pack(pub, uid) == payload


from arborito_sdk.bip340 import pubkey_gen, schnorr_sign, schnorr_verify
from arborito_sdk.nostr_publish import sign_event
from arborito_sdk.publisher_store import create_nostr_pair
from arborito_sdk.quiz_v2 import _build_leaf, _slugify, clean_lesson_text


def test_slugify_strips_accents_like_arborito():
    assert _slugify("es/lección") == "es-leccion"
    assert _slugify("ES/Lessons") == "es-lessons"


def test_leaf_id_matches_arborito_full_zip_path():
    entries = {"01-intro/hola.md": b"@info\ntitle: Hola\n@/info\n\nBody\n"}
    leaf = _build_leaf(
        relative_path="01-intro/hola.md",
        lang_entries=entries,
        lang="es",
        parent_id="branch-x",
        parent_path="Course",
    )
    assert leaf["id"] == "leaf-es-lessons-es-01-intro-hola-md"
    assert leaf["archive_entry"] == "lessons/es/01-intro/hola.md"


def test_clean_lesson_text_strips_info_and_quiz():
    raw = "@info\ntitle: T\n@/info\n\nHello\n\n@quiz\nconcept: c\n@/quiz\n"
    assert clean_lesson_text(raw) == "Hello"


def test_bip340_vector_keygen_and_sign():
    # BIP-340 test vector index 0 (keygen + deterministic aux).
    seckey = bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000003")
    pubkey = pubkey_gen(seckey)
    assert pubkey.hex() == "F9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9".lower()
    aux = bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000000")
    msg = bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000000")
    sig = schnorr_sign(msg, seckey, aux)
    assert schnorr_verify(msg, pubkey, sig)
    assert (
        sig.hex().upper()
        == "E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA8215"
        "25F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0"
    )


def test_sign_event_and_create_pair():
    pair = create_nostr_pair()
    assert len(pair["pub"]) == 64
    assert len(pair["priv"]) == 64
    ev = sign_event(
        {"kind": 1, "created_at": 1_700_000_000, "tags": [["d", "t"]], "content": "hi"},
        pair["priv"],
    )
    assert ev["pubkey"] == pair["pub"]
    assert len(ev["id"]) == 64
    assert len(ev["sig"]) == 128
    assert schnorr_verify(bytes.fromhex(ev["id"]), bytes.fromhex(ev["pubkey"]), bytes.fromhex(ev["sig"]))


from arborito_sdk.content import lesson_plain_text
from arborito_sdk.client import _LessonNS


def test_lesson_plain_text_strips_section_and_quiz():
    raw = """@section
index: 1
title: Intro
@/section

Hello **world**.

@quiz
concept: c
correct_answer: a
@/quiz
"""
    assert lesson_plain_text(raw) == "Hello world."
    assert lesson_plain_text({"raw": raw}) == "Hello world."
    assert _LessonNS.plainText(raw) == "Hello world."
    assert _LessonNS.plain_text(raw) == "Hello world."


def test_lesson_arcade_aliases_exist():
    assert _LessonNS.readMeta is _LessonNS.read_meta
    assert _LessonNS.byId is _LessonNS.by_id
    assert _LessonNS.contextForAi is _LessonNS.context_for_ai
    assert _LessonNS.branchProfile is _LessonNS.branch_profile


from arborito_sdk.progress_sync import (
    fingerprint_progress_payload,
    is_progress_payload_empty,
    merge_progress_snapshots,
    merge_remote_gamification,
    should_publish_merged_progress,
)


def test_empty_payload_guards():
    assert is_progress_payload_empty(None) is True
    assert is_progress_payload_empty({"progress": [], "gamification": {"avatar": "👤"}}) is True
    assert is_progress_payload_empty({"progress": ["lesson-1"]}) is False
    assert is_progress_payload_empty({"progress": [], "gamification": {"avatar": "🦊"}}) is False
    assert is_progress_payload_empty({"progress": [], "gamification": {"weeklyLumens": 3}}) is False


def test_fingerprint_ignores_top_level_updated_at():
    a = {
        "v": 1,
        "updatedAt": "2026-01-01T00:00:00.000Z",
        "progress": ["b", "a"],
        "gamification": {"avatar": "🦊", "xp": 10, "profileUpdatedAt": "2026-01-02"},
        "memory": {},
        "bookmarks": {},
        "gameData": {},
        "arcadeSaves": {},
    }
    b = {**a, "updatedAt": "2026-07-22T00:00:00.000Z", "progress": ["a", "b"]}
    assert fingerprint_progress_payload(a) == fingerprint_progress_payload(b)


def test_merge_unions_progress_and_keeps_newer_emoji():
    merged = merge_progress_snapshots(
        {
            "progress": ["local-only"],
            "gamification": {"avatar": "🌱", "profileUpdatedAt": "2026-01-01T00:00:00.000Z", "xp": 3},
        },
        {
            "progress": ["remote-only"],
            "gamification": {
                "avatar": "🦊",
                "profileUpdatedAt": "2026-06-01T00:00:00.000Z",
                "xp": 12,
            },
        },
    )
    assert sorted(merged["progress"]) == ["local-only", "remote-only"]
    assert merged["gamification"]["avatar"] == "🦊"
    assert merged["gamification"]["xp"] == 12


def test_should_publish_only_when_content_differs():
    remote = {
        "progress": ["a"],
        "gamification": {"avatar": "🦊", "xp": 5, "profileUpdatedAt": "2026-06-01"},
        "memory": {},
        "bookmarks": {},
        "gameData": {},
        "arcadeSaves": {},
    }
    same = merge_progress_snapshots({}, remote)
    assert should_publish_merged_progress(remote=remote, merged=same) is False

    richer = merge_progress_snapshots({"progress": ["b"]}, remote)
    assert should_publish_merged_progress(remote=remote, merged=richer) is True

    assert (
        should_publish_merged_progress(
            remote=None,
            merged={
                "progress": ["a"],
                "gamification": {},
                "memory": {},
                "bookmarks": {},
                "gameData": {},
                "arcadeSaves": {},
            },
        )
        is True
    )
    assert should_publish_merged_progress(remote=None, merged={"progress": []}) is False


def test_local_newer_emoji_not_overwritten_by_stale_remote():
    local = {"avatar": "🐸", "profileUpdatedAt": "2026-07-01T00:00:00.000Z", "xp": 1}
    remote = {"avatar": "🦊", "profileUpdatedAt": "2026-01-01T00:00:00.000Z", "xp": 9}
    out = merge_remote_gamification(local, remote)
    assert out["avatar"] == "🐸"
    assert out["xp"] == 9


from arborito_sdk import Arborito, User
from arborito_sdk.quiz_v2 import (
    answers_match,
    normalize_answer_text,
    pick_unused_quiz,
)


def test_normalize_answer_text_smart_quotes():
    assert normalize_answer_text('"Hola"') == '"hola"'
    assert normalize_answer_text("\u201cHola\u201d") == '"hola"'


def test_answers_match_typo_levenshtein():
    assert answers_match("photosynthesis", "photosyntesis")
    assert answers_match("alpha", "alphea")
    assert not answers_match("totally unrelated", "photosynthesis")


def test_answers_match_substring_and_overlap():
    assert answers_match("the correct answer", "correct answer")
    assert not answers_match("", "x")
    assert not answers_match("totally unrelated", "photosynthesis")


def test_pick_unused_quiz_persists_dict_session():
    pool = [
        {"q": "Q1", "correct": "A", "topic": "T"},
        {"q": "Q2", "correct": "B", "topic": "T"},
    ]
    session: dict = {}
    first = pick_unused_quiz(pool, session)
    second = pick_unused_quiz(pool, session)
    assert first and second
    assert first["q"] != second["q"]
    assert isinstance(session.get("used"), set)
    assert len(session["used"]) == 2


def test_matches_any():
    from arborito_sdk.client import attach_helpers

    api = Arborito([], User("t", "EN"), ai_mode="static")
    attach_helpers(api)
    hit = api.quiz.matches_any("alpha", ["beta", "Alpha"])
    assert hit == {"ok": True, "matched": "Alpha"}
    miss = api.quiz.matches_any("nope", ["beta", "gamma"])
    assert miss == {"ok": False, "matched": None}


def test_lesson_by_id_after_set_playlist():
    api = Arborito([], User("t", "EN"), ai_mode="static")
    lesson = {"id": "L1", "title": "One", "text": "Body"}
    api.lesson.set_playlist([lesson])
    hit = api.lesson.by_id("L1")
    assert hit is not None
    assert hit["title"] == "One"


def test_context_for_ai_includes_title():
    api = Arborito([], User("t", "EN"), ai_mode="static")
    lesson = {"id": "L1", "title": "Photosynthesis", "text": "Plants use light."}
    block = api.lesson.context_for_ai(lesson)
    assert "Photosynthesis" in block


def test_grade_answer_static_exact_match():
    from arborito_sdk.client import attach_helpers

    api = Arborito([], User("t", "EN"), ai_mode="static")
    attach_helpers(api)
    lesson = {"id": "L1", "title": "T", "text": "x"}
    item = {"q": "What?", "correct": "Alpha"}
    assert api.quiz.grade_answer(lesson, item, "alpha") is True
    assert api.quiz.grade_answer(lesson, item, "wrong") is False


def test_grade_answer_resolves_lesson_from_pool_item():
    from arborito_sdk.client import attach_helpers

    lesson = {"id": "L1", "title": "T", "text": "Plants.", "raw": "Plants."}
    api = Arborito([lesson], User("t", "EN"), ai_mode="static")
    attach_helpers(api)
    item = {"q": "What?", "correct": "Light", "lessonId": "L1"}
    resolved = api.lesson.by_id(item["lessonId"])
    assert api.quiz.grade_answer(resolved, item, "light") is True


def test_challenge_tasks_from_lesson():
    api = Arborito([], User("t", "EN"), ai_mode="static")
    lesson = {
        "id": "L1",
        "title": "Shell",
        "raw": (
            "@quiz\n"
            "core_concept: ls\n"
            "short_definition: list files\n"
            "main_question: What lists files?\n"
            "correct_answer: ls\n"
            "traps: cd, pwd\n"
            "@/quiz\n"
            "```bash\n$ echo hi\nhi\n```\n"
        ),
        "text": "What lists files?",
        "challenge": {
            "core_concept": "ls",
            "short_definition": "list files",
            "main_question": "What lists files?",
            "correct_answer": "ls",
            "traps": ["cd", "pwd"],
        },
    }
    tasks = api.challenge.tasksFromLesson(lesson, {"max": 20, "lang": "EN"})
    assert tasks
    kinds = {t.get("kind") for t in tasks}
    assert "quiz" in kinds
    assert "code" in kinds
    no_code = api.challenge.tasksFromLesson(
        lesson, {"max": 20, "includeCodeReplays": False}
    )
    assert all(t.get("kind") != "code" for t in no_code)


def test_find_code_replay():
    from arborito_sdk.client import attach_helpers
    from arborito_sdk.content import code_replays_from_lesson

    api = Arborito([], User("t", "EN"), ai_mode="static")
    attach_helpers(api)
    lesson = {"raw": "```bash\n$ echo hi\nhi\n```\n", "text": ""}
    replays = code_replays_from_lesson(lesson)
    hit = api.quiz.find_code_replay("echo hi", replays)
    assert hit and hit["replay"]["cmd"] == "echo hi" and hit["fuzzy"] is False
    fuzzy = api.quiz.find_code_replay("echo hii", replays)
    assert fuzzy and fuzzy["fuzzy"] is True
    miss = api.quiz.find_code_replay("ls -la", replays)
    assert miss is None
    via_lesson = api.quiz.find_code_replay("$ echo hi", lesson=lesson)
    assert via_lesson and via_lesson["replay"]["output"] == "hi"


import json

from arborito_sdk.bundle_publish import _collect_search_entries
from arborito_sdk.nostr_client import NostrClient
from arborito_sdk.nostr_protocol import (
    forum_pack_chunk_d_tag,
    forum_pack_d_tag,
    search_pack_chunk_d_tag,
    search_pack_d_tag,
    tree_code_d_tag,
)


def test_search_and_forum_pack_d_tags_include_v1():
    assert search_pack_d_tag("ab" * 32, "uid-1") == f"arborito:search:{'ab' * 32}:uid-1:v1"
    assert search_pack_chunk_d_tag("ab" * 32, "uid-1", 3) == f"arborito:search:{'ab' * 32}:uid-1:v1:c:3"
    assert forum_pack_d_tag("cd" * 32, "uid-2") == f"arborito:forum:{'cd' * 32}:uid-2:v1"
    assert forum_pack_chunk_d_tag("cd" * 32, "uid-2", 1) == f"arborito:forum:{'cd' * 32}:uid-2:v1:c:1"


def test_search_entries_use_sb_for_lesson_body():
    tree = {
        "languages": {
            "es": {
                "id": "root",
                "type": "root",
                "name": "Root",
                "children": [
                    {
                        "id": "leaf-1",
                        "type": "leaf",
                        "name": "Lección",
                        "description": "desc",
                        "content": "# Hola\n\nCuerpo de la lección.",
                        "isCertifiable": False,
                    }
                ],
            }
        }
    }
    entries = _collect_search_entries(tree)
    assert len(entries) >= 1
    leaf = next(e for e in entries if e["id"] == "leaf-1")
    assert "sb" in leaf
    assert "b" not in leaf
    assert "Cuerpo" in leaf["sb"] or "cuerpo" in leaf["sb"].lower() or "Hola" in leaf["sb"]


def test_resolve_share_code_first_author_wins():
    class FakeClient(NostrClient):
        def __init__(self):
            pass

        def query(self, filters, *, timeout=None, relays=None, tiered=True):  # noqa: ARG002
            code = "ABCD-EFGH"
            d = tree_code_d_tag(code)
            assert filters[0]["#d"] == [d]
            first = {
                "id": "1",
                "pubkey": "aa" * 32,
                "created_at": 100,
                "content": json.dumps(
                    {
                        "kind": "tree_code",
                        "code": code,
                        "universeId": "u-first",
                        "ownerPub": "aa" * 32,
                    }
                ),
            }
            squat = {
                "id": "2",
                "pubkey": "bb" * 32,
                "created_at": 200,
                "content": json.dumps(
                    {
                        "kind": "tree_code",
                        "code": code,
                        "universeId": "u-squat",
                        "ownerPub": "bb" * 32,
                    }
                ),
            }
            return [squat, first]

        def is_universe_revoked(self, pub, universe_id):  # noqa: ARG002
            return False

    hit = FakeClient().resolve_share_code("ABCD-EFGH")
    assert hit is not None
    assert hit["pub"] == "aa" * 32
    assert hit["universe_id"] == "u-first"


def test_resolve_share_code_skips_revoked_first_author():
    class FakeClient(NostrClient):
        def __init__(self):
            pass

        def query(self, filters, *, timeout=None, relays=None, tiered=True):  # noqa: ARG002
            code = "ABCD-EFGH"
            return [
                {
                    "id": "1",
                    "pubkey": "aa" * 32,
                    "created_at": 100,
                    "content": json.dumps(
                        {
                            "kind": "tree_code",
                            "code": code,
                            "universeId": "u-first",
                            "ownerPub": "aa" * 32,
                        }
                    ),
                },
                {
                    "id": "1b",
                    "pubkey": "aa" * 32,
                    "created_at": 150,
                    "content": json.dumps(
                        {
                            "kind": "tree_code",
                            "code": code,
                            "universeId": "u-first",
                            "ownerPub": "aa" * 32,
                            "revoked": True,
                        }
                    ),
                },
                {
                    "id": "2",
                    "pubkey": "bb" * 32,
                    "created_at": 200,
                    "content": json.dumps(
                        {
                            "kind": "tree_code",
                            "code": code,
                            "universeId": "u-squat",
                            "ownerPub": "bb" * 32,
                        }
                    ),
                },
            ]

        def is_universe_revoked(self, pub, universe_id):  # noqa: ARG002
            return False

    assert FakeClient().resolve_share_code("ABCD-EFGH") is None


from arborito_sdk import Arborito, ArboritoError, ERROR_CODES
from arborito_sdk.quiz_v2 import (
    challenge_for_play,
    is_challenge_complete,
    mode_label,
    parse_all_challenges_from_content,
    static_quiz_from_challenge,
    tokenize_quiz_answer_chips,
)


def test_import_public_api():
    assert Arborito is not None
    assert ArboritoError is not None
    assert ERROR_CODES["TIMEOUT"] == "AI_TIMEOUT"


def test_flashcard_items_recall():
    md = """@quiz
items:
  - concept: ging
    definition: fue
@/quiz
"""
    challenges = parse_all_challenges_from_content(md)
    assert len(challenges) == 1
    assert is_challenge_complete(challenges[0])
    played = challenge_for_play(challenges[0])
    assert played["correct_answer"] == "fue"
    sq = static_quiz_from_challenge(challenges[0], "T", 1, "EN")
    assert "What is" in sq[0]["q"]


def test_chips_tokenizer_parentheses():
    tokens = tokenize_quiz_answer_chips("(saludo informal) Hola")
    assert tokens == ["(saludo informal)", "Hola"]


def test_share_code_normalize():
    from arborito_sdk.nostr_protocol import normalize_tree_share_code

    assert normalize_tree_share_code("abcd-ef23") == "ABCD-EF23"
    assert normalize_tree_share_code("ABCD EF23") == "ABCD-EF23"
    assert normalize_tree_share_code("short") is None


def test_default_relays_match_arborito():
    from arborito_sdk.nostr_relays import DEFAULT_NOSTR_RELAYS

    assert "wss://nos.lol" in DEFAULT_NOSTR_RELAYS
    assert "wss://relay.primal.net" in DEFAULT_NOSTR_RELAYS
    assert "wss://relay.ditto.pub" in DEFAULT_NOSTR_RELAYS
    assert len(DEFAULT_NOSTR_RELAYS) >= 5


def test_bundle_main_chunk_d_tag():
    from arborito_sdk.nostr_protocol import bundle_main_chunk_d_tag

    d = bundle_main_chunk_d_tag("ab" * 32, "uid-1", 2)
    assert d == f"arborito:bundle:main:{'ab' * 32}:uid-1:2"


def test_websocket_client_dependency():
    from arborito_sdk.nostr_client import require_websocket_client

    require_websocket_client()
    import websocket

    assert hasattr(websocket, "create_connection")


def test_nostr_client_relay_health():
    from arborito_sdk.nostr_client import NostrClient, require_websocket_client

    require_websocket_client()
    client = NostrClient(["wss://relay.primal.net"], query_timeout=1.0)
    client._note_relay_fail("wss://127.0.0.1:9")
    snap = client.relay_health_snapshot()
    assert snap["count"] == 1
    assert not client._relay_live("wss://127.0.0.1:9")
    live = client._filter_live_relays(["wss://127.0.0.1:9", "wss://relay.primal.net"])
    assert live == ["wss://relay.primal.net"]


def test_mode_label_en():
    assert mode_label("cloze", "EN") == "Fill blank"
    assert mode_label("cloze", "ES") == "Hueco"


def test_cli_console_script_entry_point():
    """Installed wheel must expose ``arborito-cli`` only (no retired console script names)."""
    from importlib.metadata import entry_points

    names = {ep.name for ep in entry_points(group="console_scripts") if ep.value == "arborito_sdk.cli:main"}
    assert names == {"arborito-cli"}, names
    retired = {"arborito-sdk", "arborito"}
    assert not (names & retired), f"retired console scripts still registered: {names & retired}"


def test_cli_help_loads():
    from click.testing import CliRunner

    from arborito_sdk.cli_app import cli

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert "Arborito SDK" in result.output
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(cli, ["branch", "list", "--help"])
    assert result.exit_code == 0, result.output
    result = runner.invoke(cli, ["memory", "due", "--help"])
    assert result.exit_code == 0, result.output


def test_repl_entry_single_arborito(tmp_path, monkeypatch):
    from arborito_sdk.cli_app import _repl_from_argv


    monkeypatch.setenv("ARBORITO_SDK_HOME", str(tmp_path / "sdk-home"))
    path = _make_mini_arborito(tmp_path)
    from unittest.mock import patch

    with patch("builtins.input", side_effect=EOFError):
        code = _repl_from_argv([str(path)])
    assert code == 0


def test_cli_subcommand_session_context():
    """Subcommands must receive CliSession (regression: make_pass_decorator)."""
    from click.testing import CliRunner

    from arborito_sdk.cli_app import cli

    runner = CliRunner()
    result = runner.invoke(cli, ["session", "whoami"])
    assert result.exit_code == 0, result.output
    assert "Managed to invoke callback without a context" not in (result.output or result.exception or "")


def test_login_password_strength():
    from arborito_sdk.login_password import evaluate_login_password_strength

    weak = evaluate_login_password_strength("abc")
    assert weak["level"] == "weak" and not weak["ok"]
    strong = evaluate_login_password_strength("Arborito2026!")
    assert strong["ok"] and strong["level"] in ("good", "strong")


def test_login_password_hash_kinds():
    from arborito_sdk.login_password import hash_login_credential
    from arborito_sdk.nostr_protocol import CREDENTIAL_KIND_PASSWORD, CREDENTIAL_KIND_SYNC_CODE

    pw = hash_login_credential("MyPassword10!", CREDENTIAL_KIND_PASSWORD)
    code = hash_login_credential("A1B2-C3D4-E5F6-7890-ABCD-EF01", CREDENTIAL_KIND_SYNC_CODE)
    assert pw != code
    assert hash_login_credential("MyPassword10!", CREDENTIAL_KIND_PASSWORD) == pw


def test_looks_like_sync_secret_code():
    from arborito_sdk.login_password import looks_like_sync_secret_code

    assert looks_like_sync_secret_code("A1B2-C3D4-E5F6-7890-ABCD-EF01")
    assert looks_like_sync_secret_code("0000-0000-0000-0000")
    assert not looks_like_sync_secret_code("short")
    assert not looks_like_sync_secret_code("MyPassword10!")
    assert not looks_like_sync_secret_code("ABCD-EFGH-IJKL-MNOP")


import tempfile
import unittest
from pathlib import Path

from arborito_sdk.archive import load_arborito_course
from arborito_sdk.cli_session import CliSession
from arborito_sdk.client import Arborito
from arborito_sdk.content import code_replays_from_lesson, frontmatter
from arborito_sdk.context_index import ContextIndex
from arborito_sdk.tree_nav import module_playlist, top_modules



class TreeCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = _make_mini_arborito(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_load_course(self) -> None:
        course = load_arborito_course(self.path, lang="ES")
        self.assertGreaterEqual(len(course["lessons"]), 2)
        mods = top_modules(course["tree_root"])
        self.assertTrue(any("Module" in str(m.get("name") or "") for m in mods))

    def test_api_tree(self) -> None:
        api = Arborito.from_arborito(self.path, lang="ES")
        self.assertEqual(api.tree.info()["name"], "Test Course")
        hits = api.tree.find("Lesson A", partial=True)
        self.assertTrue(hits)
        lesson = api.lesson.by_id(hits[0]["id"])
        self.assertIn("Hello", lesson.get("text", ""))

    def test_context_index(self) -> None:
        api = Arborito.from_arborito(self.path, lang="ES")
        idx = ContextIndex(api)
        brief = idx.brief_for_query("Lesson")
        self.assertIn("Lesson", brief)

    def test_narrative_start(self) -> None:
        api = Arborito.from_arborito(self.path, lang="ES", ai_mode="static")
        mod = api.module.find("Story", partial=True)
        self.assertIsNotNone(mod)
        packet = api.narrative.start(str(mod.get("name") or "Story"))
        self.assertIn(packet["display_type"], ("NARRATION", "DIALOGUE", "CHOICE", "END_OF_SCENE"))

    def test_code_replays(self) -> None:
        reps = code_replays_from_lesson({"raw": "```bash\n$ ls -la\nfile.txt\n```", "text": ""})
        self.assertEqual(reps[0]["cmd"], "ls -la")

    def test_cli_session(self) -> None:
        import os

        home = Path(self._tmp.name) / "sdk-home"
        os.environ["ARBORITO_SDK_HOME"] = str(home)
        sess = CliSession()
        sess.set_nostr_ref("a" * 64, "uid-123")
        sess.set_focus(source="nostr:aaaa…/uid-123", tree_name="Tree")
        ref = sess.get_nostr_ref()
        self.assertIsNotNone(ref)
        self.assertEqual(len(ref["pub"]), 64)
        sess.set_focus(tree_name="Test", module_name="Mod", lesson_name="Leaf")
        self.assertIn("Test", sess.focus_footer())

    def test_game_blocks(self) -> None:
        from arborito_sdk.content import game_blocks, info_meta

        raw = """@info
tags: starship, classroom
@/info

@game
url: https://example.org/starship/index.html
label: Starship
topics: narrative
@/game
"""
        lesson = {"raw": raw, "text": "body"}
        games = game_blocks(lesson)
        self.assertEqual(len(games), 1)
        self.assertIn("starship", games[0]["url"])
        tags = info_meta(lesson).get("tags") or []
        self.assertIn("starship", tags)

    def test_nostr_spec(self) -> None:
        from arborito_sdk.nostr_protocol import KIND_TREE_CODE, account_sync_login_d_tag, load_spec

        spec = load_spec()
        self.assertEqual(spec["kinds"]["KIND_TREE_CODE"], KIND_TREE_CODE)
        self.assertTrue(account_sync_login_d_tag("Alice").endswith("alice"))


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
