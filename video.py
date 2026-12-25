"""video-to-requirements: the frames and words of a screen recording, and a check that the requirements drawn from it are real.

python3 -I video.py prepare <video> <out folder> [--transcript file.srt|file.vtt]
python3 -I video.py check <requirements.md> <out folder> [--code <folder>]

prepare fills the out folder with frames/HH-MM-SS.s.jpg, each named by its time in the video, and the transcript.
check reads the requirements (their format is in SKILL.md) and lists every proof that does not hold.
"""
import argparse, re, shutil, subprocess, sys, tempfile
from pathlib import Path

# Two pictures a second, each what the screen showed at that moment (round=up: never a change from just after it).
# One that looks like the last kept is dropped, but at most 19 in a row, so frames are never more than 10 s apart.
# hi=320 also keeps a pale highlight or a thin line, which mpdecimate's own setting (768) drops.
# tpad holds the last picture for half a second, or a change just before the end would fall between two frames.
# The border is there because mpdecimate does not look at the outermost pixels, where a menu bar can be.
FRAMES = "tpad=stop_mode=clone:stop_duration=0.5,fps=2:round=up,pad=iw+16:ih+16:8:8,mpdecimate=max=19:hi=320,crop=iw-16:ih-16:8:8"
NEAR = 5   # seconds a stated time may be away from the subtitle lines that hold the quote
FIELD = re.compile(r"- (Said|Shown|Certainty|Code|Note): +(.+)")
SAID = re.compile(r'["“](.+)["”] \((\d+(?::\d\d){1,2}(?:[.,]\d+)?)\)')


def stop(message):
    sys.exit("video-to-requirements: %s" % message)


def run(*command):
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        stop("%s failed:\n%s" % (Path(command[0]).name, "\n".join(done.stderr.strip().splitlines()[-5:])))
    return done.stdout


def seconds(time):
    """Of 1:02, 00:01:02.5 or 00:01:02,500."""
    total = 0
    for part in time.replace(",", ".").split(":"):
        total = total * 60 + float(part)
    return total


def subtitles(path):
    """(start, end, text) of every subtitle in an .srt or .vtt file."""
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig"))
    found = [re.search(r"([\d:]+[.,]\d+) +--> +([\d:]+[.,]\d+).*(?s:(.*))", block) for block in blocks]
    return [(seconds(m[1]), seconds(m[2]), re.sub(r"</?(?:[A-Za-z]|\d\d:)[^<>]*>", "", m[3])) for m in found if m]


def words(text):
    # "can't" is one word, not "can"; and "> 10" is not "10"
    return re.findall(r"\w+(?:['-]\w+)*|[<>=%+]", text.casefold().replace("’", "'"))


def prepare(video, out, transcript):
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            stop("%s is not installed (on a Mac: brew install ffmpeg)." % tool)
    frames = out / "frames"
    if out.exists() and any(out.iterdir()):
        stop("%s is not empty; use a new folder for each run." % out)
    if transcript and not subtitles(transcript):
        stop("no subtitles found in %s; it needs an .srt or .vtt file." % transcript)
    streams = run("ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=start_time", "-of", "csv=p=0", video)
    if "video" not in streams:
        stop("%s has no picture." % video)
    out.mkdir(parents=True, exist_ok=True)

    whisper = shutil.which("mlx_whisper") or shutil.which("whisper")
    if transcript:
        shutil.copy(transcript, out / ("transcript" + transcript.suffix))
        origin = "from %s" % transcript
    elif "audio" not in streams:
        origin = "none, the video has no sound"
    elif whisper:
        with tempfile.TemporaryDirectory() as folder:
            sound = Path(folder, "transcript.wav")   # whisper names its .srt after this file
            # silence fills the time before sound that starts late, so its times match the frames
            run("ffmpeg", "-nostdin", "-v", "error", "-i", video, "-ac", "1", "-ar", "16000",
                "-af", "aresample=async=1:first_pts=0", sound)
            said = run(whisper, sound, "-f", "srt", "-o", out)
        if not (out / "transcript.srt").exists():   # whisper ends as if all went well even when it failed
            stop("%s made no transcript:\n%s" % (whisper, said.strip()[-500:]))
        origin = "made with %s" % whisper
    else:
        origin = ("none, neither mlx_whisper nor whisper is installed. Save the recording's subtitles as "
                      "%s or .vtt (many meeting and recording apps export them)" % (out / "transcript.srt"))

    # ffmpeg counts from the start of the file; when a file does not state it, count from the first picture
    start = "setpts=PTS-STARTPTS," if "N/A" in streams else ""
    frames.mkdir()
    run("ffmpeg", "-nostdin", "-v", "error", "-i", video, "-vf", start + FRAMES, "-fps_mode", "passthrough",
        "-enc_time_base", "1:2", "-frame_pts", "1", "-q:v", "2", frames / "%d.jpg")   # named by half seconds
    for frame in list(frames.iterdir()):
        time = int(frame.stem) / 2
        frame.rename(frames / ("%02d-%02d-%04.1f.jpg" % (time // 3600, time % 3600 // 60, time % 60)))
    names = sorted(f.name for f in frames.iterdir())
    print("Frames: %d in %s, %s to %s\nTranscript: %s" % (len(names), frames, names[0], names[-1], origin))


def was_said(quote, time, spoken):
    """Whether the quoted words follow each other in the transcript without a long silence, and start near that time."""
    size = len(quote)
    return size > 0 and any([word for word, _, _ in spoken[i:i + size]] == quote
                            and spoken[i][1] - NEAR <= time <= spoken[i][2] + NEAR
                            and all(after[1] - before[2] <= NEAR for before, after in zip(spoken[i:], spoken[i + 1:i + size]))
                            for i in range(len(spoken) - size + 1))


def has_line(code, place):
    """Whether path:line is a real line of a file inside the code folder."""
    path, _, line = place.rpartition(":")
    file = (code / path).resolve()
    if not (line.isdecimal() and file.is_relative_to(code.resolve()) and file.is_file()):
        return False
    with file.open("rb") as f:
        return 1 <= int(line) <= sum(1 for _ in f)


def code_problems(lines, code):
    if not code:
        return ["its Code line was not checked; add --code <folder>"]
    status = re.match(r"(built|partly|goes against it|missing)\b", lines[0]) if len(lines) == 1 else None
    if not status:
        return ["needs one Code line that starts with built, partly, goes against it or missing"]
    if status[1] == "missing" and not re.search(r"searched for\W+\w", lines[0]):
        return ["missing needs what was searched for"]
    places = re.findall(r"`([^`]+:\d+)`" if status[1] == "missing" else r"`([^`]+)`", lines[0])
    if status[1] == "missing" and not places:
        return []
    return ["no such line in the code folder: " + p for p in places if not has_line(code, p)] if places else [
        "%s needs evidence as `path:line`" % status[1]]


def check(requirements, out, code):
    """The number of requirements, and every problem found in them."""
    if code and not code.is_dir():
        stop("%s is not a folder." % code)
    frames = {frame.name for frame in (out / "frames").glob("*.jpg") if frame.is_file()}
    spoken = [(word, start, end) for path in out.glob("transcript.*")
              for start, end, text in subtitles(path) for word in words(text)]
    _, *sections = re.split(r"^## ", requirements, flags=re.M)
    problems = [] if sections else ["no requirements found; each starts with ## and what is wanted"]
    for section in sections:
        title, *lines = section.splitlines()
        fields, wrong = {"Said": [], "Shown": [], "Certainty": [], "Code": [], "Note": []}, []
        for line in filter(str.strip, lines):
            field = FIELD.fullmatch(line.strip())
            if field:
                fields[field[1]].append(field[2])
            else:
                wrong.append("this line is not in the format: " + line)
        if not fields["Said"] + fields["Shown"]:
            wrong.append("no proof; it needs a Said or a Shown line")
        for line in fields["Said"]:
            said = SAID.fullmatch(line)
            if not said:
                wrong.append('Said is not "the exact words" (0:12): ' + line)
            elif not was_said(words(said[1]), seconds(said[2]), spoken):
                wrong.append("not in the transcript near that time: " + line)
        for line in fields["Shown"]:
            names = re.findall(r"`([^`]+)`", line)
            wrong += ["no such frame: " + name for name in names if name not in frames] if names else [
                "Shown names no `frame`: " + line]
        if fields["Certainty"] not in (["asked for"], ["suggested"], ["unclear"]):
            wrong.append("needs one Certainty line: asked for, suggested or unclear")
        if code or fields["Code"]:
            wrong += code_problems(fields["Code"], code)
        problems += ["%s: %s" % (title, problem) for problem in wrong]
    return len(sections), problems


def main():
    parser = argparse.ArgumentParser(description="Frames and words of a screen recording, and a check of the requirements drawn from it.")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("prepare", help="extract the frames and the transcript")
    command.add_argument("video", type=Path)
    command.add_argument("out", type=Path)
    command.add_argument("--transcript", type=Path, help="an .srt or .vtt file")
    command = commands.add_parser("check", help="list every proof that does not hold")
    command.add_argument("requirements", type=Path)
    command.add_argument("out", type=Path)
    command.add_argument("--code", type=Path, help="the code folder the requirements were compared with")
    given = parser.parse_args()
    try:
        if given.command == "prepare":
            prepare(given.video, given.out, given.transcript)
        else:
            count, problems = check(given.requirements.read_text(encoding="utf-8"), given.out, given.code)
            if problems:
                stop("%d problem(s)\n- %s" % (len(problems), "\n- ".join(problems)))
            print("OK: %d requirement(s); every quote, frame and code line cited exists." % count)
    except OSError as problem:
        stop(problem)


if __name__ == "__main__":
    main()
