"""What video.py keeps from a recording and what its check refuses. Run: python3 -m unittest test_video (in this folder).

The recordings are made here with ffmpeg: coloured screens with text that change at known times. Nothing is sent
anywhere, and no speech-to-text runs: video.py sees only ffmpeg, ffprobe and, in one test, a stand-in for Whisper.
"""
import math, os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
# (when it appears, ANSI background, text, drawn on top); red, green, yellow, blue, then a pale bar on the same blue just before the end
SCREENS = [(0, 41, "Orders", "null"), (3.2, 42, "Orders: total below Pay", "null"), (3.92, 43, "Orders: total above Pay", "null"),
           (31.36, 44, "Saved", "null"), (45.2, 44, "Saved", "drawbox=100:200:300:20:white@0.04:fill")]
SRT = """1
00:00:02,000 --> 00:00:04,000
Put the total next to the Pay button.

2
00:00:04,000 --> 00:00:07,000
No, sorry: put the total

3
00:00:07,000 --> 00:00:09,500
<i>above</i> the Pay button, that's better.

4
00:00:33,000 --> 00:00:35,000
You could add a field for gift cards, up to you.

5
00:00:40,000 --> 00:00:42,000
One day maybe a phone app.
"""
VTT = "WEBVTT\n\nNOTE made up\n\n" + SRT.replace(",000", ".000").replace(",500", ".500").replace("00:00:", "00:").replace("<i>above</i>", "<v Ada>above</v>")
GOOD = re.search(r"```markdown\n(.*?)```", (HERE / "SKILL.md").read_text(), re.S)[1]   # the format's own example, true for SRT and SCREENS


def ffmpeg(*command):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", *map(str, command)], check=True)


class Video(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.dir = Path(folder.name).resolve()
        cls.tools = cls.dir / "tools"   # the only programs video.py can find
        cls.tools.mkdir()
        for tool in ("ffmpeg", "ffprobe"):
            (cls.tools / tool).symlink_to(shutil.which(tool))
        (cls.dir / "talk.srt").write_text(SRT)
        (cls.dir / "talk.vtt").write_text(VTT)
        # one picture per screen, shown until the next: a frame rate that varies, as screen recorders write it
        playlist = "ffconcat version 1.0\n"
        for i, (start, colour, text, drawn) in enumerate(SCREENS):
            lines = ["", "  " + text] + [""] * 23
            (cls.dir / "screen.txt").write_text("\033[%d;37m" % colour + "".join(line.ljust(80) for line in lines))
            ffmpeg("-f", "tty", "-video_size", "640x400", "-chars_per_frame", 99999, "-i", cls.dir / "screen.txt", "-vf", drawn,
                   "-pix_fmt", "rgb24", "-frames:v", 1, cls.dir / f"{i}.png")
            playlist += f"file {i}.png\n" + (f"duration {SCREENS[i + 1][0] - start:.2f}\n" if i + 1 < len(SCREENS) else "")
        (cls.dir / "screens.txt").write_text(playlist)
        cls.silent = cls.record("silent.mp4", "-fps_mode", "vfr")

    @classmethod
    def record(cls, name, *options):
        ffmpeg("-f", "concat", "-i", cls.dir / "screens.txt", "-c:v", "libx264", "-pix_fmt", "yuv420p", *options, cls.dir / name)
        return cls.dir / name

    @classmethod
    def video_py(cls, *command, tools=None):
        return subprocess.run([sys.executable, "-I", HERE / "video.py", *map(str, command)], capture_output=True, text=True,
                              env={**os.environ, "PATH": str(tools or cls.tools)})

    def prepare(self, video, tools=None):
        out = Path(tempfile.mkdtemp(dir=self.dir))
        done = self.video_py("prepare", video, out, tools=tools)
        self.assertEqual(done.returncode, 0, done.stderr)
        return out, done.stdout


class Prepare(Video):
    def assert_frames_are_true(self, video, starts=0):
        """Every frame shows the screen of the time in its name, every change has a frame within half a second, and none
        is more than 10 s after the one before."""
        out, _ = self.prepare(video)
        names = sorted(f.name for f in (out / "frames").iterdir())
        times = [int(n[:2]) * 3600 + int(n[3:5]) * 60 + float(n[6:10]) - starts for n in names]
        def colours(pattern):   # the average colour of each picture
            pixels = subprocess.run(["ffmpeg", "-v", "error", "-pattern_type", "glob", "-i", pattern, "-vf", "scale=1:1:flags=area", "-f", "rawvideo",
                                     "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
            return [pixels[i:i + 3] for i in range(0, len(pixels), 3)]
        screens = colours(str(self.dir / "?.png"))
        for time, colour in zip(times, colours(str(out / "frames/*.jpg"))):
            looks_like = min(range(4), key=lambda i: math.dist(colour, screens[i]))   # the fifth is the fourth with a pale bar
            self.assertEqual(looks_like, min(3, max(i for i, screen in enumerate(SCREENS) if screen[0] <= time)), time)
        for change, *_ in SCREENS:
            self.assertTrue(any(change <= time < change + 0.5 for time in times), (change, times))
        self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), 10)

    def test_varying_frame_rate(self):
        self.assert_frames_are_true(self.silent)

    def test_steady_frame_rate(self):
        self.assert_frames_are_true(self.record("steady.mp4", "-vf", "fps=30", "-preset", "ultrafast"))

    def test_start_time_not_zero(self):
        self.assert_frames_are_true(self.record("late.mkv", "-vf", "fps=10", "-output_ts_offset", 7))

    def test_start_time_not_zero_and_not_stated(self):
        # so few pictures that ffprobe cannot tell where the file starts
        self.assert_frames_are_true(self.record("unstated.mkv", "-fps_mode", "vfr", "-preset", "ultrafast", "-output_ts_offset", 7))

    def test_picture_that_starts_after_the_sound(self):
        video = self.dir / "late_picture.mp4"
        ffmpeg("-itsoffset", 2.5, "-i", self.silent, "-f", "lavfi", "-t", 45, "-i", "sine", "-c:v", "copy", video)
        self.assert_frames_are_true(video, starts=2.5)

    def test_change_at_the_very_edge(self):
        video = self.dir / "edge.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=black:s=320x240:r=10:d=4", "-vf", "drawbox=0:0:4:240:white:fill:enable='between(t,1,2.9)'", video)
        self.assertEqual([f.name for f in sorted((self.prepare(video)[0] / "frames").iterdir())],
                         ["00-00-00.0.jpg", "00-00-01.0.jpg", "00-00-03.0.jpg"])

    def test_transcript_made_with_whisper(self):
        # A stand-in that keeps the sound it is given; the sound starts 3 s late, so 3 s of silence must come first.
        video, tools = self.dir / "Screen Recording at 3.04.05 PM.mp4", self.dir / "tools_whisper"
        ffmpeg("-i", self.silent, "-itsoffset", 3, "-f", "lavfi", "-t", 20, "-i", "sine", "-c:v", "copy", video)
        shutil.copytree(self.tools, tools, symlinks=True)
        (tools / "whisper").write_text("""#!/bin/sh
[ "$2 $3 $4" = "-f srt -o" ] && /bin/cp "$1" "$5/heard.wav" && echo made > "$5/$(/usr/bin/basename "$1" .wav).srt"
""")
        (tools / "whisper").chmod(0o755)
        out, _ = self.prepare(video, tools=tools)
        self.assertEqual((out / "transcript.srt").read_text(), "made\n")
        length = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out / "heard.wav"],
                                capture_output=True, text=True).stdout
        self.assertAlmostEqual(float(length), 23, delta=0.1)
        (tools / "whisper").write_text("#!/bin/sh\necho Skipping the file due to an error\n")   # how Whisper fails: no file, exit code 0
        self.assertRegex(self.video_py("prepare", video, self.dir / "failed", tools=tools).stderr, "made no transcript:\nSkipping the file")

    def test_says_why_there_is_no_transcript(self):
        self.assertIn("Transcript: none, the video has no sound", self.prepare(self.silent)[1])
        video = self.dir / "sound.mp4"
        ffmpeg("-i", self.silent, "-f", "lavfi", "-t", 5, "-i", "sine", "-c:v", "copy", video)
        self.assertRegex(self.prepare(video)[1], r"Transcript: none, neither .* Save the recording's subtitles as .*transcript\.srt")

    def test_refuses(self):
        used, _ = self.prepare(self.silent)
        linked = self.dir / "linked"
        linked.mkdir()
        (self.dir / "mine.srt").write_text("keep me")
        (linked / "transcript.srt").symlink_to(self.dir / "mine.srt")
        self.assertIn("use a new folder", self.video_py("prepare", self.silent, linked, "--transcript", self.dir / "talk.srt").stderr)
        self.assertEqual((self.dir / "mine.srt").read_text(), "keep me")
        for command, message in (((self.silent, used), "use a new folder"),
                                 ((self.silent, self.dir / "new", "--transcript", self.dir / "screens.txt"), "no subtitles found"),
                                 ((self.dir / "screens.srt", self.dir / "new"), "ffprobe failed")):
            done = self.video_py("prepare", *command)
            self.assertEqual(done.returncode, 1)
            self.assertIn(message, done.stderr)
            self.assertFalse((self.dir / "new").exists())


class Check(Video):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.out = {}
        for kind in ("srt", "vtt"):
            cls.out[kind] = cls.dir / kind
            cls.video_py("prepare", cls.silent, cls.out[kind], "--transcript", cls.dir / f"talk.{kind}")
        (cls.dir / "code/src").mkdir(parents=True)
        (cls.dir / "code/src/pay page.js").write_text("button()\ntotal()")
        (cls.dir / "secret.txt").write_text("one line\n")
        (cls.dir / "code/link.txt").symlink_to(cls.dir / "secret.txt")

    def check(self, requirements, kind="srt", code=True):
        (self.dir / "requirements.md").write_text(requirements)
        return self.video_py("check", self.dir / "requirements.md", self.out[kind], *(["--code", self.dir / "code"] if code else []))

    def test_accepts_true_proof(self):
        for kind, good in ("srt", GOOD), ("vtt", GOOD.replace('"that\'s better"', "“That’s better!”")):
            done = self.check(good, kind)
            self.assertEqual((done.returncode, done.stdout), (0, "OK: 2 requirement(s); every quote, frame and code line cited exists.\n"), done.stderr)

    def test_refuses_false_proof(self):
        for true, false, message in (
                ("put the total above", "put the big total above", "not in the transcript near that time"),
                ("(0:05)", "(0:15)", "not in the transcript near that time"),
                ("(0:33)", "(0:25)", "not in the transcript near that time"),
                ("that's better", "...", "not in the transcript near that time"),
                ("(0:33)", "", "Said is not"),
                ("00-00-04.0.jpg", "00-00-04.2.jpg", "no such frame: 00-00-04.2.jpg"),
                ("`00-00-04.0.jpg`", "soon after", "Shown names no `frame`"),
                ('- Said: "you could add a field for gift cards" (0:33)\n- Shown: `00-00-31.5.jpg` the saved order has no such field\n', "",
                 "2. A field for gift cards: no proof"),
                ("- Shown: `00-00-04", "* Shown: `00-00-04", "this line is not in the format"),
                ("Certainty: suggested", "Certainty: sure", "needs one Certainty line"),
                ("page.js:2", "page.js:3", "no such line in the code folder: src/pay page.js:3"),
                ("page.js:2", "page.js:0", "no such line in the code folder"),
                ("src/pay page.js:2", "src/none.js:1", "no such line in the code folder"),
                ("src/pay page.js:2", "../secret.txt:1", "no such line in the code folder"),
                ("src/pay page.js:2", str(self.dir / "secret.txt:1"), "no such line in the code folder"),
                ("src/pay page.js:2", "link.txt:1", "no such line in the code folder"),
                ("`src/pay page.js:2`", "the pay page", "needs evidence as `path:line`"),
                (', searched for "gift", "voucher" and the fields of the order form', "", "missing needs what was searched for"),
                ("- Code: missing", "- Note: missing", "needs one Code line"),
                ("## ", "", "no requirements found")):
            with self.subTest(false or true):
                self.assertIn(true, GOOD)
                done = self.check(GOOD.replace(true, false))
                self.assertEqual(done.returncode, 1)
                self.assertIn(message, done.stderr)

    def test_a_quote_is_whole_words_said_together(self):
        out = self.dir / "short"
        (out / "frames").mkdir(parents=True)
        (out / "frames/.DS_Store").write_text("")
        (out / "transcript.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nWe can't. For < 10 items, never refund. For > 10 items, refund. Ship\n\n"
                                            "2\n00:10:00,000 --> 00:10:01,000\ntoday\n")
        for proof, fine in (('- Said: "We can\'t" (0:01)', True), ('- Said: "We can" (0:01)', False), ('- Said: "For 10 items, refund" (0:01)', False),
                            ('- Said: "Ship today" (5:00)', False), ('- Said: "Ship today" (0:01)', False), ("- Shown: `.DS_Store` the screen", False)):
            (self.dir / "short.md").write_text("## One\n%s\n- Certainty: asked for\n" % proof)
            self.assertEqual(self.video_py("check", self.dir / "short.md", out).returncode, 0 if fine else 1, proof)

    def test_missing_still_has_its_lines_and_folder_checked(self):
        false = GOOD.replace('searched for "gift"', 'searched for "gift" in `none.js:80`')
        self.assertIn("no such line in the code folder: none.js:80", self.check(false).stderr)
        self.assertIn("is not a folder", self.video_py("check", self.dir / "requirements.md", self.out["srt"], "--code", self.dir / "gone").stderr)

    def test_code_lines_need_the_code_folder(self):
        done = self.check(GOOD, code=False)
        self.assertIn("add --code <folder>", done.stderr)
        without = "".join(line for line in GOOD.splitlines(True) if not line.startswith("- Code"))
        self.assertEqual(self.check(without, code=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
