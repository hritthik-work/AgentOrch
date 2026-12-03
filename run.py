"""Start the local AgentOrch API and chat UI using the current interpreter."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"


def check_running(process, name):
    status = process.poll()
    if status is not None:
        raise RuntimeError(f"{name} exited with status {status}. See its logs above.")


def frontend_env():
    env = os.environ.copy()
    env["CHAINLIT_ENV_FILE"] = os.devnull
    for key in ("DATABASE_URL", "LITERAL_API_KEY"):
        env.pop(key, None)
    return env


def start(*args, env=None):
    return subprocess.Popen([sys.executable, "-m", *args], cwd=ROOT, env=env)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    children = []
    try:
        api = start("uvicorn", "app.main:app", "--host", HOST, "--port", "8000")
        children.append(api)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            check_running(api, "API")
            try:
                with urlopen(f"http://{HOST}:8000/health", timeout=0.5) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError("API startup timed out after 30 seconds.")

        check_running(api, "API")
        ui = start("chainlit", "run", "frontend/chainlit_app.py", "--host", HOST,
                   "--port", "8501", "--headless", env=frontend_env())
        children.append(ui)
        print(f"Starting chat at http://{HOST}:8501", flush=True)
        while True:
            check_running(api, "API")
            check_running(ui, "Chainlit")
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        for process in reversed(children):
            stop(process)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    sys.exit(main())
