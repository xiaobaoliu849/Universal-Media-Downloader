"""
Unit and integration tests for playlist probing and subtitle-to-EPUB/Markdown conversion.
Run with:
    .\\.venv\\Scripts\\python.exe -m unittest tests/test_playlist_ebook.py -v
"""

import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from service.utils.subs_to_epub import (
    build_blocks,
    build_epub,
    build_markdown,
    parse_episode_meta,
    parse_srt_or_vtt,
    parse_ttml,
)
from service.tasks.downloader import (
    _get_task_download_dir,
    _parse_playlist_entry_season_ep,
    is_likely_playlist_url,
)
from service.tasks.models import Task


SAMPLE_TTML = """<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:tts="http://www.w3.org/ns/ttml#styling" xmlns:xml="http://www.w3.org/XML/1998/namespace">
  <head>
    <styling>
      <style tts:color="#ffffffff" xml:id="S3"/>
      <style tts:color="#ffff00ff" xml:id="S4"/>
      <style tts:color="#00ff00ff" xml:id="S5"/>
    </styling>
  </head>
  <body>
    <div>
      <p begin="00:00:05.000" end="00:00:07.000"><span style="S3">PHONE RINGS</span></p>
      <p begin="00:00:08.000" end="00:00:10.000"><span style="S3">PHONE RINGS</span></p>
      <p begin="00:00:11.000" end="00:00:13.500"><span style="S4">Don't want you complaining</span><br/><span style="S4">about the milk.</span><span style="S5"> Yeah, yeah.</span></p>
      <p begin="00:00:40.000" end="00:00:42.000"><span style="S4">Now...</span></p>
      <p begin="00:00:42.500" end="00:00:44.500"><span style="S4">..lose the crossbow from that.</span></p>
    </div>
  </body>
</tt>
"""

SAMPLE_VTT = """WEBVTT

00:00:01.000 --> 00:00:03.000
Hello world,

00:00:03.100 --> 00:00:05.000
this is a continuation.
"""


class TestSubsToEpub(unittest.TestCase):
    def test_ttml_speaker_split_and_continuation_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "S01E01 - Pilot [abc123].en.ttml"
            p.write_text(SAMPLE_TTML, encoding="utf-8")

            segs = parse_ttml(p)
            blocks = build_blocks(segs)

            stages = [b for b in blocks if b.kind == "stage"]
            dialogues = [b for b in blocks if b.kind == "dialogue"]
            scenes = [b for b in blocks if b.kind == "scene"]

            # Repeated PHONE RINGS within 10s should deduplicate to 1
            self.assertEqual(len(stages), 1)
            self.assertEqual(stages[0].text, "[Phone rings]")

            # Inline speaker switch should split into two separate dialogue blocks
            self.assertEqual(dialogues[0].text, "Don't want you complaining about the milk.")
            self.assertEqual(dialogues[1].text, "Yeah, yeah.")

            # BBC '...' + '..' continuation should merge cleanly
            self.assertEqual(dialogues[2].text, "Now... lose the crossbow from that.")

            # 26.5s gap should trigger a second scene break
            self.assertEqual(len(scenes), 2)

    def test_vtt_parse_and_epub_markdown_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            subs_dir = Path(tmp) / "subs"
            subs_dir.mkdir()
            (subs_dir / "S01E01 - Pilot [p001].en.ttml").write_text(SAMPLE_TTML, encoding="utf-8")
            (subs_dir / "S01E02 - Second [p002].en.vtt").write_text(SAMPLE_VTT, encoding="utf-8")

            epub_path = Path(tmp) / "Test_Show.epub"
            stats = build_epub(subs_dir, epub_path, title="Test Show", author="BBC")
            self.assertEqual(stats["episodes"], 2)
            self.assertTrue(epub_path.exists())

            # Validate EPUB ZIP & XML well-formedness
            with zipfile.ZipFile(epub_path, "r") as zf:
                infos = zf.infolist()
                self.assertEqual(infos[0].filename, "mimetype")
                self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)
                for info in infos:
                    if info.filename.endswith((".xml", ".xhtml", ".opf", ".ncx")):
                        ET.fromstring(zf.read(info.filename))

            md_path = Path(tmp) / "Test_Show.md"
            md_stats = build_markdown(subs_dir, md_path, title="Test Show")
            self.assertEqual(md_stats["episodes"], 2)
            md_text = md_path.read_text(encoding="utf-8")
            self.assertIn("Hello world, this is a continuation.", md_text)

    def test_parse_episode_meta_and_playlist_helpers(self):
        self.assertEqual(parse_episode_meta("S01E03 - The Consequences Are Mine [p0dvf0bk].en.ttml"), (1, 3, "The Consequences Are Mine"))
        self.assertTrue(is_likely_playlist_url("https://www.bbc.co.uk/iplayer/episodes/p0dvdttj/the-gold"))
        self.assertTrue(is_likely_playlist_url("https://www.youtube.com/playlist?list=PL12345"))
        self.assertFalse(is_likely_playlist_url("https://www.bbc.co.uk/iplayer/episode/p0dvdvxd"))

        self.assertEqual(_parse_playlist_entry_season_ep("Series 1: 6. I'll Be Remembered", 1), (1, 6, "I'll Be Remembered"))
        self.assertEqual(_parse_playlist_entry_season_ep("Series 2: Episode 1", 2), (2, 1, "Episode 1"))


class TestFlaskPlaylistApi(unittest.TestCase):
    def test_live_bbc_playlist_info_and_validation(self):
        import app as app_module

        client = app_module.app.test_client()

        # Validation: empty items should return 400
        bad_resp = client.post("/api/playlist_ebook", json={"title": "Empty", "items": []})
        self.assertEqual(bad_resp.status_code, 400)

        # Live BBC iPlayer playlist probe through /api/info
        resp = client.post(
            "/api/info",
            json={"url": "https://www.bbc.co.uk/iplayer/episodes/p0dvdttj/the-gold"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("is_playlist"))
        self.assertEqual(data.get("seasons"), [1, 2])
        self.assertEqual(data.get("entry_count"), 12)
        # Verify chronological sorting (first episode is Series 1 Episode 1)
        first = data["entries"][0]
        self.assertEqual(first["season"], 1)
        self.assertEqual(first["episode"], 1)

    def test_live_bbc_single_episode_subtitles_and_series_url(self):
        import app as app_module
        from service.tasks.downloader import detect_bbc_series_url

        self.assertIsNone(detect_bbc_series_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertEqual(
            detect_bbc_series_url("https://www.bbc.co.uk/iplayer/episode/p0dvdvxd"),
            "https://www.bbc.co.uk/iplayer/episodes/p0dvdttj/the-gold",
        )

        client = app_module.app.test_client()
        resp = client.post(
            "/api/info",
            json={"url": "https://www.bbc.co.uk/iplayer/episode/p0dvdvxd"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertFalse(data.get("is_playlist", False))
        self.assertIn("en", data.get("subtitles") or {})
        self.assertEqual(
            data.get("series_url"),
            "https://www.bbc.co.uk/iplayer/episodes/p0dvdttj/the-gold",
        )

    def test_get_task_download_dir_and_subdir_sanitization(self):
        class DummyManager:
            def __init__(self, d):
                self.download_dir = d

        with tempfile.TemporaryDirectory() as tmp:
            mgr = DummyManager(tmp)
            t_default = Task(id="t1", url="https://example.com/v1")
            self.assertEqual(_get_task_download_dir(mgr, t_default), tmp)

            t_sub = Task(id="t2", url="https://example.com/v2", output_subdir="The Gold/audio")
            resolved = _get_task_download_dir(mgr, t_sub)
            self.assertEqual(Path(resolved), Path(tmp) / "The Gold" / "audio")
            self.assertTrue(Path(resolved).is_dir())

            # Path traversal segments '..' must be ignored
            t_trav = Task(id="t3", url="https://example.com/v3", output_subdir="../outside/My Show")
            resolved_trav = _get_task_download_dir(mgr, t_trav)
            self.assertEqual(Path(resolved_trav), Path(tmp) / "outside" / "My Show")

    def test_playlist_download_api_merged_audio_and_also_audio(self):
        from unittest.mock import patch
        import app as app_module
        from service.tasks.manager import get_task_manager

        client = app_module.app.test_client()

        # Validation: empty items -> 400
        self.assertEqual(
            client.post("/api/playlist_download", json={"title": "Empty", "items": []}).status_code,
            400,
        )
        # Validation: invalid mode -> 400
        self.assertEqual(
            client.post(
                "/api/playlist_download",
                json={
                    "title": "Bad Mode",
                    "mode": "invalid_mode",
                    "items": [{"url": "https://www.youtube.com/watch?v=abc123", "title": "Ep1"}],
                },
            ).status_code,
            400,
        )

        tm = get_task_manager()
        created = []

        def fake_add_task(**kwargs):
            t = Task(id=f"fake-{len(created)+1}", **kwargs)
            created.append(t)
            return t

        sample_items = [
            {
                "index": 1,
                "id": "p001",
                "title": "Pilot",
                "url": "https://www.bbc.co.uk/iplayer/episode/p001",
                "season": 1,
                "episode": 1,
            },
            {
                "index": 2,
                "id": "p002",
                "title": "Second Episode",
                "url": "https://www.bbc.co.uk/iplayer/episode/p002",
                "season": 1,
                "episode": 2,
            },
        ]

        # Test merged + also_audio + subtitles -> 4 queued tasks (2 video + 2 audio)
        with patch.object(tm, "add_task", side_effect=fake_add_task):
            resp = client.post(
                "/api/playlist_download",
                json={
                    "title": "The Gold",
                    "uploader": "BBC iPlayer",
                    "mode": "merged",
                    "quality": "height<=1080",
                    "also_audio": True,
                    "sub_langs": "en.*",
                    "items": sample_items,
                },
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body["count"], 4)
        self.assertEqual(body["output_subdir"], "The Gold")
        self.assertEqual(len(created), 4)
        self.assertEqual(created[0].mode, "merged")
        self.assertEqual(created[0].quality, "height<=1080")
        self.assertEqual(created[0].title, "S01E01 - Pilot")
        self.assertEqual(created[0].output_subdir, "The Gold")
        self.assertEqual(created[0].subtitles, ["en.*"])
        self.assertEqual(created[1].mode, "audio_only")
        self.assertEqual(created[1].title, "S01E01 - Pilot (音频)")
        self.assertEqual(created[1].output_subdir, "The Gold/audio")

        # Test audio_only mode -> 2 queued tasks directly in series folder
        created.clear()
        with patch.object(tm, "add_task", side_effect=fake_add_task):
            resp2 = client.post(
                "/api/playlist_download",
                json={
                    "title": "The Gold",
                    "mode": "audio_only",
                    "items": sample_items,
                },
            )
        self.assertEqual(resp2.status_code, 200)
        body2 = resp2.get_json()
        self.assertEqual(body2["count"], 2)
        self.assertEqual(created[0].mode, "audio_only")
        self.assertEqual(created[0].output_subdir, "The Gold")
        self.assertEqual(created[0].subtitles, [])


if __name__ == "__main__":
    unittest.main()
