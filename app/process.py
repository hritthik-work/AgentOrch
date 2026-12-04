"""Run an application process with the operating system's TLS trust store."""

import runpy
import sys


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python -m app.process MODULE [ARGS...]")
    import truststore

    truststore.inject_into_ssl()
    module = sys.argv[1]
    sys.argv = sys.argv[1:]
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
