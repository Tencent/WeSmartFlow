"""High-throughput persistent Chromium verifier pool for WeSmartFlow & RLVR rollouts.

Maintains a pool of warm, strictly offline ``worker.py --daemon`` processes so
Playwright Chromium, ``data_model.js``, ``geo_atlas.js``, and ``canvas_host.js``
are loaded ONCE per worker instead of cold-booting Chromium on every shot.

Designed for both local multi-shot verification (2-8 workers) and large-scale
RLVR/GRPO rollout verification on multi-core Linux servers (e.g., 32-128 workers).
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .... import VideoError
from ....common import brand_svg
from .canvas import (
    ACORN,
    HERE,
    REPO_ROOT,
    _validate_source_cold,
    find_node,
    themed,
    worker_error,
)

_ACTIVE_POOLS: list["CanvasVerifyPool"] = []
_ACTIVE_POOLS_LOCK = threading.Lock()


def _cleanup_all_pools() -> None:
    with _ACTIVE_POOLS_LOCK:
        pools = list(_ACTIVE_POOLS)
    for pool in pools:
        try:
            pool.close()
        except Exception:
            pass


atexit.register(_cleanup_all_pools)


_STAGE_LOCK = threading.Lock()


def _stage_local_linux_cache() -> tuple[Path | None, Path | None]:
    """On Linux cluster nodes (e.g. CephFS), mirror Playwright & node once to local /tmp.

    Avoids 25s+ CephFS FUSE cold-read stalls when booting 32–64 Chromium daemons in parallel.
    Never injects cross-distro shared libraries (install native OS deps via playwright install-deps).
    """
    if sys.platform != "linux":
        return None, None
    cache_src = REPO_ROOT / ".cache"
    if not cache_src.is_dir():
        return None, None
    local_root = Path(
        os.environ.get("WESMARTFLOW_LOCAL_CACHE", "/tmp/wesmartflow_cache")
    )
    marker = local_root / ".staged_v3_ok"
    pw_dst = local_root / "ms-playwright"
    node_dst = local_root / "node" / "bin" / "node"
    if not marker.is_file():
        with _STAGE_LOCK:
            if not marker.is_file():
                local_root.mkdir(parents=True, exist_ok=True)
                # Remove any stale cross-distro syslibs directory from earlier runs
                shutil.rmtree(local_root / "syslibs", ignore_errors=True)
                bundle_tar = cache_src / "p800_runtime_bundle.tar"
                if bundle_tar.is_file() and (
                    not pw_dst.is_dir() or not node_dst.is_file()
                ):
                    try:
                        subprocess.run(
                            [
                                "tar",
                                "-xf",
                                str(bundle_tar),
                                "-C",
                                str(local_root),
                                "ms-playwright",
                                "node/bin/node",
                            ],
                            check=True,
                            capture_output=True,
                            timeout=120,
                        )
                    except Exception:
                        pass
                for sub in ("ms-playwright", "node"):
                    src = cache_src / sub
                    dst = local_root / sub
                    if src.is_dir() and not dst.exists():
                        tmp_dst = local_root / f".{sub}.tmp.{os.getpid()}"
                        try:
                            shutil.copytree(src, tmp_dst, symlinks=True)
                            try:
                                tmp_dst.rename(dst)
                            except OSError:
                                shutil.rmtree(tmp_dst, ignore_errors=True)
                        except Exception:
                            shutil.rmtree(tmp_dst, ignore_errors=True)
                try:
                    marker.write_text("ok\n", encoding="utf-8")
                except OSError:
                    pass
    return (
        pw_dst if pw_dst.is_dir() else None,
        node_dst if node_dst.is_file() else None,
    )


class _SourceValidatorDaemon:
    """Persistent Node/Acorn AST checker (<2ms/call vs ~250ms cold spawn)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def _kill(self) -> None:
        p = self._proc
        self._proc = None
        if p is None:
            return
        try:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=3)
        except Exception:
            pass
        for s in (p.stdin, p.stdout, p.stderr):
            try:
                if s:
                    s.close()
            except Exception:
                pass

    def _ensure(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._kill()
        _, local_node = _stage_local_linux_cache()
        node = str(local_node) if local_node else find_node()
        if not node:
            raise VideoError("node is required for the source parser")
        self._proc = subprocess.Popen(
            [node, str(HERE / "source_check.cjs"), "--daemon", str(ACORN)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin")},
            start_new_session=True,
        )
        assert self._proc.stdout is not None
        ready = self._proc.stdout.readline().strip()
        if not ready or not json.loads(ready).get("ready"):
            self._kill()
            raise RuntimeError(f"source_check daemon failed handshake: {ready!r}")
        return self._proc

    def validate(self, source: str, mode: str = "draw") -> dict[str, Any]:
        if not isinstance(source, str) or not 80 <= len(source) <= 60000:
            raise VideoError(
                f"source is {len(source) if isinstance(source, str) else 0} characters; it must be 80–60000"
            )
        with self._lock:
            try:
                proc = self._ensure()
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(
                    json.dumps({"source": source, "mode": mode}, ensure_ascii=False)
                    + "\n"
                )
                proc.stdin.flush()
                line = proc.stdout.readline().strip()
                if not line:
                    self._kill()
                    return _validate_source_cold(source)
                resp = json.loads(line)
            except VideoError:
                raise
            except Exception:
                self._kill()
                return _validate_source_cold(source)
        if not resp.get("ok"):
            raise VideoError(
                "component source rejected: " + str(resp.get("error") or "")[-400:]
            )
        return resp["result"]

    def close(self) -> None:
        with self._lock:
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._proc.stdin
            ):
                try:
                    self._proc.stdin.write("__EXIT__\n")
                    self._proc.stdin.flush()
                    self._proc.wait(timeout=2)
                except Exception:
                    pass
            self._kill()


class _DaemonSlot:
    """One persistent ``worker.py --daemon`` subprocess with hard timeout & crash recovery."""

    def __init__(self, slot_id: int, startup_timeout: float = 90.0):
        self.slot_id = slot_id
        self.startup_timeout = startup_timeout
        self.proc: subprocess.Popen[str] | None = None
        self.jobs_completed = 0

    def _kill(self) -> None:
        p = self.proc
        self.proc = None
        if p is None:
            return
        try:
            if p.poll() is None:
                try:
                    os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                except Exception:
                    p.kill()
                p.wait(timeout=5)
        except Exception:
            pass
        for stream in (p.stdin, p.stdout, p.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass

    def ensure_started(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        self._kill()
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": os.environ.get("HOME", "/tmp"),
        }
        # Preserve PLAYWRIGHT_BROWSERS_PATH / LD_LIBRARY_PATH and prefer node-local /tmp cache on Linux
        for k in (
            "PLAYWRIGHT_BROWSERS_PATH",
            "XDG_CACHE_HOME",
            "TMPDIR",
            "LD_LIBRARY_PATH",
        ):
            if os.environ.get(k):
                env[k] = os.environ[k]
        staged_pw, _ = _stage_local_linux_cache()
        if staged_pw is not None:
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(staged_pw)
        elif not env.get("PLAYWRIGHT_BROWSERS_PATH"):
            local_pw = REPO_ROOT / ".cache" / "ms-playwright"
            if local_pw.is_dir():
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(local_pw)
        self.proc = subprocess.Popen(
            [sys.executable, str(HERE / "worker.py"), "--daemon"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        line = self._readline_timeout(self.startup_timeout)
        if not line:
            stderr_tail = self._drain_stderr()
            self._kill()
            raise RuntimeError(
                f"Canvas verify daemon slot {self.slot_id} failed to start: {stderr_tail[-1200:]}"
            )
        msg = json.loads(line)
        if not msg.get("ready"):
            self._kill()
            raise RuntimeError(f"Unexpected daemon handshake: {msg}")
        self.jobs_completed = 0

    def _drain_stderr(self) -> str:
        p = self.proc
        if not p or not p.stderr:
            return ""
        try:
            r, _, _ = select.select([p.stderr], [], [], 0.05)
            if r:
                return os.read(p.stderr.fileno(), 8192).decode("utf-8", errors="ignore")
        except Exception:
            pass
        return ""

    def _readline_timeout(self, timeout: float) -> str:
        p = self.proc
        if not p or not p.stdout:
            return ""
        fd = p.stdout.fileno()
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return ""
            r, _, _ = select.select([fd], [], [], min(rem, 0.25))
            if not r:
                if p.poll() is not None:
                    break
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            buf.extend(chunk)
            nl = buf.find(b"\n")
            if nl != -1:
                # We only ever send 1 request at a time per slot, so 1 line == 1 reply.
                return buf[:nl].decode("utf-8", errors="replace")
        return buf.decode("utf-8", errors="replace").strip()

    def run_job(self, req: dict[str, Any], timeout: float) -> dict[str, Any]:
        self.ensure_started()
        assert self.proc is not None and self.proc.stdin is not None
        payload_line = json.dumps(req, ensure_ascii=False) + "\n"
        try:
            self.proc.stdin.write(payload_line)
            self.proc.stdin.flush()
        except Exception as exc:
            self._kill()
            raise RuntimeError(f"Daemon stdin write failed: {exc}") from exc

        line = self._readline_timeout(timeout)
        if not line:
            stderr_tail = self._drain_stderr()
            self._kill()
            raise TimeoutError(
                f"Canvas verify job timed out after {timeout:.1f}s (slot {self.slot_id}). {stderr_tail[-300:]}"
            )
        try:
            resp = json.loads(line)
        except json.JSONDecodeError as exc:
            self._kill()
            raise RuntimeError(f"Malformed daemon JSON response: {line[:200]}") from exc

        self.jobs_completed += 1
        if not resp.get("ok"):
            err = str(resp.get("error") or "unknown daemon error")
            raise VideoError(
                "Canvas worker failed: " + worker_error(err, req["payload"]["source"])
            )
        return resp["result"]

    def close(self) -> None:
        if self.proc is not None and self.proc.poll() is None and self.proc.stdin:
            try:
                self.proc.stdin.write("__EXIT__\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=3)
            except Exception:
                pass
        self._kill()


class CanvasVerifyPool:
    """Thread-safe pool of warm offline Chromium verification daemons."""

    def __init__(
        self,
        num_workers: int = 2,
        *,
        default_timeout: float = 45.0,
        eager_start: bool = False,
    ):
        self.num_workers = max(1, int(num_workers))
        self.default_timeout = float(default_timeout)
        self._closed = False
        _stage_local_linux_cache()
        self._slots = [_DaemonSlot(i) for i in range(self.num_workers)]
        self._validator = _SourceValidatorDaemon()
        self._idle: queue.LifoQueue[_DaemonSlot] = queue.LifoQueue()
        for slot in reversed(self._slots):
            self._idle.put(slot)
        self._brand_svg = brand_svg()
        with _ACTIVE_POOLS_LOCK:
            _ACTIVE_POOLS.append(self)
        if eager_start:
            self.warmup()

    def warmup(self) -> None:
        """Pre-boot all Chromium daemon workers in parallel."""
        with ThreadPoolExecutor(max_workers=self.num_workers) as ex:
            list(ex.map(lambda s: s.ensure_started(), self._slots))

    def verify(
        self,
        shot: dict[str, Any],
        source: str,
        *,
        verify_only: bool = True,
        directory: str | Path | None = None,
        sweep_hz: float | None = None,
        skip_pixel_underlay: bool = False,
        pixel_mode: str | None = None,
        validate: bool = True,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Verify a single JS canvas shot on a warm Chromium worker."""
        if self._closed:
            raise RuntimeError("CanvasVerifyPool is closed")
        if validate:
            self._validator.validate(source)
        req: dict[str, Any] = {
            "payload": {
                "shot": shot,
                "source": source,
                "brand_sprite": self._brand_svg,
                "aesthetic": themed(
                    shot.get("theme"), subject_required=shot.get("subject_required")
                ),
            },
            "directory": str(directory) if directory else None,
            "video": False,
            "verify_only": bool(verify_only),
            "skip_pixel_underlay": bool(skip_pixel_underlay),
            "fps": 24,
        }
        if pixel_mode is not None:
            req["pixel_mode"] = str(pixel_mode)
        if sweep_hz is not None:
            req["sweep_hz"] = float(sweep_hz)

        slot = self._idle.get()
        try:
            return slot.run_job(req, timeout=timeout or self.default_timeout)
        finally:
            self._idle.put(slot)

    def run_request(
        self, req: dict[str, Any], *, timeout: float | None = None
    ) -> dict[str, Any]:
        """Run an arbitrary worker.py request (preview or full video encode) on a warm Chromium slot."""
        if self._closed:
            raise RuntimeError("CanvasVerifyPool is closed")
        slot = self._idle.get()
        try:
            return slot.run_job(req, timeout=timeout or self.default_timeout)
        finally:
            self._idle.put(slot)

    def verify_batch(
        self,
        items: list[tuple[dict[str, Any], str]],
        *,
        verify_only: bool = True,
        sweep_hz: float | None = None,
        skip_pixel_underlay: bool = False,
        pixel_mode: str | None = None,
        validate: bool = True,
        timeout: float | None = None,
    ) -> list[dict[str, Any]]:
        """Verify a batch of (shot, source) rollouts concurrently across all warm workers.

        Never raises on individual invalid/failing candidates — returns a structured dict
        with ``{"ok": bool, "result": ..., "error": ...}`` for direct RLVR reward scoring.
        """

        def _one(pair: tuple[dict[str, Any], str]) -> dict[str, Any]:
            shot, src = pair
            t0 = time.perf_counter()
            try:
                res = self.verify(
                    shot,
                    src,
                    verify_only=verify_only,
                    sweep_hz=sweep_hz,
                    skip_pixel_underlay=skip_pixel_underlay,
                    pixel_mode=pixel_mode,
                    validate=validate,
                    timeout=timeout,
                )
                return {
                    "ok": True,
                    "result": res,
                    "error": "",
                    "wall_s": round(time.perf_counter() - t0, 3),
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "result": None,
                    "error": str(exc),
                    "wall_s": round(time.perf_counter() - t0, 3),
                }

        with ThreadPoolExecutor(max_workers=self.num_workers) as ex:
            return list(ex.map(_one, items))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._validator.close()
        for slot in self._slots:
            slot.close()
        with _ACTIVE_POOLS_LOCK:
            if self in _ACTIVE_POOLS:
                _ACTIVE_POOLS.remove(self)

    def __enter__(self) -> "CanvasVerifyPool":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
