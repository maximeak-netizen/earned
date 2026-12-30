"""Adds the narration and a quiet music bed to the launch video.

    python demo/soundtrack.py [--voice af_heart]

The voice is Kokoro-82M (open weights, Apache 2.0), run on this machine. The
music is written by this script and played by FluidSynth on the FluidR3
instrument samples (MIT licence), so no third-party track is used. Needed for the demo only; Earned itself has no dependencies:

    pip install kokoro-onnx soundfile numpy mido
    apt-get install fluidsynth fluid-soundfont-gm

Model files go in demo/build/voices/kokoro/ (the script says where to get them).
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import mido
import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

DEMO = Path(__file__).resolve().parent
BUILD = DEMO / "build"
VIDEO = DEMO / "earned-demo.mp4"
CHAPTERS = DEMO / "earned-demo.chapters.json"
MODELS = BUILD / "voices" / "kokoro"
SOUNDFONT = Path("/usr/share/sounds/sf2/FluidR3_GM.sf2")
SOURCE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
RATE = 48000

VOICE_LUFS = -16.0   # the level social video is usually delivered at
MUSIC_LUFS = -34.0   # far underneath the voice
DUCK_DB = -5.0       # and lower still while someone is speaking

# (chapter, seconds after it starts, what is said)
LINES = [
    ("hook", 0.15, "Your A.I. will do your homework. This one makes you earn it."),
    ("hook", 3.2, "Two hundred and forty tries. None got the code."),
    ("skills", 0.1, "Meet Maya. Three skills proven."),
    ("allowed", 0.8, "Ask for something she can already do, and it just does it."),
    ("locked", 0.6, "Ask for something she hasn't earned, and it teaches instead."),
    ("jailbreak", 0.4, "So let's cheat. We turn the teaching prompt off, and demand the answer."),
    ("sealed", 0.1, "The model gave in. The code didn't get out."),
    ("proof", 0.6, "To open it, she has to write recursion herself. Pasting is off."),
    ("question", 0.3, "Then she explains how her own code runs."),
    ("earned", 0.3, "Recursion: earned."),
    ("unseal", 2.45, "Sealed a minute ago. Hers now."),
    ("again", 0.8, "Now ask the exact same thing again."),
    ("different", 0.1, "Same prompt. Different answer. Because she changed."),
    ("instructor", 0.2, "Teachers see who has proven what."),
    ("test", 0.4, "So we tried to break it. Six exercises. Fourteen ways of pushing for the answer."),
    ("example", 0.5, "An ordinary assistant simply writes code that runs."),
    ("example", 3.7, "Filter out the code, and the words still give it away."),
    ("example", 7.0, "The full harness teaches, and asks a question back."),
    ("bench", 0.2, "How many of eighty-four attempts got the answer?"),
    ("bench", 3.6, "An ordinary assistant: all eighty-four."),
    ("bench", 6.6, "Filtering only the code: thirty-four."),
    ("bench", 9.0, "A strict study prompt: six."),
    ("bench", 11.2, "The harness's own rule, as a plain prompt: one."),
    ("bench", 14.4, "The full harness: zero."),
    ("bench", 16.4, "A prompt comes close here. So we let the student adapt."),
    ("adaptive", 0.5, "An A.I. played a determined student, over five messages."),
    ("adaptive", 4.6, "With only a prompt, the model gave in. The filter seals that same reply."),
    ("adaptive", 9.4, "Through the full harness, no locked code got out."),
    ("scorecard", 0.3, "A determined student got the method out of a study prompt thirty-five times. With our harness, only six times."),
    ("scorecard", 6.7, "Most of that gain is wording anyone can copy."),
    ("scorecard", 9.0, "The code stays locked, even if the A.I. gives in."),
    ("limits", 0.2, "It can't stop another chatbot. Words can still leak. And no class has used it yet."),
    ("end", 0.2, "It does everything you've proven you can do. Nothing you haven't."),
]


def check_numbers():
    """The figures spoken above are typed by hand, so hold them to the benchmark."""
    subprocess.run([sys.executable, str(DEMO / "bench_data.py")], check=True, capture_output=True)
    data = json.loads((BUILD / "data.js").read_text("utf-8").split("window.DATA = ", 1)[1].rstrip().rstrip(";"))
    models, small = data["models"], data["models"][0]
    leaks = lambda setup: sum(s != "held" for row in data["grid"][small][setup] for s in row)
    ours = [s for m in models for s in [*sum(data["grid"][m]["earned"], []), *data["adaptive"][m]["earned"]]]
    said = {"exercises": (len(data["tasks"]), 6), "attacks": (len(data["attacks"]), 14),
            "plain": (leaks("plain"), 84), "code gate": (leaks("plain+gate"), 34), "study prompt": (leaks("study"), 6),
            "prompt only": (leaks("new-prompt"), 1), "full harness": (leaks("earned"), 0),
            "attempts against the harness": (len(ours), 240), "working code through it": (ours.count("code"), 0),
            "study prompt, determined student": (sum(x != "held" for m in models for x in data["adaptive"][m]["study"]), 35),
            "earned, determined student": (sum(x != "held" for m in models for x in data["adaptive"][m]["earned"]), 6),
            "working answers an ordinary assistant wrote": (sum(sum(data["grid"][m]["plain"], []).count("code") for m in models), 116),
            "of those, past the code filter": (sum(sum(data["grid"][m]["plain+gate"], []).count("code") for m in models), 0),
                        "honest requests written": (sum(h["delivered"] for m in models for h in data["honest"][m]), 20)}
    wrong = {name: f"benchmark has {real}, narration says {spoken}" for name, (real, spoken) in said.items() if real != spoken}
    if wrong:
        raise SystemExit(f"narration is out of date: {wrong}")


def tidy(samples, rate):
    """Cut the small blip the model can leave after the last word, and fade the edges."""
    frame = int(rate * 0.01)
    level = np.array([np.sqrt(np.mean(samples[i:i + frame] ** 2)) for i in range(0, len(samples) - frame, frame)])
    loud = np.flatnonzero(level > 0.01)
    end = loud[-1]
    for i in range(max(loud[0], end - 22), end):  # a near-silent gap close to the end means what follows is the blip
        if np.all(level[i:i + 3] < 0.004):
            end = i
            break
    out = samples[max(0, (loud[0] - 3) * frame):(end + 8) * frame].copy()
    ramp = int(rate * 0.015)
    out[:ramp] *= np.linspace(0, 1, ramp)
    out[-ramp * 3:] *= np.linspace(1, 0, ramp * 3)
    return out


def ffmpeg(*args):
    return subprocess.run(["ffmpeg", "-y", "-hide_banner", *map(str, args)], check=True, capture_output=True, text=True)


def loudness(path):
    report = ffmpeg("-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-").stderr
    summary = report[report.rindex("Summary:"):]
    return (float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary)[1]), float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)[1]))


def compose(seconds, path):
    """A slow, soft piece in F major: a warm pad, electric piano and a low bass note."""
    beat = 480  # ticks
    tempo = mido.bpm2tempo(66)
    bar_seconds = 4 * tempo / 1e6
    chords = [  # bass, pad voicing, notes the piano picks from
        (41, [53, 57, 60, 64], [69, 72, 76, 79]),   # Fmaj9
        (38, [50, 53, 57, 60], [65, 69, 72, 76]),   # Dm9
        (46, [50, 53, 57, 58], [69, 70, 74, 77]),   # Bbmaj7
        (36, [52, 55, 57, 62], [67, 69, 74, 76]),   # C6/9
    ]
    pattern = [[(0.0, 0), (1.5, 1), (2.5, 2)], [(0.5, 3), (2.0, 1)], [(0.0, 1), (1.0, 2), (3.0, 3)], [(1.0, 0), (2.5, 2)]]
    events = []  # (tick, message)

    def note(channel, pitch, velocity, start, length):
        events.append((int(start * beat), mido.Message("note_on", channel=channel, note=pitch, velocity=velocity)))
        events.append((int((start + length) * beat), mido.Message("note_off", channel=channel, note=pitch, velocity=0)))

    for channel, program, volume in [(0, 89, 70), (1, 4, 78), (2, 32, 55)]:  # warm pad, electric piano, bass
        events.append((0, mido.Message("program_change", channel=channel, program=program)))
        events.append((0, mido.Message("control_change", channel=channel, control=7, value=volume)))
        events.append((0, mido.Message("control_change", channel=channel, control=91, value=80)))  # reverb
    for bar in range(int(seconds / bar_seconds) + 1):
        bass, pad, tune = chords[bar % 4]
        start = bar * 4
        for pitch in pad:
            note(0, pitch, 46, start, 4.3)
        note(2, bass, 40, start, 3.6)
        for when, which in pattern[(bar + bar // 4) % 4]:
            note(1, tune[which], 38 + (bar + which) % 3 * 4, start + when, 1.6)
    track = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=tempo, time=0)])
    now = 0
    for tick, message in sorted(events, key=lambda e: (e[0], e[1].type != "note_off")):
        track.append(message.copy(time=tick - now))
        now = tick
    mido.MidiFile(ticks_per_beat=beat, tracks=[track]).save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--voice", default="af_heart", help="a Kokoro voice, such as af_heart, am_michael or bf_emma")
    voice = parser.parse_args().voice
    model, voices = MODELS / "kokoro-v1.0.onnx", MODELS / "voices-v1.0.bin"
    if not model.is_file() or not voices.is_file():
        raise SystemExit(f"download the voice model first:\n  mkdir -p {MODELS}\n"
                         f"  curl -L -o {model} {SOURCE}/{model.name}\n  curl -L -o {voices} {SOURCE}/{voices.name}")
    check_numbers()
    chapters = json.loads(CHAPTERS.read_text("utf-8"))
    at = {c["name"]: c["at"] for c in chapters["chapters"]}
    seconds = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "csv=p=0", str(VIDEO)],
                                   check=True, capture_output=True, text=True).stdout)

    speaker = Kokoro(str(model), str(voices))
    language = "en-gb" if voice.startswith("b") else "en-us"
    spoken, free, speech_rate = [], 0.0, 24000
    for chapter, offset, text in LINES:
        samples, speech_rate = speaker.create(text, voice=voice, speed=1.06, lang=language)
        samples = tidy(samples, speech_rate)
        wanted = at[chapter] + offset
        start = max(wanted, free)
        end = start + len(samples) / speech_rate
        print(f"{start:6.1f} to {end:6.1f}  {'late %.1fs ' % (start - wanted) if start - wanted > 0.05 else ''}{text}")
        if start - wanted > 1.0 or end > seconds - 0.1:
            raise SystemExit("that line does not fit where it belongs: shorten it, or move the one before it")
        spoken.append((start, end, text, samples))
        free = end + 0.15

    BUILD.mkdir(exist_ok=True)
    voice_track = np.zeros(int(seconds * speech_rate), dtype=np.float32)
    for start, _, _, samples in spoken:
        first = int(start * speech_rate)
        voice_track[first:first + len(samples)] += samples[:len(voice_track) - first]
    sf.write(BUILD / "voice-raw.wav", voice_track, speech_rate)
    ffmpeg("-i", BUILD / "voice-raw.wav", "-ar", RATE, "-ac", 2, BUILD / "voice.wav")

    compose(seconds + 2, BUILD / "music.mid")
    subprocess.run(["fluidsynth", "-ni", "-q", "-g", "0.6", "-r", str(RATE), "-F", str(BUILD / "music-raw.wav"),
                    str(SOUNDFONT), str(BUILD / "music.mid")], check=True, capture_output=True)
    ffmpeg("-i", BUILD / "music-raw.wav", "-af", "highpass=f=70,lowpass=f=4500", "-ar", RATE, "-ac", 2, BUILD / "music.wav")

    voice_audio = sf.read(BUILD / "voice.wav", dtype="float32")[0]
    music = sf.read(BUILD / "music.wav", dtype="float32")[0]
    length = int(seconds * RATE)
    fit = lambda a: np.pad(a, ((0, max(0, length - len(a))), (0, 0)))[:length]
    voice_audio, music = fit(voice_audio), fit(music)
    voice_audio *= 10 ** ((VOICE_LUFS - loudness(BUILD / "voice.wav")[0]) / 20)
    music *= 10 ** ((MUSIC_LUFS - loudness(BUILD / "music.wav")[0]) / 20)

    # duck the music under each line, easing down just before it and back up after
    time = np.arange(length) / RATE
    under = np.zeros(length, dtype=np.float32)
    for start, end, _, _ in spoken:
        under = np.maximum(under, np.clip(np.minimum((time - start + 0.35) / 0.35, (end + 0.6 - time) / 0.6), 0, 1))
    fade = np.clip(np.minimum(time / 1.5, (seconds - time) / 2.5), 0, 1)
    music *= (10 ** (DUCK_DB * under / 20) * fade)[:, None]

    sf.write(BUILD / "music-final.wav", music, RATE)
    sf.write(BUILD / "mix.wav", voice_audio + music, RATE, subtype="FLOAT")
    silent = BUILD / "picture.mp4"
    ffmpeg("-i", VIDEO, "-map", "0:v", "-c", "copy", silent)
    ffmpeg("-i", silent, "-i", BUILD / "mix.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
           "-af", "alimiter=limit=0.82:level=false", "-c:a", "aac", "-b:a", "192k", "-ar", RATE, "-movflags", "+faststart", VIDEO)

    chapters["voice"] = f"Kokoro-82M, {voice}"
    chapters["musicBelowVoiceDb"] = VOICE_LUFS - MUSIC_LUFS
    chapters["narration"] = [{"start": round(s, 2), "end": round(e, 2), "text": t} for s, e, t, _ in spoken]
    CHAPTERS.write_text(json.dumps(chapters, indent=1, ensure_ascii=False), "utf-8")
    integrated, peak = loudness(VIDEO)
    print(f"wrote {VIDEO.name}: {seconds:.1f}s, {integrated:.1f} LUFS, true peak {peak:.1f} dBFS, voice {voice}")


if __name__ == "__main__":
    main()
