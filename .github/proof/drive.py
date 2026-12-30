"""Install Hermes the way a user does, optionally update it, and probe speech-to-text. Standard library only."""
import json, os, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

LEG, BASE, HEAD, BRANCH = sys.argv[1:5]
WIN = os.name == "nt"
WORK = Path(os.environ["RUNNER_TEMP"]) / "leg"
WORK.mkdir(exist_ok=True)
HOME = Path(os.environ["LOCALAPPDATA"]) / "hermes" if WIN else Path.home() / ".hermes"
TREE = HOME / "hermes-agent"
ENV = {k: v for k, v in os.environ.items() if k.upper() not in ("PSMODULEPATH", "GITHUB_TOKEN")}
ENV["PROBE_WORK"] = str(WORK)
PROBE = Path(__file__).with_name("stt_probe.py")
codes = {}


def fetch(url):
    """raw.githubusercontent.com answers 429 when many jobs start at once."""
    for attempt in range(8):
        try:
            return urllib.request.urlopen(url, timeout=60).read()
        except OSError as exc:
            print("retry", url, exc, flush=True)
            time.sleep(10 * (attempt + 1))
    raise SystemExit(f"cannot fetch {url}")


def run(name, cmd, timeout=1500):
    log = WORK / f"{name}.log"
    t = time.monotonic()
    with open(log, "wb") as out:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=ENV, cwd=WORK)
        try:
            rc = p.wait(timeout)
        except subprocess.TimeoutExpired:
            p.kill(); rc = "timeout"
    codes[name] = rc
    text = log.read_text(encoding="utf-8", errors="replace")
    print(f"##### {name}: exit {rc} in {time.monotonic() - t:.0f}s", flush=True)
    lines = text.splitlines()
    for line in [l for l in lines if l.startswith(("RESULT", "STATE", "PASSED", "FAILED"))] or lines[-25:]:
        print(line[:900], flush=True)
    if rc != 0:
        print("\n".join(lines[-40:]), flush=True)
    return text


def install(sha, branch):
    url = f"https://raw.githubusercontent.com/NousResearch/hermes-agent/{sha}/scripts/install." + ("ps1" if WIN else "sh")
    script = WORK / url.rsplit("/", 1)[1]
    script.write_bytes(fetch(url))
    if WIN:
        ps = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        cmd = [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Branch", branch, "-Commit", sha,
               "-NonInteractive", "-SkipBrowser", "-SkipComputerUse"]
    else:
        cmd = ["bash", str(script), "--branch", branch, "--commit", sha, "--non-interactive", "--skip-browser",
               "--skip-computer-use", "--no-gateway-service"]
    return run("install", cmd, 2400)


def hermes():
    names = [HOME / "bin" / "hermes.exe", TREE / ".hermes/bin/hermes.exe", HOME / "bin" / "hermes.cmd"] if WIN else [
        TREE / ".hermes/bin/hermes", Path.home() / ".local/bin/hermes", HOME / "bin/hermes"]
    found = next((str(n) for n in names if n.exists()), None) or shutil.which("hermes")
    print("hermes:", found, flush=True)
    return found


def probe(name, scenario):
    target = TREE / "stt_probe.py"
    shutil.copy(PROBE, target)
    try:
        return run(name, [hermes(), "--run-module", "stt_probe", scenario, str(CLIPS)])
    finally:
        target.unlink()


def stt(**local):
    run("config-" + "-".join(map(str, local.values())), [hermes(), "config", "set", *next(iter(local.items()))])


tar = WORK / "asr.tar.gz"
tar.write_bytes(fetch("https://codeload.github.com/NousResearch/hermes-asr/tar.gz/refs/tags/v0.1.0"))
with tarfile.open(tar) as t:
    t.extractall(WORK, filter="data")
CLIPS = next(WORK.glob("hermes-asr-*")) / "tests" / "clips"

if LEG == "fresh":
    install(HEAD, BRANCH)
    probe("tiny", "tiny")
else:
    install(BASE, "main")
    if LEG == "keep":
        run("choose", [hermes(), "config", "set", "stt.local.model", "tiny"])
    probe("before", "one")
    probe("before-again", "one")  # an on-demand Whisper install may ask for a restart first
    if LEG == "update":  # older installers never wrote a version into config.yaml
        cfg = HOME / "config.yaml"
        lines = cfg.read_text(encoding="utf-8").splitlines(True)
        cfg.write_text("".join(l for l in lines if not l.startswith("_config_version")), encoding="utf-8")
        print("unstamped:", "_config_version:" not in cfg.read_text(encoding="utf-8"), "base seeded:", "model: base" in cfg.read_text(encoding="utf-8").replace('"', ""), flush=True)
    run("update", [hermes(), "update", "--yes", "--branch", BRANCH], 2400)
    print("tree:", subprocess.run(["git", "-C", str(TREE), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(), "want", HEAD)
    if LEG == "update":
        probe("tiny", "tiny")
        import platform
        arm_windows = WIN and platform.machine().lower() == "arm64"
        run("choose", [hermes(), "config", "set", "stt.local.model", "base" if arm_windows else "tiny"])
        probe("whisper-first", "whisper")
        probe("whisper", "whisper")
    else:
        probe("whisper", "whisper")
print("SUMMARY", LEG, sys.platform, json.dumps(codes), flush=True)
sys.exit(codes.get("tiny", 0) != 0 or codes.get("whisper", 0) != 0)
