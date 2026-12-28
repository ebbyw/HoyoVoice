"""Launch from the repository root using python -m voice_lab."""
import argparse
import os
import threading
import time
import webbrowser

from werkzeug.serving import make_server
from . import HOME
from .direction import example
from .engines import MacEngines
from .server import Studio, create_app


def main():
    parser = argparse.ArgumentParser(description="HoyoVoice standalone voice comparison")
    parser.add_argument("--port", type=int, default=8471)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    studio = Studio(MacEngines(), HOME / "takes")
    with make_server("127.0.0.1", args.port, create_app(studio), threaded=True) as server:
        # Seed the comparison lab with a real locally generated example. Never autoplay.
        history = studio.snapshot()
        if not history:
            studio.start(example())
        elif any("error" in result for result in history[0]["results"].values()):
            # Preserve the earlier take if a dependency was repaired between starts.
            studio.start(history[0]["scene"])
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"HoyoVoice · Voice Lab  {url}   (Ctrl+C to stop)")
        if not args.no_browser:
            webbrowser.open(url)
        if os.environ.get("HOYOVOICE_LAB_LAUNCHER") == str(os.getppid()):
            parent = int(os.environ["HOYOVOICE_LAB_LAUNCHER"])

            def watch_launcher():
                while os.getppid() == parent:
                    time.sleep(2)
                server.shutdown()

            threading.Thread(target=watch_launcher, daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
