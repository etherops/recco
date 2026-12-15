"""Run scripts/refresh.py weekly through a macOS launchd LaunchAgent.

    python3 scripts/schedule.py install [--weekday 1] [--hour 4] [--minute 15]
    python3 scripts/schedule.py uninstall
    python3 scripts/schedule.py status
    python3 scripts/schedule.py run          # start the job now

Weekday is launchd's: 0 and 7 are Sunday, 1 is Monday. The default is Monday 04:15.
If the Mac is asleep at that time, launchd runs the missed job when it next wakes
(several missed runs collapse into one). Output goes to data/refresh.out.log; the
last run is described in data/refresh.json.
"""
import argparse
import json
import os
import pathlib
import plistlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import paths  # noqa: E402

ROOT = paths.ROOT
SCRIPT = ROOT / "scripts" / "refresh.py"
OUT_LOG = paths.DATA / "refresh.out.log"
REPORT = paths.DATA / "refresh.json"
LABEL = "com.recco.refresh"
PLIST = pathlib.Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def validate(weekday, hour, minute):
    """Raise ValueError unless this is a launchd weekday (0-7), hour and minute."""
    for name, value, hi in (("weekday", weekday, 7), ("hour", hour, 23), ("minute", minute, 59)):
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= hi:
            raise ValueError(f"{name} must be a whole number from 0 to {hi}, not {value!r}")


def plist(weekday=1, hour=4, minute=15):
    validate(weekday, hour, minute)
    return {
        "Label": LABEL,
        "ProgramArguments": [str(pathlib.Path(sys.executable).resolve()), str(SCRIPT)],
        "WorkingDirectory": str(ROOT),
        "StartCalendarInterval": {"Weekday": weekday, "Hour": hour, "Minute": minute},
        "StandardOutPath": str(OUT_LOG),
        "StandardErrorPath": str(OUT_LOG),
        "RunAtLoad": False,
        "ProcessType": "Background",
    }


def domain():
    return f"gui/{os.getuid()}"


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install(weekday=1, hour=4, minute=15):
    job = plist(weekday, hour, minute)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    OUT_LOG.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(job))
    launchctl("bootout", f"{domain()}/{LABEL}")
    done = launchctl("bootstrap", domain(), str(PLIST))
    if done.returncode:
        raise RuntimeError(f"launchctl bootstrap failed: {done.stderr.strip() or done.returncode}")
    return describe(job["StartCalendarInterval"])


def uninstall():
    launchctl("bootout", f"{domain()}/{LABEL}")
    if PLIST.exists():
        PLIST.unlink()


def describe(when):
    return f"{DAYS[when['Weekday']]} {when['Hour']:02d}:{when['Minute']:02d}"


def status():
    lines = []
    if PLIST.exists():
        when = plistlib.loads(PLIST.read_bytes())["StartCalendarInterval"]
        loaded = launchctl("print", f"{domain()}/{LABEL}").returncode == 0
        lines.append(f"installed: weekly, {describe(when)}" + ("" if loaded else " (plist present but not loaded)"))
    else:
        lines.append("not installed")
    if REPORT.exists():
        r = json.loads(REPORT.read_text())
        libs = ", ".join(f"{c} +{d['added']}/-{d['retired']}" for c, d in r["libraries"].items()) or "none finished"
        lines.append(f"last run: {r['started']} to {r['finished']}, {'ok' if r['ok'] else 'NOT ok'}; {libs}")
        if r.get("error"):
            lines.append(f"error: {r['error']}")
    else:
        lines.append("last run: none recorded")
    return "\n".join(lines)


def run():
    done = launchctl("kickstart", f"{domain()}/{LABEL}")
    if done.returncode:
        raise RuntimeError(f"launchctl kickstart failed (is it installed?): {done.stderr.strip() or done.returncode}")


def main(argv):
    ap = argparse.ArgumentParser(description="Weekly catalog refresh through launchd.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    inst = sub.add_parser("install")
    inst.add_argument("--weekday", type=int, default=1)
    inst.add_argument("--hour", type=int, default=4)
    inst.add_argument("--minute", type=int, default=15)
    for name in ("uninstall", "status", "run"):
        sub.add_parser(name)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "install":
            print(f"installed {PLIST}: weekly, {install(args.weekday, args.hour, args.minute)}")
        elif args.cmd == "uninstall":
            uninstall()
            print("uninstalled")
        elif args.cmd == "status":
            print(status())
        else:
            run()
            print("started")
    except (ValueError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
