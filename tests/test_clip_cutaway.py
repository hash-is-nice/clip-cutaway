import json, subprocess, sys, tempfile, unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import clip_cutaway as cw  # noqa: E402


def make_clip(folder, seconds=10):
    """A tiny vertical test clip with a tone, made with ffmpeg."""
    out = Path(folder) / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", f"color=c=black:s=1080x1920:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)],
                   check=True)
    return out


def row(start, end, kind="make", **kw):
    r = {"start": start, "end": end, "line": "a line", "show": f"show at {start}",
         "kind": kind, "why": "because"}
    r.update(kw)
    return r


class Helpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.clip = make_clip(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_free_name_adds_number(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.md"
            self.assertEqual(cw.free_name(p), p)
            p.write_text("x")
            self.assertEqual(cw.free_name(p).name, "a-2.md")
            (Path(d) / "a-2.md").write_text("x")
            self.assertEqual(cw.free_name(p).name, "a-3.md")

    def test_probe_vertical_clip(self):
        info = cw.probe(self.clip)
        self.assertEqual((info["w"], info["h"]), (1080, 1920))
        self.assertEqual(info["timebase"], 30)
        self.assertAlmostEqual(info["duration"], 10.0, delta=0.1)


class Whisper(unittest.TestCase):
    def test_parse_whisper_skips_blank(self):
        data = {"transcription": [
            {"offsets": {"from": 0, "to": 900}, "text": " [BLANK_AUDIO]"},
            {"offsets": {"from": 1200, "to": 3400}, "text": "  Hello there. "},
            {"offsets": {"from": 3400, "to": 4000}, "text": "(music)"},
            {"offsets": {"from": 4000, "to": 4500}, "text": "   "},
        ]}
        self.assertEqual(cw.parse_whisper(data), [{"start": 1.2, "end": 3.4, "text": "Hello there."}])

    def test_parse_whisper_empty(self):
        self.assertEqual(cw.parse_whisper({}), [])


class Check(unittest.TestCase):
    def test_check_errors(self):
        data = {"suggestions": [
            row(3, 2),
            row(8, 12),
            row(2, 3, kind="dance"),
            row(4, 5, kind="find", find_type="stock"),
            row(6, 7, kind="find", find_type="tv", search="x"),
        ]}
        _, errors, _ = cw.check(data, 10.0)
        self.assertEqual(len(errors), 5)
        for n in range(1, 6):
            self.assertTrue(any(f"row {n}" in e for e in errors), f"row {n} not named")

    def test_check_warnings(self):
        data = {"suggestions": [row(0.8, 2.5), row(2, 4), row(5, 5.5), row(6, 12)]}
        rows, errors, warnings = cw.check(data, 20.0)
        self.assertEqual(errors, [])
        text = " ".join(warnings)
        self.assertIn("overlap", text)
        self.assertIn("first", text)
        self.assertIn("short", text)
        self.assertIn("long", text)

    def test_check_clean(self):
        data = {"suggestions": [row(6, 8), row(2, 4, kind="find", find_type="stock", search="desk")]}
        rows, errors, warnings = cw.check(data, 10.0)
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual([r["start"] for r in rows], [2, 6])

    def test_check_no_list(self):
        _, errors, _ = cw.check({}, 10.0)
        self.assertTrue(errors)


class Links(unittest.TestCase):
    def test_links_encoded(self):
        for t in cw.FIND_TYPES:
            for label, url in cw.links(t, "pen tool & curves #design"):
                tail = url.split("://", 1)[1]
                self.assertNotIn(" ", tail)
                self.assertNotIn("#", tail)
                self.assertNotIn("& ", tail)
                self.assertIn("pen", url)

    def test_links_per_type(self):
        labels = {t: [l for l, _ in cw.links(t, "x")] for t in cw.FIND_TYPES}
        self.assertEqual(labels["stock"], ["Pexels", "Pixabay"])
        self.assertEqual(labels["image"], ["Wikimedia Commons", "Pexels"])
        self.assertEqual(labels["headline"], ["Google News"])
        self.assertEqual(labels["website"], ["Google"])
        self.assertEqual(labels["youtube"], ["YouTube"])

    def test_credit(self):
        self.assertFalse(cw.needs_credit(row(1, 2, kind="find", find_type="stock", search="x")))
        for t in ("image", "headline", "website", "youtube"):
            self.assertTrue(cw.needs_credit(row(1, 2, kind="find", find_type=t, search="x")))
        self.assertFalse(cw.needs_credit(row(1, 2, kind="film")))
        self.assertFalse(cw.needs_credit(row(1, 2, kind="make")))


INFO = {"duration": 10.0, "w": 1080, "h": 1920, "fps": 30.0, "timebase": 30, "ntsc": False,
        "rate": 48000, "channels": 2}


class Writing(unittest.TestCase):
    def rows(self):
        return [row(2, 4, kind="film", show="Hands drawing a curve on paper"),
                row(5, 7, kind="find", find_type="headline", search="AI design tools news",
                    show="A headline about AI design tools"),
                row(8, 9.5, kind="find", find_type="stock", search="designer desk",
                    show="Designer at a desk")]

    def test_md_has_rows(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x-broll.md"
            cw.write_md(Path("/v/x.mp4"), INFO, self.rows(), [], out)
            md = out.read_text()
            for r in self.rows():
                self.assertIn(cw.ts(r["start"]), md)
                self.assertIn(r["show"], md)
            self.assertIn("news.google.com", md)
            self.assertIn("pexels.com", md)
            self.assertEqual(md.count("Credit the source on screen"), 1)

    def test_md_escapes(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x-broll.md"
            cw.write_md(Path("/v/x.mp4"), INFO, [row(2, 4, show="a | b <script>", line="x | y")], [], out)
            md = out.read_text()
            self.assertNotIn("<script>", md)
            self.assertNotIn("a | b", md)

    def test_xml_parses(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x-broll.xml"
            cw.write_xml(Path("/v/x.mp4"), INFO, self.rows(), out)
            seq = ET.parse(out).getroot().find("sequence")
            markers = seq.findall("marker")
            self.assertEqual(len(markers), 3)
            self.assertEqual(int(markers[0].find("in").text), 60)
            self.assertEqual(int(markers[0].find("out").text), 120)
            self.assertEqual(markers[1].find("comment").text, "A headline about AI design tools")
            self.assertEqual(len(seq.findall("media/video/track/clipitem")), 1)

    def test_xml_escapes(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x-broll.xml"
            cw.write_xml(Path("/v/a & b.mp4"), INFO, [row(2, 4, show='Fish & chips <hot> "yes" 🐟')], out)
            m = ET.parse(out).getroot().find("sequence/marker")
            self.assertEqual(m.find("comment").text, 'Fish & chips <hot> "yes" 🐟')


class Build(unittest.TestCase):
    def test_build_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            clip = make_clip(d)
            good = Path(d) / "clip-suggestions.json"
            good.write_text(json.dumps({"video": str(clip), "suggestions": [
                row(2, 4, kind="make", show="Screen recording of the pen tool"),
                row(5, 7, kind="find", find_type="stock", search="pen on paper")]}))
            r = subprocess.run([sys.executable, str(ROOT / "clip_cutaway.py"), "build", str(good)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((Path(d) / "clip-broll.md").exists())
            self.assertTrue((Path(d) / "clip-broll.xml").exists())

            bad = Path(d) / "bad-suggestions.json"
            bad.write_text(json.dumps({"video": str(clip), "suggestions": [row(5, 3)]}))
            out = Path(d) / "badout"
            r = subprocess.run([sys.executable, str(ROOT / "clip_cutaway.py"), "build", str(bad), "--out", str(out)],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse(out.exists() and any(out.iterdir()))

    def test_build_missing_video(self):
        with tempfile.TemporaryDirectory() as d:
            j = Path(d) / "s.json"
            j.write_text(json.dumps({"video": str(Path(d) / "gone.mp4"), "suggestions": []}))
            r = subprocess.run([sys.executable, str(ROOT / "clip_cutaway.py"), "build", str(j)],
                               capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("gone.mp4", r.stderr + r.stdout)


if __name__ == "__main__":
    unittest.main()
