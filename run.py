"""Start MyTV:  python run.py [--port 8787] [--host 0.0.0.0]"""
import argparse
import logging
import os
import socket
import sys
import tempfile

import uvicorn


def lan_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # sends nothing; only asks which network card would be used
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def check_data():
    """Says it plainly when the data folder can't be written, which happens easily with containers."""
    from mytv import db
    try:
        db.DATA.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=db.DATA):
            pass
    except OSError as e:
        who = f"user {os.getuid()}" if hasattr(os, "getuid") else "this user"
        sys.exit(f"MyTV can't write in its data folder {db.DATA} ({e.strerror}). Let {who} write there and start MyTV again.")


def not_hung_up(record: logging.LogRecord) -> bool:
    """Windows reports an error each time a browser closes a connection early, for example when someone changes channel."""
    gone = record.exc_info and isinstance(record.exc_info[1], (ConnectionResetError, ConnectionAbortedError))
    return not (gone and "_call_connection_lost" in record.getMessage())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="MyTV media server")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="0.0.0.0", help="use 127.0.0.1 to allow only this computer")
    ap.add_argument("--password", action="store_true", help="choose a new password for an account, when you forgot the old one")
    a = ap.parse_args()
    if a.password:
        check_data()
        from mytv import reset
        sys.exit(reset.main())
    os.environ["MYTV_HOST"] = a.host  # so the Share page can warn when phones can't get in
    os.environ["MYTV_RUNS_ON"] = str(a.port)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("asyncio").addFilter(not_hung_up)
    check_data()
    if os.environ.get("MYTV_CONTAINER") == "1":
        print(f"MyTV is starting on port {a.port}", flush=True)
        uvicorn.run("mytv.app:app", host=a.host, port=a.port, log_level="warning", timeout_graceful_shutdown=3)
        sys.exit()
    print(f"\n  MyTV is starting.\n\n  On this computer:  http://localhost:{a.port}")
    ip = lan_address()
    if a.host == "0.0.0.0" and ip:
        print(f"  Phone, TV, other:  http://{ip}:{a.port}")
    print("\n  Keep this window open. Press Ctrl+C to stop.\n")
    uvicorn.run("mytv.app:app", host=a.host, port=a.port, log_level="warning", timeout_graceful_shutdown=3)
