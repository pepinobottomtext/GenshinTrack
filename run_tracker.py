"""
Launcher unificato per GenshinTrack:
Di default avvia l'Applicazione Desktop Nativa completa (Finestra di Sistema + System Tray + OCR + HUD Overlay).
Usa `--headless` se vuoi avviare solo il demone in background e l'HUD senza la finestra desktop.
"""
import argparse
import os
import signal
import subprocess
import sys
import time


def main() -> None:
    parser = argparse.ArgumentParser(description="Avvia GenshinTrack (Desktop App + OCR + HUD Overlay)")
    parser.add_argument("--no-capture", action="store_true", help="Avvia il backend senza cattura schermo OCR")
    parser.add_argument(
        "--anchor",
        choices=["top-center", "bottom-left", "top-left", "top-right"],
        default="top-center",
        help="Posizione HUD (default: top-center)",
    )
    parser.add_argument("--lang", choices=["bilingual", "en", "it"], default="bilingual", help="Lingua HUD")
    parser.add_argument("--port", type=int, default=8000, help="Porta backend FastAPI")
    parser.add_argument("--headless", action="store_true", help="Avvia solo Backend + HUD senza finestra desktop nativa")
    args = parser.parse_args()

    if not args.headless:
        from desktop_app import main as desktop_main

        sys.argv = [sys.argv[0], "--port", str(args.port), "--anchor", args.anchor]
        if args.no_capture:
            sys.argv.append("--no-capture")
        desktop_main()
        return

    base_dir = os.path.dirname(os.path.abspath(__file__))
    python_bin = sys.executable

    backend_cmd = [python_bin, os.path.join(base_dir, "backend.py"), "--port", str(args.port)]
    if args.no_capture:
        backend_cmd.append("--no-capture")

    hud_cmd = [
        python_bin,
        os.path.join(base_dir, "overlay_adapter.py"),
    ]

    procs: list[subprocess.Popen] = []
    try:
        p_back = subprocess.Popen(backend_cmd, cwd=base_dir)
        procs.append(p_back)
        time.sleep(1.0)
        p_hud = subprocess.Popen(hud_cmd, cwd=base_dir)
        procs.append(p_hud)
        while True:
            for p in procs:
                if p.poll() is not None:
                    raise KeyboardInterrupt
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
        for p in procs:
            try:
                p.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()
