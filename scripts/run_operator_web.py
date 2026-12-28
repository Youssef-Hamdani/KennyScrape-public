from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from operator_web.app import create_app  # noqa: E402


def Main() -> None:
    parser = argparse.ArgumentParser(description="Run the Scrapyard Operator web app.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    lan_ip = _guess_local_ip()
    local_url = f"http://127.0.0.1:{args.port}"
    phone_url = f"http://{lan_ip}:{args.port}"

    print("Run command: py scripts/run_operator_web.py")
    print(f"Local URL: {local_url}")
    print(f"Phone URL on same Wi-Fi: {phone_url}")
    print("Open the phone URL in Safari on your iPhone while both devices are on the same Wi-Fi.")
    print("To add it to your iPhone Home Screen: Share -> Add to Home Screen.")

    app = create_app()
    app.run(host=args.host, port=args.port, debug=False)


def _guess_local_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return str(sock.getsockname()[0])
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


if __name__ == "__main__":
    Main()
