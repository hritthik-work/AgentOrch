"""Start the local AgentOrch API and chat UI using the current interpreter."""

import os
import signal
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"


def check_running(process, name):
    status = process.poll()
    if status is not None:
        raise RuntimeError(f"{name} exited with status {status}. See its logs above.")


def child_env():
    env = os.environ.copy()
    settings = dotenv_values(ROOT / ".env")
    certificate = env.get("CORPORATE_CA") or settings.get("CORPORATE_CA")
    if certificate:
        path = Path(certificate).expanduser()
        if not path.is_absolute():
            path = ROOT / path
        if not path.is_file():
            raise RuntimeError(f"CORPORATE_CA is not a readable file: {path}")
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(
                cafile=str(path)
            )
        except (OSError, ssl.SSLError) as exc:
            raise RuntimeError(
                f"CORPORATE_CA is not a readable PEM CA bundle: {path}"
            ) from exc
        for name in (
            "SSL_CERT_FILE",
            "REQUESTS_CA_BUNDLE",
            "OTEL_EXPORTER_OTLP_CERTIFICATE",
            "OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE",
        ):
            env[name] = str(path)
    return env


def frontend_env(base=None):
    env = dict(base if base is not None else os.environ)
    env["CHAINLIT_ENV_FILE"] = os.devnull
    for key in ("DATABASE_URL", "LITERAL_API_KEY"):
        env.pop(key, None)
    return env


def start(*args, env=None):
    return subprocess.Popen(
        [sys.executable, "-m", "app.process", *args], cwd=ROOT, env=env
    )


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
        env = child_env()
        api = start(
            "uvicorn", "app.main:app", "--host", HOST, "--port", "8000", env=env
        )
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
        ui = start(
            "chainlit",
            "run",
            "frontend/chainlit_app.py",
            "--host",
            HOST,
            "--port",
            "8501",
            "--headless",
            env=frontend_env(env),
        )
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
