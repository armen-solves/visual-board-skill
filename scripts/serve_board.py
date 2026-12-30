#!/usr/bin/env python3
"""Short-lived localhost preview server for visual-board HTML files.

Serves one rendered board file strictly on loopback (127.0.0.1 or ::1),
accepts one same-origin POST /submit, writes <board>.answers.json (0600),
prints the submitted answers to stdout, and exits automatically.
Python 3 standard library only; safe under `python3 -I`.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import socket
import sys
import tempfile
import threading
import unicodedata
from urllib.parse import quote, unquote, urlsplit

DEFAULT_HOST = "127.0.0.1"
DEFAULT_MINUTES = 30.0
MAX_MINUTES = 240.0
MAX_BOARD_BYTES = 25 * 1024 * 1024
MAX_SUBMIT_BYTES = 256 * 1024
MAX_ANSWERS_CHARS = 200_000
SOCKET_TIMEOUT_SECS = 10.0
SHUTDOWN_DELAY_SECS = 0.25

CSP = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "img-src data:; "
    "connect-src 'self'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)

LINE_BREAK_RE = re.compile(r"\r\n|[\r\n\x85\u2028\u2029]")
_KEEP_CTRL_CHARS = ("\t", "\u200c", "\u200d")


def sanitize_log_line(text: str) -> str:
    """Return a single terminal-safe line with control and format characters stripped."""
    single = LINE_BREAK_RE.sub(" ", text)
    return "".join(
        ch for ch in single
        if ch in _KEEP_CTRL_CHARS or unicodedata.category(ch) not in ("Cc", "Cf", "Zl", "Zp")
    )


def safe_print_line(line: str) -> None:
    """Print one line safely even on ASCII/cp1252 or closed stdout pipes."""
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        safe = line.encode(enc, errors="backslashreplace").decode(enc, errors="replace")
        try:
            print(safe, flush=True)
        except OSError:
            pass
    except OSError:
        pass


def is_loopback_ip(raw_ip: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw_ip.strip().strip("[]"))
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def normalize_bind_host(raw_host: str) -> tuple[str, int]:
    host = raw_host.strip()
    if host.lower() == "localhost":
        return "127.0.0.1", socket.AF_INET
    stripped = host.strip("[]")
    try:
        ip = ipaddress.ip_address(stripped)
    except ValueError as exc:
        raise ValueError("Host must be a loopback address (127.0.0.1, ::1, or localhost).") from exc
    if not ip.is_loopback:
        raise ValueError("Only loopback addresses (127.0.0.1, ::1, or localhost) are allowed.")
    family = socket.AF_INET6 if isinstance(ip, ipaddress.IPv6Address) else socket.AF_INET
    return str(ip), family


def format_host_port(host: str, port: int) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]:{port}"
    return f"{host}:{port}"


def allowed_hosts_for_binding(bind_host: str, port: int) -> set[str]:
    hosts = {
        format_host_port(bind_host, port).lower(),
        f"localhost:{port}",
    }
    if bind_host == "127.0.0.1":
        hosts.add(f"127.0.0.1:{port}")
    elif bind_host == "::1":
        hosts.add(f"[::1]:{port}")
    return hosts


def validate_board_file(raw_path: str | Path) -> Path:
    path = Path(raw_path)
    if path.is_symlink():
        raise ValueError("Board file must not be a symlink.")
    if not path.exists():
        raise FileNotFoundError(f"Board file not found: {path}")
    if not path.is_file():
        raise ValueError("Board path must be a regular HTML file.")
    if path.suffix.lower() != ".html":
        raise ValueError("Board file must end with .html.")
    resolved = path.resolve(strict=True)
    if resolved.suffix.lower() != ".html":
        raise ValueError("Board file must end with .html.")
    size = resolved.stat().st_size
    if size <= 0:
        raise ValueError("Board file is empty.")
    if size > MAX_BOARD_BYTES:
        raise ValueError(f"Board file exceeds {MAX_BOARD_BYTES} byte limit.")
    return resolved


def validate_output_file(raw_path: str | Path) -> Path:
    path = Path(raw_path)
    if path.is_symlink():
        raise ValueError("Output path must not be a symlink.")
    if path.exists() and path.is_dir():
        raise ValueError("Output path must not be a directory.")
    parent = path.parent
    if parent.is_symlink():
        raise ValueError("Output parent directory must not be a symlink.")
    if not parent.exists() or not parent.is_dir():
        raise ValueError(f"Output parent directory does not exist: {parent}")
    resolved_parent = parent.resolve(strict=True)
    target = resolved_parent / path.name
    if target.is_symlink():
        raise ValueError("Output path must not be a symlink.")
    return target


def _same_path(a: Path, b: Path) -> bool:
    if a == b:
        return True
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


_WRITE_TX = threading.local()


class _SaveAborted(Exception):
    pass


def write_bytes_atomic(out_path: Path, data: bytes) -> None:
    if out_path.is_symlink():
        raise OSError("Refusing to overwrite symlink.")
    fd, tmp_name = tempfile.mkstemp(prefix=".vb-tmp-", suffix=".tmp", dir=out_path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if os.name == "posix":
            os.chmod(tmp_name, 0o600)
        tx = getattr(_WRITE_TX, "commit", None)
        if tx is None:
            os.replace(tmp_name, out_path)
        else:
            tx(tmp_name, out_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_answers_atomic(out_path: Path, payload: dict) -> None:
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    write_bytes_atomic(out_path, data)


def match_served_path(raw_url_path: str, expected_name: str, *, allow_query: bool = False) -> bool:
    if not isinstance(raw_url_path, str) or not raw_url_path:
        return False
    try:
        sp = urlsplit(raw_url_path)
    except ValueError:
        return False
    if sp.scheme or sp.netloc or sp.fragment or "#" in raw_url_path:
        return False
    if not allow_query and (sp.query or "?" in raw_url_path):
        return False
    raw = raw_url_path.split("?", 1)[0] if allow_query else raw_url_path
    if not raw.startswith("/") or raw.startswith("//") or "\\" in raw or "\x00" in raw:
        return False
    lower_raw = raw.lower()
    if "%2f" in lower_raw or "%5c" in lower_raw or "%00" in lower_raw:
        return False
    if ".." in raw.split("/"):
        return False
    decoded = unquote(raw)
    if "\\" in decoded or "\x00" in decoded or ".." in decoded.split("/"):
        return False
    return decoded == "/" + expected_name


class LocalBoardServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True
    block_on_close = False

    def __init__(self, server_address, handler_cls, *, address_family=socket.AF_INET):
        self.address_family = address_family
        self._in_serve_forever = False
        self.shutdown_requested = False
        super().__init__(server_address, handler_cls)

    def serve_forever(self, poll_interval: float = 0.5) -> None:
        self._in_serve_forever = True
        try:
            if self.shutdown_requested:
                return
            super().serve_forever(poll_interval=poll_interval)
        finally:
            self._in_serve_forever = False


class BoardHandler(BaseHTTPRequestHandler):
    server_version = "VisualBoardLocal/1.1"
    sys_version = ""

    def setup(self) -> None:
        super().setup()
        self.request.settimeout(SOCKET_TIMEOUT_SECS)

    def _send_text(self, code: int, msg: str) -> None:
        body = (msg + "\n").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _send_json(self, code: int, obj: dict) -> None:
        body = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        self.close_connection = True

    def _check_loopback_and_host(self) -> tuple[bool, str | None, str]:
        client_ip = self.client_address[0] if self.client_address else ""
        if not is_loopback_ip(client_ip):
            return False, "Non-loopback clients are blocked.", ""
        if self.request_version == "HTTP/0.9" or not hasattr(self.headers, "get_all"):
            self.request_version = "HTTP/1.0"
            return False, "Host not allowed.", ""
        host_vals = self.headers.get_all("Host") or []
        if len(host_vals) != 1:
            return False, "Host not allowed.", ""
        host_hdr = host_vals[0].strip()
        if not host_hdr or host_hdr.lower() not in self.server.allowed_hosts:
            return False, "Host not allowed.", ""
        return True, None, host_hdr

    def _check_same_origin(self, host_hdr: str) -> tuple[bool, str | None]:
        sfs_vals = self.headers.get_all("Sec-Fetch-Site")
        if sfs_vals is not None:
            if len(sfs_vals) != 1 or sfs_vals[0].strip().lower() != "same-origin":
                return False, "Cross-site requests are blocked."
        origin_vals = self.headers.get_all("Origin") or []
        if len(origin_vals) != 1:
            return False, "Missing or duplicate Origin header."
        origin = origin_vals[0].strip()
        if not origin or "?" in origin or "#" in origin:
            return False, "Invalid Origin header."
        try:
            sp = urlsplit(origin)
        except ValueError:
            return False, "Invalid Origin header."
        if (
            sp.scheme.lower() != "http"
            or sp.netloc.lower() != host_hdr.lower()
            or sp.path not in ("", "/")
            or sp.query
            or sp.fragment
        ):
            return False, "Origin mismatch."
        ref_vals = self.headers.get_all("Referer")
        if ref_vals is not None:
            if len(ref_vals) != 1:
                return False, "Duplicate Referer header."
            ref = ref_vals[0].strip()
            if not ref:
                return False, "Referer mismatch."
            try:
                rp = urlsplit(ref)
            except ValueError:
                return False, "Invalid Referer header."
            if rp.scheme.lower() != "http" or rp.netloc.lower() != host_hdr.lower():
                return False, "Referer mismatch."
        return True, None

    def _raw_request_target(self) -> str:
        parts = (self.requestline or "").split()
        return parts[1] if len(parts) >= 2 else self.path

    def _serve_board(self) -> None:
        ok, err, _ = self._check_loopback_and_host()
        if not ok:
            self._send_text(403, err or "Forbidden")
            return
        if not match_served_path(self._raw_request_target(), self.server.board_name, allow_query=True):
            self._send_text(404, "Not found")
            return
        data = self.server.board_bytes
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        self.close_connection = True

    def do_GET(self) -> None:
        self._serve_board()

    def do_HEAD(self) -> None:
        self._serve_board()

    def do_POST(self) -> None:
        if self._raw_request_target() != "/submit":
            self._send_text(405, "Method not allowed")
            return
        ok_host, err_host, host_hdr = self._check_loopback_and_host()
        if not ok_host:
            self._send_json(403, {"ok": False, "error": err_host})
            return
        ok_origin, err_origin = self._check_same_origin(host_hdr)
        if not ok_origin:
            self._send_json(403, {"ok": False, "error": err_origin})
            return
        if self.headers.get_all("Transfer-Encoding") is not None:
            self._send_json(400, {"ok": False, "error": "Transfer-Encoding not supported."})
            return
        ctype_vals = self.headers.get_all("Content-Type") or []
        if len(ctype_vals) > 1:
            self._send_json(400, {"ok": False, "error": "Duplicate Content-Type."})
            return
        ctype = (ctype_vals[0] if ctype_vals else "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json(415, {"ok": False, "error": "Expected application/json."})
            return

        cl_values = self.headers.get_all("Content-Length") or []
        if len(cl_values) != 1:
            self._send_json(400, {"ok": False, "error": "Missing or duplicate Content-Length."})
            return
        raw_cl = cl_values[0].strip()
        if not raw_cl or not raw_cl.isascii() or not raw_cl.isdigit():
            self._send_json(400, {"ok": False, "error": "Invalid Content-Length."})
            return
        length = int(raw_cl)
        if length <= 0:
            self._send_json(400, {"ok": False, "error": "Missing request body."})
            return
        if length > MAX_SUBMIT_BYTES:
            self._send_json(413, {"ok": False, "error": "Submission too large."})
            return

        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                self._send_json(400, {"ok": False, "error": "Incomplete request body."})
                return
            body = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"ok": False, "error": "Invalid JSON body."})
            return
        if not isinstance(body, dict):
            self._send_json(400, {"ok": False, "error": "JSON body must be an object."})
            return

        answers = body.get("answers")
        if not isinstance(answers, str) or not answers.strip():
            self._send_json(400, {"ok": False, "error": "No answers supplied."})
            return
        if len(answers) > MAX_ANSWERS_CHARS:
            self._send_json(413, {"ok": False, "error": "Answers text too long."})
            return

        raw_path = body.get("path")
        if not isinstance(raw_path, str) or not match_served_path(raw_path, self.server.board_name):
            self._send_json(403, {"ok": False, "error": "Invalid board path."})
            return

        board_title = body.get("board")
        board_name = (
            sanitize_log_line(board_title).strip()[:200]
            if isinstance(board_title, str) and board_title.strip()
            else self.server.board_path.stem
        )

        try:
            answers.encode("utf-8")
            board_name.encode("utf-8")
        except UnicodeEncodeError:
            self._send_json(400, {"ok": False, "error": "Invalid Unicode characters."})
            return

        with self.server.commit_lock:
            aborted = self.server.aborted
        if aborted:
            self._send_json(503, {"ok": False, "error": "Server stopped before save completed. Use Copy Reply."})
            return

        already_submitted = False
        with self.server.submit_lock:
            if self.server.submitted:
                already_submitted = True
            else:
                self.server.submitted = True
        if already_submitted:
            self._send_json(409, {"ok": False, "error": "Already submitted."})
            return

        now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        saved_name = None
        committed = False

        def _commit_and_log(tmp_name: str | None = None, dest_path: Path | None = None) -> None:
            nonlocal committed
            with self.server.commit_lock:
                if self.server.aborted:
                    raise _SaveAborted()
                if tmp_name is not None and dest_path is not None:
                    os.replace(tmp_name, dest_path)
                committed = True
                self.server.submitted_answers = answers
                self.server.save_committed = True
                self.server.exit_reason = "submitted"
                if self.server.answers_out is not None:
                    safe_print_line(f"SUBMITTED_FILE: {sanitize_log_line(str(self.server.answers_out))}")
                safe_print_line(f"SUBMITTED_ANSWERS: {sanitize_log_line(answers)}")

        if self.server.answers_out is not None:
            record = {
                "board": board_name,
                "board_file": self.server.board_name,
                "submitted_utc": now_utc,
                "answers": answers,
            }
            _WRITE_TX.commit = _commit_and_log
            try:
                write_answers_atomic(self.server.answers_out, record)
            except _SaveAborted:
                with self.server.submit_lock:
                    self.server.submitted = False
                self._send_json(503, {"ok": False, "error": "Server stopped before save completed. Use Copy Reply."})
                return
            except UnicodeEncodeError:
                if not committed:
                    with self.server.submit_lock:
                        self.server.submitted = False
                    self._send_json(400, {"ok": False, "error": "Invalid Unicode characters."})
                    return
            except OSError:
                if not committed:
                    with self.server.submit_lock:
                        self.server.submitted = False
                    self._send_json(500, {"ok": False, "error": "Could not save answers file. Use Copy Reply."})
                    return
            finally:
                _WRITE_TX.commit = None
            saved_name = self.server.answers_out.name

        if not committed:
            try:
                _commit_and_log()
            except _SaveAborted:
                with self.server.submit_lock:
                    self.server.submitted = False
                self._send_json(503, {"ok": False, "error": "Server stopped before save completed. Use Copy Reply."})
                return
            except (UnicodeEncodeError, OSError):
                if not committed:
                    with self.server.submit_lock:
                        self.server.submitted = False
                    self._send_json(500, {"ok": False, "error": "Could not record submission. Use Copy Reply."})
                    return

        resp = {
            "ok": True,
            "status": "submitted",
            "saved": saved_name,
            "message": "Sent to agent. You can close this page.",
        }
        try:
            self._send_json(200, resp)
        finally:
            threading.Timer(self.server.shutdown_delay, self.server.shutdown_async).start()

    def do_PUT(self) -> None:
        self._send_text(405, "Method not allowed")

    def do_DELETE(self) -> None:
        self._send_text(405, "Method not allowed")

    def do_PATCH(self) -> None:
        self._send_text(405, "Method not allowed")

    def do_OPTIONS(self) -> None:
        self._send_text(405, "Method not allowed")

    def log_message(self, format: str, *args) -> None:
        return


def create_server(
    board_path: str | Path,
    *,
    host: str = DEFAULT_HOST,
    port: int = 0,
    answers_out: str | Path | None = None,
    no_save: bool = False,
    shutdown_delay: float = SHUTDOWN_DELAY_SECS,
) -> tuple[LocalBoardServer, str]:
    bind_host, family = normalize_bind_host(host)
    if port != 0 and (port < 1024 or port > 65535):
        raise ValueError("Port must be 0 (auto) or between 1024 and 65535.")

    resolved_board = validate_board_file(board_path)
    board_bytes = resolved_board.read_bytes()

    resolved_answers = None
    if not no_save:
        target_answers = answers_out if answers_out is not None else resolved_board.with_suffix(".answers.json")
        resolved_answers = validate_output_file(target_answers)
        if _same_path(resolved_answers, resolved_board):
            raise ValueError("Answers output path must not match the board file.")

    server = LocalBoardServer((bind_host, port), BoardHandler, address_family=family)
    actual_port = int(server.server_address[1])

    stopped = threading.Event()

    def shutdown_async() -> None:
        server.shutdown_requested = True
        if server._in_serve_forever and not stopped.is_set():
            stopped.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

    server.shutdown_async = shutdown_async
    server.board_path = resolved_board
    server.board_name = resolved_board.name
    server.board_bytes = board_bytes
    server.answers_out = resolved_answers
    server.allowed_hosts = allowed_hosts_for_binding(bind_host, actual_port)
    server.submit_lock = threading.Lock()
    server.commit_lock = threading.Lock()
    server.submitted = False
    server.save_committed = False
    server.aborted = False
    server.timed_out = threading.Event()
    server.signaled = False
    server.submitted_answers = None
    server.exit_reason = "stopped"
    server.shutdown_delay = max(0.0, float(shutdown_delay))

    url = f"http://{format_host_port(bind_host, actual_port)}/{quote(resolved_board.name)}"
    return server, url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Serve one visual-board HTML file on localhost and exit once Submit is clicked."
    )
    parser.add_argument("board", help="Path to the rendered .html board file")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 = free port, or 1024-65535)")
    parser.add_argument("--minutes", type=float, default=DEFAULT_MINUTES, help="Auto-stop timeout in minutes (0-240)")
    parser.add_argument("--answers-out", default=None, help="Output path for saved answers JSON")
    parser.add_argument("--no-save", action="store_true", help="Print answers without writing an answers JSON file")
    parser.add_argument("--url-file", default=None, help="Write the live URL to this file while running")
    args = parser.parse_args(argv)

    if not math.isfinite(args.minutes) or args.minutes <= 0 or args.minutes > MAX_MINUTES:
        print(f"Error: --minutes must be between 0 and {int(MAX_MINUTES)}.", file=sys.stderr)
        return 2

    url_file_path = None
    if args.url_file:
        try:
            url_file_path = validate_output_file(args.url_file)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

    try:
        server, url = create_server(
            args.board,
            host=args.host,
            port=args.port,
            answers_out=args.answers_out,
            no_save=args.no_save,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if url_file_path is not None:
        if _same_path(url_file_path, server.board_path):
            server.server_close()
            print("Error: --url-file must not match the board file.", file=sys.stderr)
            return 2
        if server.answers_out is not None and _same_path(url_file_path, server.answers_out):
            server.server_close()
            print("Error: --url-file must not match the answers output file.", file=sys.stderr)
            return 2
        try:
            write_bytes_atomic(url_file_path, (url + "\n").encode("utf-8"))
        except OSError as exc:
            server.server_close()
            print(f"Error: could not write --url-file: {exc}", file=sys.stderr)
            return 1

    r_fd = w_fd = -1
    stop_event = threading.Event()
    if os.name == "posix":
        r_fd, w_fd = os.pipe()
        os.set_blocking(w_fd, False)

    def wake() -> None:
        if w_fd >= 0:
            try:
                os.write(w_fd, b"1")
            except OSError:
                pass
        else:
            stop_event.set()

    orig_shutdown_async = server.shutdown_async

    def main_shutdown_async() -> None:
        server.shutdown_requested = True
        wake()
        orig_shutdown_async()

    server.shutdown_async = main_shutdown_async

    def on_signal(_signum, _frame) -> None:
        server.signaled = True
        server.shutdown_requested = True
        wake()

    prev_sigterm = signal.getsignal(signal.SIGTERM)
    prev_sigint = signal.getsignal(signal.SIGINT)
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, on_signal)
        signal.signal(signal.SIGINT, on_signal)

    serve_thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.2},
        daemon=True,
    )
    serve_thread.start()

    print(f"READY: {url}", flush=True)
    print(f"TIMEOUT: {args.minutes:g} min (pid={os.getpid()})", flush=True)

    try:
        timeout_secs = args.minutes * 60.0
        if r_fd >= 0:
            ready, _, _ = select.select([r_fd], [], [], timeout_secs)
            woken = bool(ready)
        else:
            woken = stop_event.wait(timeout=timeout_secs)
        if not woken and not server.shutdown_requested and not server.signaled:
            server.timed_out.set()
    finally:
        with server.commit_lock:
            committed = server.save_committed
            if not committed:
                server.aborted = True
        server.shutdown()
        serve_thread.join(timeout=2.0)
        server.server_close()
        for fd in (r_fd, w_fd):
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, prev_sigterm)
            signal.signal(signal.SIGINT, prev_sigint)
        if url_file_path is not None:
            try:
                if url_file_path.is_file() and not url_file_path.is_symlink():
                    url_file_path.unlink()
            except OSError:
                pass
        if committed:
            server.exit_reason = "submitted"
        elif server.timed_out.is_set():
            server.exit_reason = "timeout"
        elif server.signaled:
            server.exit_reason = "signal"
        if server.exit_reason == "timeout":
            print("TIMEOUT_EXPIRED", flush=True)
        print("STOPPED", flush=True)

    if server.exit_reason == "submitted":
        return 0
    if server.exit_reason == "timeout":
        return 124
    return 130


if __name__ == "__main__":
    raise SystemExit(main())
