import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, TextIO


class _TeeStream:
    """Thread-safe stream wrapper that writes to both the terminal and a log file."""

    def __init__(self, original_stream: TextIO, log_file: TextIO, lock: threading.Lock):
        self.original_stream = original_stream
        self.log_file = log_file
        self._lock = lock

    def write(self, data: str) -> int:
        if not data:
            return 0
        with self._lock:
            written = self.original_stream.write(data)
            self.original_stream.flush()
            try:
                self.log_file.write(data)
                self.log_file.flush()
            except ValueError:
                # Log file may already be closed during interpreter shutdown
                pass
        return written

    def flush(self) -> None:
        with self._lock:
            self.original_stream.flush()
            try:
                if not self.log_file.closed:
                    self.log_file.flush()
            except ValueError:
                pass

    def isatty(self) -> bool:
        return getattr(self.original_stream, "isatty", lambda: False)()

    def __getattr__(self, name: str):
        return getattr(self.original_stream, name)


def _create_unique_log_path(logs_dir: Path, prefix: str = "terminal_log") -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    candidate = logs_dir / f"{prefix}_{timestamp}.txt"
    counter = 1
    while candidate.exists():
        candidate = logs_dir / f"{prefix}_{timestamp}_{counter}.txt"
        counter += 1
    return candidate


def setup_terminal_file_logging(logs_dir: Optional[Path] = None, prefix: str = "terminal_log") -> Optional[Path]:
    """
    Redirect stdout and stderr through a tee so every run creates a new .txt log file
    containing all terminal output (both print statements and logging output).
    """
    # Do not create log files when running automated pytest suites
    if "pytest" in sys.modules or os.getenv("PYTEST_CURRENT_TEST"):
        return None

    # Avoid wrapping twice if imported multiple times in the same process
    if isinstance(sys.stdout, _TeeStream):
        return None

    target_dir = logs_dir or (Path(__file__).resolve().parents[2] / "logs")
    log_path = _create_unique_log_path(target_dir, prefix=prefix)
    log_file = open(log_path, mode="a", encoding="utf-8", buffering=1)
    lock = threading.Lock()

    sys.stdout = _TeeStream(sys.stdout, log_file, lock)
    sys.stderr = _TeeStream(sys.stderr, log_file, lock)
    print(f"[LOGGING] Terminal output is being saved to: {log_path}", flush=True)
    return log_path
