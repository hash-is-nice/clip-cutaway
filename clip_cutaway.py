#!/usr/bin/env python3
"""clip-cutaway: find the moments in a talking video where B-roll would help, and say what to show.

Two steps, with Claude (or you) in the middle:

  python3 clip_cutaway.py transcribe VIDEO [--model PATH] [--out DIR]
      Writes <name>-transcript.json: what's said, line by line, with times.

  (Claude reads the transcript and writes <name>-suggestions.json. See SKILL.md for the rules.)

  python3 clip_cutaway.py build SUGGESTIONS.json [--out DIR]
      Checks the suggestions, adds search links, and writes:
        <name>-broll.md    the list: time, what's said, what to show, where to find it
        <name>-broll.xml   a Premiere / Final Cut sequence of the video with a marker per suggestion

Run it on your finished cut, so the times match the video you're editing. The video is only
read: it's never changed, moved or deleted, and nothing is overwritten (a -2, -3 ... is added
if a file name is taken). Transcribing runs on your own computer with ffmpeg and whisper.cpp.
"""
import argparse, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from urllib.parse import quote, quote_plus
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent

# Rules for suggestions (seconds). The script warns when a suggestion breaks one, but still builds.
HOOK = 1.5            # keep the face on screen for the opening
MIN_LEN = 1.0         # shorter than this and nobody sees it
MAX_LEN = 4.0         # longer than this and it stops being a cutaway
KINDS = ("film", "make", "find")
FIND_TYPES = ("stock", "image", "headline", "website", "youtube")
STANDARD_FPS = [(24000 / 1001, 24, True), (24, 24, False), (25, 25, False), (30000 / 1001, 30, True),
                (30, 30, False), (50, 50, False), (60000 / 1001, 60, True), (60, 60, False)]


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def need(tool):
    if run(["which", tool]).returncode:
        sys.exit(f"clip-cutaway needs {tool}. See README.md for how to get it.")


def find_model(arg):
    if arg:
        return Path(arg).expanduser()
    if os.environ.get("CLIP_CUTAWAY_MODEL"):
        return Path(os.environ["CLIP_CUTAWAY_MODEL"]).expanduser()
    found = sorted((HERE / "models").glob("ggml-*.bin"))
    if not found:
        sys.exit("No speech model found. Put a whisper.cpp model in models/, set CLIP_CUTAWAY_MODEL, "
                 "or pass --model. See README.md.")
    return found[-1]


def probe(path):
    out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    d = json.loads(out.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        sys.exit(f"No video stream found in {Path(path).name}.")
    w, h = v.get("width", 0), v.get("height", 0)
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = rot or int((v.get("tags") or {}).get("rotate", 0) or 0)
    if abs(rot) in (90, 270):
        w, h = h, w
    num, _, den = (v.get("avg_frame_rate") or "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    real, base, ntsc = min(STANDARD_FPS, key=lambda s: abs(s[0] - fps))
    return {
        "duration": float(d.get("format", {}).get("duration", 0) or 0),
        "w": w, "h": h, "fps": real, "timebase": base, "ntsc": ntsc,
        "rate": int((a or {}).get("sample_rate", 48000)), "channels": int((a or {}).get("channels", 2)),
        "has_audio": a is not None,
    }


def free_name(path):
    if not path.exists():
        return path
    n = 2
    while True:
        p = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not p.exists():
            return p
        n += 1


def ts(t):
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:05.2f}"


# ---------- step 1: transcribe ----------

def parse_whisper(data):
    """whisper.cpp JSON to [{start, end, text}] in seconds, without [BLANK_AUDIO], (music) and the like."""
    lines = []
    for seg in data.get("transcription", []):
        t = seg.get("text", "").strip()
        if not t or re.fullmatch(r"\[.*\]|\(.*\)", t):
            continue
        o = seg.get("offsets", {})
        lines.append({"start": o.get("from", 0) / 1000, "end": o.get("to", 0) / 1000, "text": t})
    return lines


def transcribe(video, model, out_dir):
    info = probe(video)
    if not info["has_audio"]:
        sys.exit("That video has no sound, so there's nothing to listen to.")
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ar", "16000", "-ac", "1",
                 "-c:a", "pcm_s16le", str(wav)])
        if r.returncode:
            sys.exit("Couldn't read the sound from that video.")
        base = Path(tmp) / "t"
        r = run(["whisper-cli", "-m", str(model), "-l", "en", "-ml", "80", "-sow", "-oj",
                 "-of", str(base), "-f", str(wav)])
        js = base.with_suffix(".json")
        if r.returncode or not js.exists():
            sys.exit("Transcription failed:\n" + r.stderr[-800:])
        lines = parse_whisper(json.loads(js.read_text(errors="replace")))
    if not lines:
        sys.exit("No speech heard in that video.")
    out = free_name(out_dir / f"{video.stem}-transcript.json")
    out.write_text(json.dumps({"video": str(video), "duration": round(info["duration"], 3),
                               "fps": round(info["fps"], 3), "lines": lines}, indent=1, ensure_ascii=False),
                   encoding="utf-8")
    return out


# ---------- step 2: check what Claude (or you) suggested ----------

def check(data, duration):
    """Returns (rows sorted by start, errors, warnings). Errors stop the build; warnings don't."""
    rows = data.get("suggestions")
    if not isinstance(rows, list):
        return [], ['No "suggestions" list in that file.'], []
    errors, warnings, good = [], [], []
    for n, r in enumerate(rows, 1):
        bad = []
        try:
            s, e = float(r.get("start")), float(r.get("end"))
        except (TypeError, ValueError, AttributeError):
            errors.append(f"row {n}: start and end must be numbers of seconds")
            continue
        if e <= s:
            bad.append(f"ends ({e}) before it starts ({s})")
        if s < 0 or e > duration + 0.05:
            bad.append(f"runs outside the video (0 to {duration:.1f}s)")
        if r.get("kind") not in KINDS:
            bad.append(f'kind must be one of {", ".join(KINDS)}, not "{r.get("kind")}"')
        elif r.get("kind") == "find":
            if r.get("find_type") not in FIND_TYPES:
                bad.append(f'find_type must be one of {", ".join(FIND_TYPES)}, not "{r.get("find_type")}"')
            if not str(r.get("search") or "").strip():
                bad.append("a find row needs search words")
        if not str(r.get("show") or "").strip():
            bad.append("says nothing about what to show")
        if bad:
            errors.append(f"row {n}: " + "; ".join(bad))
            continue
        good.append(dict(r, start=s, end=e, n=n))
    good.sort(key=lambda r: r["start"])
    for i, r in enumerate(good):
        length = r["end"] - r["start"]
        where = f'{ts(r["start"])} ({r["show"][:40]})'
        if r["start"] < HOOK:
            warnings.append(f"{where}: starts in the first {HOOK}s, where your face should be")
        if length < MIN_LEN:
            warnings.append(f"{where}: only {length:.1f}s long, too short to register")
        if length > MAX_LEN:
            warnings.append(f"{where}: {length:.1f}s long, long for a cutaway")
        if i and r["start"] < good[i - 1]["end"]:
            warnings.append(f"{where}: overlaps the one before")
    return good, errors, warnings


def links(find_type, search):
    """Search links for a find row: [(label, url)]."""
    p, q = quote(search.strip(), safe=""), quote_plus(search.strip())
    return {
        "stock": [("Pexels", f"https://www.pexels.com/search/videos/{p}/"),
                  ("Pixabay", f"https://pixabay.com/videos/search/{p}/")],
        "image": [("Wikimedia Commons",
                   f"https://commons.wikimedia.org/w/index.php?search={q}&title=Special:MediaSearch&type=image"),
                  ("Pexels", f"https://www.pexels.com/search/{p}/")],
        "headline": [("Google News", f"https://news.google.com/search?q={q}")],
        "website": [("Google", f"https://www.google.com/search?q={q}")],
        "youtube": [("YouTube", f"https://www.youtube.com/results?search_query={q}")],
    }[find_type]


def needs_credit(r):
    """Everything found online needs its source on screen, except free stock footage."""
    return r.get("kind") == "find" and r.get("find_type") != "stock"


# ---------- step 3: write the list and the markers ----------

def label(r):
    return f'{r["kind"]} ({r["find_type"]})' if r["kind"] == "find" else r["kind"]


def md_text(s):
    return str(s).replace("|", r"\|").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ").strip()


def write_md(video, info, rows, warnings, out):
    count = {k: sum(r["kind"] == k for r in rows) for k in KINDS}
    total = sum(r["end"] - r["start"] for r in rows)
    lines = [f"# B-roll for {md_text(video.name)}", "",
             f"{len(rows)} cutaways over {ts(info['duration'])} of video, {total:.1f}s in all: "
             f"{count['film']} to film, {count['make']} to make, {count['find']} to find.", "",
             "Times are for this exact video. If you re-cut it, run clip-cutaway again.", ""]
    if warnings:
        lines += ["## Check these", ""] + [f"- {md_text(w)}" for w in warnings] + [""]
    lines += ["## Cutaways", ""]
    for r in rows:
        lines += [f"### {ts(r['start'])} to {ts(r['end'])} · {label(r)}", ""]
        if str(r.get("line") or "").strip():
            lines += [f"> “{md_text(r['line'])}”", ""]
        lines += [f"**Show:** {md_text(r['show'])}", ""]
        if str(r.get("why") or "").strip():
            lines += [f"**Why here:** {md_text(r['why'])}", ""]
        if r["kind"] == "find":
            found = [f"- [{name}]({url})" for name, url in links(r["find_type"], r["search"])]
            if r.get("source_url"):
                found.insert(0, f"- Source: [{md_text(r.get('source_name') or r['source_url'])}]({r['source_url']})")
            lines += [f"Search: *{md_text(r['search'])}*", ""] + found + [""]
        if needs_credit(r):
            lines += ["Credit the source on screen.", ""]
    out.write_text("\n".join(lines), encoding="utf-8")


def write_xml(video, info, rows, out):
    """Final Cut Pro 7 XML (xmeml): the whole video as one clip, a sequence marker per cutaway.
    Premiere: File > Import. It opens as a new sequence."""
    fps, tb, ntsc = info["fps"], info["timebase"], "TRUE" if info["ntsc"] else "FALSE"
    f = lambda t: int(round(t * fps))
    total = f(info["duration"])
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    url = "file://localhost" + quote(str(Path(video).resolve()))
    name = escape(Path(video).name)
    file_full = (f'<file id="file-1"><name>{name}</name><pathurl>{escape(url)}</pathurl>{rate}'
                 f"<duration>{total}</duration><media><video><samplecharacteristics>"
                 f"<width>{info['w']}</width><height>{info['h']}</height></samplecharacteristics></video>"
                 f"<audio><samplecharacteristics><depth>16</depth><samplerate>{info['rate']}</samplerate>"
                 f"</samplecharacteristics><channelcount>{info['channels']}</channelcount></audio></media></file>")
    common = (f"<name>{name}</name><enabled>TRUE</enabled><duration>{total}</duration>{rate}"
              f"<start>0</start><end>{total}</end><in>0</in><out>{total}</out>")
    link = ('<link><linkclipref>v0</linkclipref><mediatype>video</mediatype></link>'
            '<link><linkclipref>a0</linkclipref><mediatype>audio</mediatype>'
            '<trackindex>1</trackindex><clipindex>1</clipindex></link>')
    vclip = f'<clipitem id="v0">{common}{file_full}{link}</clipitem>'
    aclip = (f'<clipitem id="a0">{common}<file id="file-1"/><sourcetrack><mediatype>audio</mediatype>'
             f"<trackindex>1</trackindex></sourcetrack>{link}</clipitem>")
    markers = "".join(f"<marker><name>{escape(label(r))}</name><comment>{escape(str(r['show']).strip())}</comment>"
                      f"<in>{f(r['start'])}</in><out>{f(r['end'])}</out></marker>" for r in rows)
    seq = escape(Path(video).stem + " b-roll")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
           f'<sequence id="seq-1"><name>{seq}</name><duration>{total}</duration>{rate}{markers}'
           f"<media><video><format><samplecharacteristics>{rate}<width>{info['w']}</width>"
           f"<height>{info['h']}</height><pixelaspectratio>square</pixelaspectratio>"
           f"</samplecharacteristics></format><track>{vclip}</track></video>"
           f"<audio><track>{aclip}</track></audio></media></sequence></xmeml>\n")
    out.write_text(xml, encoding="utf-8")


def build(sugg, out_dir):
    try:
        data = json.loads(sugg.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit(f"Couldn't read {sugg.name}: {e}")
    video = Path(str(data.get("video") or "")).expanduser()
    if not data.get("video") or not video.is_file():
        sys.exit(f"Can't find the video this was made for: {video}. "
                 "Put it back, or fix the \"video\" path in the suggestions file.")
    info = probe(video)
    rows, errors, warnings = check(data, info["duration"])
    if errors:
        sys.exit("Nothing written. Fix these first:\n" + "\n".join(f"  {e}" for e in errors))
    if not rows:
        sys.exit("Nothing written: there are no suggestions in that file.")
    out_dir.mkdir(parents=True, exist_ok=True)
    md = free_name(out_dir / f"{video.stem}-broll.md")
    xml = free_name(out_dir / f"{video.stem}-broll.xml")
    write_md(video, info, rows, warnings, md)
    write_xml(video, info, rows, xml)
    return rows, warnings, [md, xml]


def main():
    ap = argparse.ArgumentParser(description="Find where B-roll would help in a talking video, and what to show.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("transcribe", help="write a timed transcript of the video")
    t.add_argument("video")
    t.add_argument("--model", help="whisper.cpp model file (.bin)")
    t.add_argument("--out", help="folder for the transcript (default: next to the video)")
    b = sub.add_parser("build", help="turn a suggestions file into the list and the Premiere markers")
    b.add_argument("suggestions")
    b.add_argument("--out", help="folder for the results (default: next to the suggestions file)")
    a = ap.parse_args()

    if a.cmd == "transcribe":
        video = Path(a.video).expanduser().resolve()
        if not video.is_file():
            sys.exit(f"Can't find {video}")
        for tool in ("ffmpeg", "ffprobe", "whisper-cli"):
            need(tool)
        model = find_model(a.model)
        if not model.exists():
            sys.exit(f"Speech model not found: {model}")
        out_dir = Path(a.out).expanduser().resolve() if a.out else video.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        print(f"Listening to {video.name}...")
        print(f"Transcript: {transcribe(video, model, out_dir)}")
    else:
        need("ffprobe")
        sugg = Path(a.suggestions).expanduser().resolve()
        if not sugg.is_file():
            sys.exit(f"Can't find {sugg}")
        out_dir = Path(a.out).expanduser().resolve() if a.out else sugg.parent
        rows, warnings, outputs = build(sugg, out_dir)
        print(f"Done: {len(rows)} cutaways.")
        for w in warnings:
            print(f"  check: {w}")
        for o in outputs:
            print(f"  {o}")


if __name__ == "__main__":
    main()
