#!/usr/bin/env python3
"""
MYTH XMRig Controller — dependency-free Python wrapper for XMRig.

Python uses only its standard library. XMRig is a separate executable and
must be installed by the user from the official XMRig project.

Examples:
  python myth_xmrig.py
  python myth_xmrig.py start --pool pool.example:3333 --wallet YOUR_MONERO_ADDRESS
  python myth_xmrig.py start --pool pool.example:3333 --wallet YOUR_MONERO_ADDRESS --tls
  python myth_xmrig.py status
  python myth_xmrig.py stop

This controller does not download miners, hide processes, install persistence,
or configure startup at boot. Mining starts only after an explicit start command.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
PID_FILE = BASE / "myth_xmrig.pid"
LOG_FILE = BASE / "myth_xmrig.log"


def find_xmrig(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    env_path = os.environ.get("XMRIG_PATH")
    if env_path:
        candidates.append(env_path)
    found = shutil.which("xmrig")
    if found:
        candidates.append(found)
    candidates.extend([
        str(BASE / "xmrig"),
        str(BASE / "xmrig.exe"),
        str(BASE / "bin" / "xmrig"),
        str(BASE / "bin" / "xmrig.exe"),
    ])
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path.resolve())
    return None


def read_pid():
    try:
        return int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def process_running(pid):
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def validate_pool(pool):
    if not pool or any(ch.isspace() for ch in pool):
        raise ValueError("Enter a pool as hostname:port, for example pool.example:3333.")
    if "://" in pool or "/" in pool:
        raise ValueError("Use hostname:port only; do not include a URL scheme or path.")
    if ":" not in pool:
        raise ValueError("Pool must include a port, for example pool.example:3333.")
    host, port = pool.rsplit(":", 1)
    if not host or not port.isdigit() or not (1 <= int(port) <= 65535):
        raise ValueError("Pool host or port is invalid.")
    return pool


def validate_wallet(wallet):
    if not wallet or any(ch.isspace() for ch in wallet):
        raise ValueError("A Monero wallet address is required.")
    if wallet.lower() in {"your_wallet", "your_monero_address", "wallet"}:
        raise ValueError("Replace the example wallet placeholder with your own address.")
    return wallet


def start(args):
    xmrig = find_xmrig(args.xmrig)
    if not xmrig:
        print("XMRig executable not found.")
        print("Install XMRig from the official project, then put 'xmrig' on PATH")
        print("or pass --xmrig /full/path/to/xmrig.")
        return 2

    try:
        pool = validate_pool(args.pool)
        wallet = validate_wallet(args.wallet)
    except ValueError as exc:
        print(f"Configuration error: {exc}")
        return 2

    old_pid = read_pid()
    if process_running(old_pid):
        print(f"XMRig already appears to be running (PID {old_pid}).")
        return 1

    command = [
        xmrig,
        "--url", pool,
        "--user", wallet,
        "--pass", args.password,
        "--coin", "monero",
        "--algo", "rx/0",
        "--threads", str(args.threads),
        "--donate-level", str(args.donate_level),
        "--print-time", str(args.print_time),
    ]
    if args.tls:
        command.append("--tls")
    if args.keepalive:
        command.append("--keepalive")
    if args.no_huge_pages:
        command.append("--no-huge-pages")

    print("MYTH XMRig controller")
    print(f"Miner: {xmrig}")
    print(f"Pool: {pool}")
    print(f"Algorithm: RandomX (rx/0)")
    print(f"Threads: {args.threads}")
    print(f"TLS: {'enabled' if args.tls else 'disabled'}")
    print("Mining uses your configured pool and wallet. Pool fees/rewards vary.")
    print(f"Log: {LOG_FILE}")
    print("Starting XMRig. Press Ctrl+C to stop this controller and miner.")

    try:
        with LOG_FILE.open("a", encoding="utf-8") as log:
            log.write("\n\n=== MYTH XMRig session " + time.strftime("%Y-%m-%d %H:%M:%S") + " ===\n")
            process = subprocess.Popen(
                command,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=str(Path(xmrig).resolve().parent),
            )
            PID_FILE.write_text(str(process.pid), encoding="utf-8")
            try:
                return_code = process.wait()
                print(f"XMRig exited with code {return_code}.")
                return return_code
            except KeyboardInterrupt:
                print("\nStopping XMRig...")
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                return 0
            finally:
                try:
                    PID_FILE.unlink()
                except FileNotFoundError:
                    pass
    except OSError as exc:
        print(f"Could not launch XMRig: {exc}")
        return 2


def status():
    pid = read_pid()
    if process_running(pid):
        print(f"XMRig process appears active. PID: {pid}")
    else:
        print("XMRig is not running (or its PID file is stale).")
    print(f"Log file: {LOG_FILE}")
    if LOG_FILE.exists():
        print("Recent log output:")
        try:
            lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            print("\n".join(lines[-18:]))
        except OSError as exc:
            print(f"Could not read log: {exc}")


def stop():
    pid = read_pid()
    if not process_running(pid):
        print("No running XMRig process found from this controller.")
        try:
            PID_FILE.unlink()
        except FileNotFoundError:
            pass
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Stop signal sent to XMRig (PID {pid}).")
        for _ in range(50):
            if not process_running(pid):
                break
            time.sleep(0.1)
        if process_running(pid):
            print("Process did not exit promptly; use your system process manager if needed.")
        else:
            print("XMRig stopped.")
    except OSError as exc:
        print(f"Could not stop XMRig: {exc}")
        return 1
    finally:
        if not process_running(pid):
            try:
                PID_FILE.unlink()
            except FileNotFoundError:
                pass
    return 0


def interactive():
    """Command console with built-in command menu and guided start prompt."""
    import shlex

    def command_menu():
        print("""
+------------------------------------------------------+
|             MYTH / XMRIG COMMAND CONSOLE              |
+------------------------------------------------------+
| start       Guided start: asks for pool and wallet   |
| start ...   Start with options on the same line      |
| status      Show miner process and recent log        |
| stop        Stop the miner launched by this app      |
| config      Show current launch defaults             |
| help        Display this command menu                |
| exit        Close the command console                |
+------------------------------------------------------+
Start example:
  start --pool pool.example:3333 --wallet YOUR_XMR_ADDRESS --threads 4
Optional flags: --tls --keepalive --no-huge-pages
""")

    print("\nMYTH / XMRig Controller")
    print("Type a command below. Mining will not start until you issue 'start'.")
    command_menu()

    while True:
        try:
            line = input("MYTH[XMRig] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nConsole closed.")
            break

        if not line:
            continue

        try:
            parts = shlex.split(line)
        except ValueError as exc:
            print(f"Input error: {exc}")
            continue

        command = parts[0].lower()

        if command in ("exit", "quit"):
            print("MYTH console closed.")
            break
        elif command in ("help", "commands", "?"):
            command_menu()
        elif command == "status":
            status()
        elif command == "stop":
            stop()
        elif command == "config":
            print("Executable: XMRig found from --xmrig, XMRIG_PATH, PATH, or app folder")
            print("Algorithm: RandomX rx/0 (Monero)")
            print("Default threads: 0 (XMRig chooses)")
            print("Default TLS: off; add --tls when your pool supports TLS")
            print("Logs: myth_xmrig.log")
        elif command == "start":
            # Bare 'start' opens a guided prompt; command-line flags remain supported.
            if len(parts) == 1:
                pool = input("Pool host:port: ").strip()
                wallet = input("Monero wallet address: ").strip()
                threads_text = input("CPU threads [0 = auto]: ").strip() or "0"
                tls_text = input("Use TLS? [y/N]: ").strip().lower()
                args_list = [
                    "start", "--pool", pool, "--wallet", wallet,
                    "--threads", threads_text
                ]
                if tls_text in ("y", "yes"):
                    args_list.append("--tls")
            else:
                args_list = parts

            try:
                parsed = build_parser().parse_args(args_list)
                if parsed.command == "start":
                    if parsed.threads < 0:
                        print("Threads cannot be negative.")
                    else:
                        start(parsed)
            except SystemExit:
                print("Start command cancelled or invalid. Type help for an example.")
            except (ValueError, EOFError) as exc:
                print(f"Could not start: {exc}")
        else:
            print(f"Unknown command: {command}. Type 'help' to see available commands.")


def build_parser():
    parser = argparse.ArgumentParser(description="MYTH XMRig controller")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="show miner status and recent log")
    sub.add_parser("stop", help="stop the miner started by this controller")

    run = sub.add_parser("start", help="start XMRig with your pool and wallet")
    run.add_argument("--pool", required=True, help="Pool hostname:port")
    run.add_argument("--wallet", required=True, help="Your Monero wallet address")
    run.add_argument("--password", default="x", help="Pool password/worker string (default: x)")
    run.add_argument("--xmrig", help="Path to XMRig executable")
    run.add_argument("--threads", type=int, default=0, help="CPU threads; 0 lets XMRig decide")
    run.add_argument("--donate-level", type=int, default=1, choices=range(0, 101),
                     help="XMRig donation level (default: 1)")
    run.add_argument("--print-time", type=int, default=60,
                     help="Seconds between status prints (default: 60)")
    run.add_argument("--tls", action="store_true", help="Use TLS to the pool")
    run.add_argument("--keepalive", action="store_true", help="Enable pool keepalive")
    run.add_argument("--no-huge-pages", action="store_true",
                     help="Disable huge pages")
    return parser


def main():
    parser = build_parser()
    if len(sys.argv) == 1:
        interactive()
        return 0
    args = parser.parse_args()
    if args.command == "start":
        if args.threads < 0:
            parser.error("--threads cannot be negative")
        return start(args)
    if args.command == "status":
        status()
        return 0
    if args.command == "stop":
        return stop()
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
