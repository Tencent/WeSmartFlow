"""计算与渲染子进程的隔离执行层（最小权限进程 + 可选 Docker OS 级沙箱）。

说明：
- 默认 ``process`` 模式适用于本地开发与内部每日课程：严格清空业务环境变量（不泄露 API Key / JWT / DB 凭证）、
  限定工作目录，并通过 POSIX ``setrlimit`` 施加 CPU/CoreDump 等硬约束；
- 面向普通用户开放时，应配置 ``EXPLAINER_SANDBOX_MODE=docker`` 与 ``EXPLAINER_SANDBOX_IMAGE``，
  将 Node 计算预演与 Chromium 渲染隔离在无网络、只读根文件系统、drop 全部 capabilities、
  仅挂载单个任务目录的容器中。
"""

from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Mapping, Optional, Sequence

from .... import VideoError

SANDBOX_MODES = ("process", "docker")


def sandbox_mode() -> str:
    mode = os.getenv("EXPLAINER_SANDBOX_MODE", "process").strip().lower() or "process"
    if mode not in SANDBOX_MODES:
        raise VideoError(
            f"EXPLAINER_SANDBOX_MODE 仅支持 {', '.join(SANDBOX_MODES)}，收到: {mode}"
        )
    return mode


def sandbox_status() -> dict:
    mode = sandbox_mode()
    image = os.getenv("EXPLAINER_SANDBOX_IMAGE", "").strip()
    docker_bin = shutil.which("docker")
    os_isolated = mode == "docker" and bool(image) and bool(docker_bin)
    return {
        "mode": mode,
        "os_isolated": os_isolated,
        "image": image,
        "docker_available": bool(docker_bin),
    }


def require_os_sandbox_for_user() -> None:
    """面向普通用户开放前的强沙箱前置检查。

    当 ``EXPLAINER_REQUIRE_OS_SANDBOX=true``（生产多租户推荐开启）时，
    若未配置可用的 Docker OS 沙箱则直接拒绝执行不可信渲染/计算任务。
    """
    if os.getenv("EXPLAINER_REQUIRE_OS_SANDBOX", "").strip().lower() not in (
        "1",
        "true",
        "yes",
    ):
        return
    status = sandbox_status()
    if not status["os_isolated"]:
        raise VideoError(
            "当前服务启用了强沙箱要求（EXPLAINER_REQUIRE_OS_SANDBOX=true），"
            "但未配置可用的 Docker 渲染沙箱（EXPLAINER_SANDBOX_MODE=docker 与 EXPLAINER_SANDBOX_IMAGE）"
        )


def _make_preexec(cpu_seconds: int):
    def _apply() -> None:
        # 禁止生成 core dump（防止内存快照落盘）
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (ValueError, OSError):
            pass
        # 为子进程设定硬 CPU 时间上限，避免死循环长期占满单核
        if cpu_seconds > 0:
            try:
                soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
                cap = cpu_seconds
                if hard != resource.RLIM_INFINITY:
                    cap = min(cap, hard)
                resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
            except (ValueError, OSError):
                pass

    return _apply


def build_docker_command(
    inner_cmd: Sequence[str],
    *,
    ro_mounts: Sequence[Path] = (),
    rw_mounts: Sequence[Path] = (),
    memory: str = "1g",
    cpus: str = "2",
    pids_limit: int = 128,
    workdir: Optional[Path] = None,
) -> list[str]:
    """构造无网络、只读、最小权限的 Docker 容器命令。"""
    docker_bin = shutil.which("docker")
    image = os.getenv("EXPLAINER_SANDBOX_IMAGE", "").strip()
    if not docker_bin or not image:
        raise VideoError(
            "EXPLAINER_SANDBOX_MODE=docker 需要本机安装 docker 并设置 EXPLAINER_SANDBOX_IMAGE"
        )
    cmd = [
        docker_bin,
        "run",
        "--rm",
        "-i",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--user={os.getenv('EXPLAINER_SANDBOX_USER', '65534:65534')}",
        f"--pids-limit={pids_limit}",
        f"--memory={memory}",
        f"--cpus={cpus}",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=256m",
    ]
    seen: set[str] = set()
    for path in ro_mounts:
        resolved = str(Path(path).resolve())
        if resolved not in seen:
            seen.add(resolved)
            cmd.extend(["-v", f"{resolved}:{resolved}:ro"])
    for path in rw_mounts:
        resolved = str(Path(path).resolve())
        if resolved not in seen:
            seen.add(resolved)
            cmd.extend(["-v", f"{resolved}:{resolved}:rw"])
    if workdir is not None:
        cmd.extend(["-w", str(Path(workdir).resolve())])
    cmd.append(image)
    cmd.extend(inner_cmd)
    return cmd


def run_isolated(
    cmd: Sequence[str],
    *,
    input_text: str,
    timeout: float,
    env: Mapping[str, str],
    cwd: Optional[Path] = None,
    ro_mounts: Sequence[Path] = (),
    rw_mounts: Sequence[Path] = (),
    memory: str = "1g",
    cpus: str = "2",
    pids_limit: int = 128,
    cpu_limit_seconds: int = 0,
) -> subprocess.CompletedProcess:
    """按当前沙箱模式执行隔离命令。"""
    mode = sandbox_mode()
    if mode == "docker":
        docker_cmd = build_docker_command(
            cmd,
            ro_mounts=ro_mounts,
            rw_mounts=rw_mounts,
            memory=memory,
            cpus=cpus,
            pids_limit=pids_limit,
            workdir=cwd,
        )
        return subprocess.run(
            docker_cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"PATH": os.getenv("PATH", "/usr/bin:/bin")},
        )
    preexec = _make_preexec(cpu_limit_seconds) if os.name == "posix" else None
    if os.name == "posix":
        # 独立进程组：渲染/计算超时时一并清理 Chromium/Node 子进程树，避免孤儿进程持续抢占 CPU
        proc = subprocess.Popen(
            list(cmd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=dict(env),
            cwd=str(cwd) if cwd is not None else None,
            start_new_session=True,
            preexec_fn=preexec,
        )
        try:
            stdout, stderr = proc.communicate(input=input_text, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.communicate(timeout=5)
            except Exception:  # pylint: disable=broad-except
                pass
            raise subprocess.TimeoutExpired(
                cmd=list(cmd),
                timeout=timeout,
                output=exc.output,
                stderr=exc.stderr,
            ) from None
        return subprocess.CompletedProcess(
            args=list(cmd),
            returncode=proc.returncode,
            stdout=stdout,
            stderr=stderr,
        )
    return subprocess.run(
        list(cmd),
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=dict(env),
        cwd=str(cwd) if cwd is not None else None,
        preexec_fn=preexec,
    )
