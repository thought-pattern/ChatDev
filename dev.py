"""Development commands for ChatDev 2.0 - replaces Makefile."""

import subprocess
import sys
import os
from pathlib import Path

from utils.config import get_config

_cfg = get_config()
BACKEND_PORT = _cfg.server.port
FRONTEND_PORT = _cfg.frontend.port
FRONTEND_DIR = Path(__file__).parent / "frontend"


def run(cmd, cwd=None):
    """Run a command, forwarding output to the console."""
    return subprocess.run(cmd, cwd=cwd)


def server():
    """Start the backend server with auto-reload."""
    print(f"Starting backend server on port {BACKEND_PORT}...")
    run([sys.executable, "server_main.py", "--port", str(BACKEND_PORT), "--reload"])


def client():
    """Start the frontend development server."""
    print(f"Starting frontend on port {FRONTEND_PORT}...")
    env = os.environ.copy()
    env["VITE_API_BASE_URL"] = _cfg.frontend.api_base_url
    subprocess.run(["npm", "run", "dev"], cwd=FRONTEND_DIR, shell=True, env=env)


def dev():
    """Run both backend and frontend servers in parallel."""
    workspace = sys.argv[2] if len(sys.argv) > 2 else None
    if workspace:
        print(f"Workspace override: {workspace}")
        os.environ["CHATDEV_WORKSPACE"] = workspace
    print("Starting backend and frontend servers...")
    env = os.environ.copy()
    env["VITE_API_BASE_URL"] = _cfg.frontend.api_base_url

    procs = []
    try:
        procs.append(subprocess.Popen(
            [sys.executable, "server_main.py", "--port", str(BACKEND_PORT), "--reload"],
            env=env if not workspace else {**env, "CHATDEV_WORKSPACE": workspace},
        ))
        procs.append(subprocess.Popen(
            ["npm", "run", "dev"],
            cwd=FRONTEND_DIR,
            env=env,
            shell=True,
        ))
        for p in procs:
            p.wait()
    except KeyboardInterrupt:
        print("\nShutting down...")
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait()


def stop():
    """Stop backend and frontend servers by port."""
    for port in [BACKEND_PORT, FRONTEND_PORT]:
        print(f"Stopping server on port {port}...")
        run(f"npx kill-port {port}")


def sync():
    """Sync Vue graphs to the server database."""
    run([sys.executable, "tools/sync_vuegraphs.py"])


def validate():
    """Validate all YAML configuration files."""
    run([sys.executable, "tools/validate_all_yamls.py"])


COMMANDS = {
    "dev": dev,
    "server": server,
    "client": client,
    "stop": stop,
    "sync": sync,
    "validate": validate,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print("Usage: python dev.py <command>\n")
        print("Commands:")
        for name, func in COMMANDS.items():
            print(f"  {name:<12} {func.__doc__}")
        sys.exit(0)

    cmd = sys.argv[1]
    if cmd not in COMMANDS:
        print(f"Unknown command: {cmd}")
        print(f"Available: {', '.join(COMMANDS)}")
        sys.exit(1)

    COMMANDS[cmd]()


if __name__ == "__main__":
    main()
