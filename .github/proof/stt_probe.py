"""Runs inside an installed Hermes: hermes --run-module stt_probe SCENARIO CLIPS_DIR"""
import json, os, subprocess, sys, time, wave
from pathlib import Path

what, clips = sys.argv[1], Path(sys.argv[2])
bad = []


def show(name, ok, **info):
    print("RESULT " + json.dumps({"case": name, "ok": bool(ok), **info}, ensure_ascii=True), flush=True)
    if not ok:
        bad.append(name)


def letters(t):
    return "".join(c for c in (t or "").casefold() if c.isalnum())


def close(a, b):
    from difflib import SequenceMatcher
    return round(SequenceMatcher(None, letters(a), letters(b), autojunk=False).ratio(), 3)


def say(path):
    from speech.transcription.transcriber import transcribe_audio
    t = time.monotonic()
    r = transcribe_audio(str(path))
    return r, round(time.monotonic() - t, 2)


def state():
    from importlib.util import find_spec
    from hermes_cli.config import read_raw_config
    raw = read_raw_config()
    info = {"faster_whisper": find_spec("faster_whisper") is not None, "version": raw.get("_config_version"), "stt": raw.get("stt")}
    try:
        from speech.transcription import tinyasr
        info["engine"] = str(tinyasr.engine_path())
    except ImportError:
        info["engine"] = "none in this version"
    return info


refs = {r["clip"].split(".")[0]: r["reference"] for r in json.loads((clips / "clips.json").read_text(encoding="utf-8"))}
info = state()
print("STATE", json.dumps(info), flush=True)

if what == "one":  # whatever this config runs, on one English clip
    r, s = say(clips / "en.wav")
    show("one", r["success"] and close(refs["en"], r["transcript"]) > .85, s=s, text=r["transcript"][:80], error=r.get("error"))
elif what == "whisper":
    from speech.transcription import transcriber as t
    cfg = t._load_stt_config()
    show("not tinyasr", not t._uses_tinyasr(cfg), model=cfg.get("local", {}).get("model"))
    r, s = say(clips / "en.wav")
    import platform
    model, arm = cfg.get("local", {}).get("model"), platform.machine().lower() in ("arm64", "aarch64")
    if (sys.platform == "darwin" and not arm) or (os.name == "nt" and arm and model != "base"):
        # No such Whisper exists for this machine, on main either: the error must name the way out.
        show("a clear error names tinyasr", not r["success"] and "stt.local.model tinyasr" in (r.get("error") or ""), error=r.get("error"))
    else:
        show("whisper transcribes", r["success"] and close(refs["en"], r["transcript"]) > .85, s=s, text=(r["transcript"] or "")[:80], error=r.get("error"))
elif what == "tiny":
    from speech.transcription import tinyasr, transcriber as t
    show("engine came with the install", tinyasr.engine_path() is not None, path=str(tinyasr.engine_path()))
    show("whisper is not installed", not info["faster_whisper"])
    show("this config runs tinyasr", t._uses_tinyasr(t._load_stt_config()), stt=info["stt"])
    show("status says local", t._get_provider(t._load_stt_config()) == "local")
    for c in ("en", "es", "de", "fr", "ru", "ja", "zh", "ko", "ar", "hi", "nl", "tr", "vi"):
        r, s = say(clips / f"{c}.wav")
        show(c, r["success"] and close(refs[c], r["transcript"]) > .85, match=close(refs[c], r["transcript"]), s=s, error=r.get("error"))
    work = Path(os.environ["PROBE_WORK"]) / "voice note \u00fc \u8bed\u97f3"
    work.mkdir(parents=True, exist_ok=True)
    ff = tinyasr._ffmpeg()
    for ext, args in (("ogg", ["-c:a", "libopus"]), ("m4a", ["-c:a", "aac"]), ("mp3", []), ("webm", ["-c:a", "libopus"])):
        out = work / f"clip.{ext}"
        subprocess.run([ff, "-v", "error", "-y", "-i", str(clips / "en.wav"), *args, str(out)], check=True)
        r, s = say(out)
        show(ext, r["success"] and close(refs["en"], r["transcript"]) > .85, s=s, error=r.get("error"))
    with wave.open(str(work / "silence.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(96000))
    r, s = say(work / "silence.wav")
    show("silence", not (r.get("transcript") or "").strip(), s=s, error=r.get("error"))
    (work / "broken.ogg").write_bytes(b"OggS nonsense" * 50)
    r, s = say(work / "broken.ogg")
    show("broken file is a clean error", not r["success"] and "Traceback" not in (r.get("error") or ""), error=(r.get("error") or "")[:160])
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.monotonic()
    with ThreadPoolExecutor(6) as ex:
        rs = list(ex.map(lambda _i: say(clips / "en.wav")[0], range(6)))
    show("6 at once", all(close(refs["en"], r["transcript"]) > .85 for r in rs), s=round(time.monotonic() - t0, 2))
    from speech.transcription.lease import warm_stt_provider
    w = warm_stt_provider()
    show("warm", w.get("warmed"), **{k: v for k, v in w.items() if k != "warmed"})
    files = sorted(p.name for p in tinyasr.models_dir().iterdir())
    show("no partial downloads left", not [f for f in files if f.endswith((".gz", ".part"))], files=files)
print("FAILED" if bad else "PASSED", what, bad, flush=True)
sys.exit(bool(bad))
