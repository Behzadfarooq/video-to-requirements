# video-to-requirements

A skill for Claude Code and Codex. Give it a screen recording in which someone explains what they want, and optionally your code folder. It returns a list of requirements, each with proof you can check: the exact words and their time, the frame that was on screen, and, with a code folder, whether the code already does it, with file and line.

```markdown
## 1. The total stands above the Pay button
- Said: "put the total above the Pay button" (0:05)
- Shown: `00-00-04.0.jpg` the total is above Pay
- Certainty: asked for
- Code: goes against it, `src/pay page.js:2` puts the total after the button
- Note: at 0:02 the speaker said "next to", then corrected it
```

**What the check does.** Before the agent may answer, a script goes through that list and refuses a requirement without proof, a frame that does not exist, words that are not in the transcript near the stated time, and a code line that does not exist.

**What it does not do.** It proves that the proof exists, not that the agent read it rightly, that the cited code does what the agent says, or that the transcript heard the speaker rightly. Notes are not checked. Those are yours to look at, and each requirement tells you where.

## Needs

- Claude Code or Codex.
- `ffmpeg` and `ffprobe`, version 5.1 or newer (on a Mac: `brew install ffmpeg`).
- Python 3.9 or newer, standard library only. macOS or Linux.
- A transcript: an `.srt` or `.vtt` file, which many meeting and recording apps export, or [mlx_whisper](https://pypi.org/project/mlx-whisper/) or [whisper](https://pypi.org/project/openai-whisper/) installed to make one. A recording without sound works from its pictures.

## Install

```bash
git clone https://github.com/Behzadfarooq/video-to-requirements ~/.claude/skills/video-to-requirements
mkdir -p ~/.agents/skills && ln -s ~/.claude/skills/video-to-requirements ~/.agents/skills/   # also use it from Codex
```

With Codex only, clone it to `~/.agents/skills/video-to-requirements` instead.

## Use

`/video-to-requirements` or `$video-to-requirements`, then the recording, and if you have them the code folder and the subtitle file. It writes a new folder next to the recording with `requirements.md`, `frames/` and the transcript, and changes no code. How the agent works and the whole format are in [SKILL.md](SKILL.md).

**The frames.** The script looks at the recording twice a second and keeps a picture whenever something visible changed, and at least one every 10 seconds. Each is named by its time in the recording and shows what was on screen at that moment.

Tests: `python3 -m unittest test_video` in this folder. They make their own recordings and never run speech-to-text.

**Known limits:**
- Tried so far on macOS, with made-up recordings, in both Claude Code and Codex. If a real one trips it up, please open an issue.
- Something on screen for less than half a second can fall between two pictures.
- A moving pointer or a webcam picture counts as change, so a half-hour recording can give up to 3,600 full-size pictures.
- When the sound goes on after the last picture in the file, there are no frames for that part; the last one still shows the screen.
- `mlx_whisper` uses its smallest model unless told otherwise, and small models mishear more. For a better transcript run it yourself with `--model mlx-community/whisper-large-v3-turbo -f srt` and give the file to the skill.
- With several sound tracks, only one is transcribed: the one ffmpeg picks.

## What leaves your machine

- **What stays:** the recording itself, and the frames the agent does not open. The script sends nothing. Whisper runs on your machine and only downloads its model the first time.
- **What goes to the model provider** (Anthropic for Claude Code, OpenAI for Codex, under your plan's terms): every frame the agent opens, alone or on a sheet of nine, the transcript, and the code it reads to compare. A frame shows everything that was on the screen, such as notifications, names and customer data, and nothing is removed from it. Do not use it on a recording you may not share with that provider.
