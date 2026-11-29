---
name: clip-cutaway
description: Use when someone wants B-roll ideas for a talking-head video ("clip-cutaway", "cutaway", "b-roll", "b roll finder", "what should I cut away to", "where should I add B-roll", "find b-roll for this"). Transcribes the video locally with whisper.cpp, then Claude picks the moments where a cutaway would help and says what to show (film it, make it or find it online, with search links). Writes a list and a Premiere / Final Cut XML with a marker per cutaway. Never changes the video and never uploads it.
---

# clip-cutaway

Says where to cut away from a talking head, and what to show. The video stays on this computer; Claude reads the transcript text.

## Steps

1. **Check the tools.** `ffmpeg`, `ffprobe` and `whisper-cli` must be installed, plus a whisper.cpp model (see README.md). If one is missing, say what it is and how to get it. Don't install anything without asking.
2. **Check it's the cut.** clip-cutaway should run on the finished or already-cut video, so the times match the edit. If it looks like raw footage (a camera file name like `IMG_1234.MOV`, or they mention cutting it later), say so and ask before going on.
3. **Say what will happen** in one line: it transcribes the video on this computer, Claude reads the words and suggests cutaways, and two new files appear next to it. If the video looks like client work, ask before reading the transcript.
4. **Transcribe:**
   ```
   python3 "<this skill folder>/clip_cutaway.py" transcribe "<video>"
   ```
   Add `--out DIR` to put the files somewhere else. It prints the transcript's path.
5. **Read the transcript** (`<name>-transcript.json`: `duration`, and `lines` with `start`, `end`, `text` in seconds).
6. **Write the suggestions** to `<name>-suggestions.json` in the same folder, following the rules below.
7. **Build:**
   ```
   python3 "<this skill folder>/clip_cutaway.py" build "<name>-suggestions.json"
   ```
   If it lists errors, fix the JSON and run it again. Warnings still build; fix them if they're fair.
8. **Report back** in plain words: how many cutaways, the split of film, make and find, and any warnings. Then `open -R "<name>-broll.md"` to show it in Finder (on a Mac).
9. For Premiere: File > Import the `-broll.xml`. It opens as a new sequence of the video with a marker on each cutaway (the marker's comment says what to show).

## The suggestions file

```json
{
  "video": "<the absolute path from the transcript>",
  "suggestions": [
    {
      "start": 3.2, "end": 5.6,
      "line": "the words being said here",
      "show": "Screen recording of the pen tool pulling a curve out of a straight line",
      "kind": "make",
      "why": "He's describing the pen tool; seeing it lands the point"
    },
    {
      "start": 12.0, "end": 14.5,
      "line": "...",
      "show": "A news headline about AI image tools in design studios",
      "kind": "find", "find_type": "headline", "search": "AI design tools studios",
      "why": "...",
      "source_url": "https://...", "source_name": "The Verge"
    }
  ]
}
```

- `kind`: **film** (something to shoot: hands, a desk, a place, an object), **make** (a screen recording, text on screen, a graphic, a drawing), or **find** (something that exists online).
- `find_type` (find only): `stock` (free stock clip), `image`, `headline` (a news story), `website` (a site to screen-record), `youtube` (a clip, shown with its source).
- `search` (find only): three to six words someone would type into that site.
- `source_url`, `source_name`: optional. If you have web search, look up one real source for headline, website and YouTube rows. Only the search words go online, never the video.

## Rules for good suggestions

- **Pace:** about one cutaway every 5 to 10 seconds of speech. A 45 second video gets around 5 to 8.
- **Length:** 1 to 4 seconds each. No overlaps.
- **Leave the opening alone:** nothing in the first 1.5 seconds, where the face makes the hook.
- **Be concrete.** Say exactly what's on screen ("a close-up of a pencil sketch being scanned"), never a topic ("something about drawing").
- **Tie it to the words.** Start a cutaway just as the thing it shows is said, and give the reason in `why`.
- **Mix the kinds**, so it's useful with no footage library: include film and make ideas, not only finds.
- **Rights:** find rows suggest and link; the person decides what they're allowed to use. Anything that isn't free stock gets "Credit the source on screen" in the list automatically.
- Use the `line` field for the words actually said at that moment, copied from the transcript.
