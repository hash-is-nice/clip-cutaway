# clip-cutaway

Finds the moments in a talking-head video where B-roll would help, and says what to show. Built as a [Claude Code](https://claude.com/claude-code) skill: the script listens to the video on your computer, Claude reads what you said and suggests the cutaways.

You get two new files:

| File | What it is |
|---|---|
| `my-clip-broll.md` | the list: each cutaway's time, the words being said, what to show, and where to find it |
| `my-clip-broll.xml` | a sequence for Premiere Pro (File > Import), Final Cut or Resolve: your video with a marker on every cutaway |

Every suggestion is one of three kinds:

- **film**: something to shoot yourself (hands, a desk, a place, an object)
- **make**: a screen recording, text on screen, a graphic or a drawing
- **find**: something online (a free stock clip, an image, a news headline, a website or a YouTube clip), with search links to Pexels, Pixabay, Wikimedia Commons, Google News, Google or YouTube. Anything that isn't free stock is marked "credit the source on screen".

**Run it on your finished cut**, so the times match the edit. (Pairs well with [content-cut](https://github.com/hash-is-nice/content-cut), which takes the pauses and ums out first.)

## What stays private

The video never leaves your computer: transcribing runs locally with whisper.cpp. Claude reads the transcript text in your own Claude Code session, like anything else you show it. If Claude has web search, it may look up sources using a few search words, never the video. Prefer nothing to leave at all? Transcribe, write the suggestions file yourself, and run `build`.

## Using it

As a skill: put this folder (or a link to it) in `~/.claude/skills/clip-cutaway/` and ask Claude "find B-roll for this video".

By hand, in two steps:

```
python3 clip_cutaway.py transcribe my-clip.mp4
# write my-clip-suggestions.json (the shape is in SKILL.md)
python3 clip_cutaway.py build my-clip-suggestions.json
```

`build` checks the file first. Mistakes (a cutaway that ends before it starts, or runs past the end) stop it, with the row number. Softer problems (a cutaway in the first 1.5 seconds, one that's very short or long, two that overlap) are listed under **Check these** in the results.

## Setup

You need Python 3, ffmpeg and whisper.cpp. On a Mac with [Homebrew](https://brew.sh):

```
brew install ffmpeg whisper-cpp
```

Then download a speech model into a `models/` folder here:

```
mkdir -p models
curl -L -o models/ggml-large-v3-turbo-q5_0.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin
```

The script finds any `models/ggml-*.bin` by itself. Or use `--model PATH` or the `CLIP_CUTAWAY_MODEL` environment variable.

## Options

| Command | Option | What it does |
|---|---|---|
| `transcribe` | `--out DIR` | where the transcript goes (default: next to the video) |
| `transcribe` | `--model PATH` | which whisper.cpp model to use |
| `build` | `--out DIR` | where the results go (default: next to the suggestions file) |

The pacing rules (keep the first 1.5 seconds clear, 1 to 4 seconds per cutaway) are at the top of `clip_cutaway.py`.

## Limits

- English only for now.
- It suggests and links; it doesn't download footage or place it on your timeline.
- The XML opens as a new sequence. It can't add markers to an edit you've already made in Premiere.
- If you re-cut the video, run it again: the times belong to the exact file it read.

## Tests

```
python3 -m unittest discover -s tests -v
```

## More tools

- [content-cut](https://github.com/hash-is-nice/content-cut): takes the pauses, ums and stammers out of a talking video. Run it first, then clip-cutaway on the result.

## Licence

MIT
