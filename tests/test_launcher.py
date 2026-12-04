import os
import subprocess
import sys

import pytest

from run import frontend_env


@pytest.mark.parametrize("exported", [False, True])
def test_chainlit_leaves_history_to_api(tmp_path, monkeypatch, exported):
    (tmp_path / ".env").write_text("DATABASE_URL=postgresql://unused/app\n")
    monkeypatch.setenv("LITERAL_API_KEY", "unused")
    if exported:
        monkeypatch.setenv("DATABASE_URL", "postgresql://unused/exported")
    else:
        monkeypatch.delenv("DATABASE_URL", raising=False)
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from chainlit.data import get_data_layer; assert get_data_layer() is None",
        ],
        cwd=tmp_path,
        env=frontend_env(),
        check=True,
    )
    assert os.environ["LITERAL_API_KEY"] == "unused"


def test_corporate_ca_is_shared_with_both_processes(tmp_path, monkeypatch):
    import certifi
    import run

    cert = tmp_path / "corporate.pem"
    from pathlib import Path

    cert.write_bytes(Path(certifi.where()).read_bytes())
    (tmp_path / ".env").write_text("CORPORATE_CA=corporate.pem\n")
    monkeypatch.setattr(run, "ROOT", tmp_path)
    monkeypatch.delenv("CORPORATE_CA", raising=False)
    api_env = run.child_env()
    ui_env = run.frontend_env(api_env)
    for env in (api_env, ui_env):
        for key in (
            "SSL_CERT_FILE",
            "REQUESTS_CA_BUNDLE",
            "OTEL_EXPORTER_OTLP_CERTIFICATE",
            "OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE",
        ):
            assert env[key] == str(cert)


def test_missing_corporate_ca_fails_before_starting_services(tmp_path, monkeypatch):
    import run

    monkeypatch.setattr(run, "ROOT", tmp_path)
    monkeypatch.setenv("CORPORATE_CA", str(tmp_path / "missing.pem"))
    with pytest.raises(RuntimeError, match="CORPORATE_CA"):
        run.child_env()


def test_child_process_injects_truststore_before_module_import(tmp_path):
    import run

    (tmp_path / "probe_tls.py").write_text(
        "import ssl\nprint(ssl.SSLContext.__module__)\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(run.ROOT), str(tmp_path)])
    result = subprocess.run(
        [sys.executable, "-m", "app.process", "probe_tls"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip().startswith("truststore")


def test_corporate_ca_verifies_https_for_child_clients(tmp_path, monkeypatch):
    import shutil
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import run

    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("openssl is required to generate a test certificate")
    cert, ca_key = tmp_path / "ca.pem", tmp_path / "ca-key.pem"
    server_cert, key = tmp_path / "server.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-keyout",
            str(ca_key),
            "-out",
            str(cert),
            "-subj",
            "/CN=Test CA",
        ],
        check=True,
        capture_output=True,
    )
    csr = tmp_path / "server.csr"
    subprocess.run(
        [
            openssl,
            "req",
            "-new",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(csr),
            "-subj",
            "/CN=localhost",
        ],
        check=True,
        capture_output=True,
    )
    extensions = tmp_path / "extensions.cnf"
    extensions.write_text(
        "subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n"
    )
    subprocess.run(
        [
            openssl,
            "x509",
            "-req",
            "-in",
            str(csr),
            "-CA",
            str(cert),
            "-CAkey",
            str(ca_key),
            "-CAcreateserial",
            "-out",
            str(server_cert),
            "-days",
            "1",
            "-extfile",
            str(extensions),
        ],
        check=True,
        capture_output=True,
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

    server = HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(server_cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        (tmp_path / "probe_tls.py").write_text(
            "import os, httpx, requests\n"
            "url = os.environ['TEST_TLS_URL']\n"
            "assert httpx.get(url, trust_env=True).status_code == 200\n"
            "assert requests.get(url, timeout=5).status_code == 200\n"
        )
        monkeypatch.setenv("CORPORATE_CA", str(cert))
        env = run.child_env()
        env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1"
        env["PYTHONPATH"] = os.pathsep.join([str(run.ROOT), str(tmp_path)])
        env["TEST_TLS_URL"] = f"https://localhost:{server.server_port}/"
        subprocess.run(
            [sys.executable, "-m", "app.process", "probe_tls"],
            env=env,
            check=True,
            timeout=15,
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
