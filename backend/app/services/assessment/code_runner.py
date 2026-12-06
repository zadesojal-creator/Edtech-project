"""Isolated C++ Code Execution Engine behind an extensible adapter boundary."""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any

import httpx

from app.core.config import get_settings

MAX_SOURCE_BYTES = 65_536
MAX_OUTPUT_BYTES = 65_536

# Static safety filter blocking host-process spawning, raw socket APIs, & destructive FS calls
_FORBIDDEN_CPP_PATTERNS: list[tuple[str, str]] = [
    (r"\b(system|popen|_popen|wpopen)\s*\(", "Host shell execution is not permitted."),
    (r"\b(fork|vfork|execve|execvp|execl|execlp|CreateProcess[AW]?|ShellExecute[AW]?|WinExec)\s*\(", "Subprocess spawning is not permitted."),
    (r"#\s*include\s*<\s*(windows\.h|winsock2?\.h|sys/socket\.h|netinet/in\.h|arpa/inet\.h|dlfcn\.h)\s*>", "Restricted OS/network header is not permitted."),
    (r"\bstd::filesystem::(remove|remove_all|rename)\b", "Filesystem mutation is not permitted."),
    (r"\b(remove|unlink|rmdir)\s*\(", "File deletion calls are not permitted."),
]


@dataclass
class CaseExecutionOutput:
    test_case_id: str
    is_sample: bool
    verdict: str  # PASSED | WRONG_ANSWER | TLE | RUNTIME_ERROR | COMPILE_ERROR | RUNNER_UNAVAILABLE
    runtime_ms: float | None
    memory_kb: int | None
    actual_output_excerpt: str | None
    error_excerpt: str | None


@dataclass
class CodingRunResult:
    status: str  # PASSED | PARTIAL | FAILED | COMPILE_ERROR | RUNTIME_ERROR | TLE | RUNNER_UNAVAILABLE | REJECTED_UNSAFE
    passed_count: int
    total_count: int
    score: float
    max_score: float
    compile_output: str | None
    execution_environment: str
    case_results: list[CaseExecutionOutput]
    limitation_note: str | None = None


def _normalize_output(text: str) -> str:
    lines = [line.rstrip() for line in (text or "").replace("\r\n", "\n").strip().split("\n")]
    return "\n".join(lines).strip()


def validate_cpp_source_safety(source_code: str) -> str | None:
    if not source_code or not source_code.strip():
        return "Submitted source code cannot be empty."
    if "\x00" in source_code:
        return "Null bytes are not allowed in source code."
    if len(source_code.encode("utf-8", errors="ignore")) > MAX_SOURCE_BYTES:
        return f"Source code exceeds {MAX_SOURCE_BYTES // 1024} KB limit."
    for pattern, reason in _FORBIDDEN_CPP_PATTERNS:
        if re.search(pattern, source_code, flags=re.IGNORECASE):
            return f"Security policy rejected submission: {reason}"
    return None


def detect_execution_capability() -> dict[str, Any]:
    """Report actual code-execution capability on this host without overclaiming."""
    settings = get_settings()
    provider = (settings.CODE_EXECUTION_PROVIDER or "auto").lower()
    if provider == "disabled":
        return {"operational": False, "mode": "UNAVAILABLE", "detail": "Code execution disabled by configuration."}
    if settings.CODE_EXECUTION_API_URL and provider in {"auto", "external_api"}:
        return {
            "operational": True,
            "mode": "EXTERNAL_SANDBOX_API",
            "detail": f"Configured external sandbox endpoint ({settings.CODE_EXECUTION_API_URL}).",
        }
    gpp = shutil.which("g++")
    if gpp and provider in {"auto", "subprocess_sandbox"}:
        return {
            "operational": True,
            "mode": "ISOLATED_SUBPROCESS_CPP17",
            "compiler_path": gpp,
            "detail": (
                f"Isolated OS child-process runner using {gpp} (-std=c++17) with temp directory, "
                "stripped environment, static syscall pre-filter, and wall-clock timeouts."
            ),
        }
    return {
        "operational": False,
        "mode": "UNAVAILABLE",
        "detail": (
            "No local C++ compiler (g++) and no external sandbox API (CODE_EXECUTION_API_URL) are configured. "
            "Coding execution cannot verify submissions in this environment."
        ),
    }


async def _execute_via_external_api(
    source_code: str,
    language: str,
    test_cases: list[dict[str, Any]],
    time_limit_ms: int,
    max_score: float,
) -> CodingRunResult:
    settings = get_settings()
    api_url = settings.CODE_EXECUTION_API_URL.rstrip("/")
    headers = {"Content-Type": "application/json"}
    if settings.CODE_EXECUTION_API_KEY:
        headers["Authorization"] = f"Bearer {settings.CODE_EXECUTION_API_KEY}"

    # Compatible with Piston / custom sandbox HTTP JSON runner
    case_outputs: list[CaseExecutionOutput] = []
    passed = 0
    compile_out: str | None = None

    async with httpx.AsyncClient(timeout=15.0) as client:
        for tc in test_cases:
            payload = {
                "language": "c++" if language == "cpp" else language,
                "version": "*",
                "files": [{"name": "main.cpp", "content": source_code}],
                "stdin": tc["input_data"],
                "run_timeout": time_limit_ms,
                "compile_timeout": int(settings.CODE_COMPILE_TIMEOUT_SECONDS * 1000),
            }
            try:
                resp = await client.post(api_url, json=payload, headers=headers)
                if resp.status_code >= 400:
                    return CodingRunResult(
                        status="RUNNER_UNAVAILABLE",
                        passed_count=0,
                        total_count=len(test_cases),
                        score=0.0,
                        max_score=max_score,
                        compile_output=f"External runner HTTP {resp.status_code}",
                        execution_environment="EXTERNAL_SANDBOX_API",
                        case_results=[],
                        limitation_note="External execution sandbox returned an HTTP error.",
                    )
                data = resp.json()
                comp = data.get("compile") or {}
                if comp.get("code", 0) != 0:
                    compile_out = (comp.get("stderr") or comp.get("output") or "Compilation failed")[:4000]
                    return CodingRunResult(
                        status="COMPILE_ERROR",
                        passed_count=0,
                        total_count=len(test_cases),
                        score=0.0,
                        max_score=max_score,
                        compile_output=compile_out,
                        execution_environment="EXTERNAL_SANDBOX_API",
                        case_results=[],
                    )
                run = data.get("run") or {}
                sig = run.get("signal") or ""
                code = run.get("code", 0)
                stdout = _normalize_output(run.get("stdout") or "")
                expected = _normalize_output(tc["expected_output"])
                if "KILL" in str(sig).upper() and run.get("status") == "TO":
                    verdict = "TLE"
                elif code != 0:
                    verdict = "RUNTIME_ERROR"
                elif stdout == expected:
                    verdict = "PASSED"
                    passed += 1
                else:
                    verdict = "WRONG_ANSWER"
                case_outputs.append(
                    CaseExecutionOutput(
                        test_case_id=tc["id"],
                        is_sample=tc["is_sample"],
                        verdict=verdict,
                        runtime_ms=None,
                        memory_kb=None,
                        actual_output_excerpt=stdout[:500] if tc["is_sample"] else None,
                        error_excerpt=((run.get("stderr") or "")[:500] or None) if tc["is_sample"] else None,
                    )
                )
            except Exception as exc:
                return CodingRunResult(
                    status="RUNNER_UNAVAILABLE",
                    passed_count=0,
                    total_count=len(test_cases),
                    score=0.0,
                    max_score=max_score,
                    compile_output=f"External runner unavailable: {exc}",
                    execution_environment="EXTERNAL_SANDBOX_API",
                    case_results=[],
                    limitation_note="External execution sandbox could not be reached.",
                )

    score = round((passed / max(1, len(test_cases))) * max_score, 2)
    status = "PASSED" if passed == len(test_cases) else ("PARTIAL" if passed > 0 else "FAILED")
    return CodingRunResult(
        status=status,
        passed_count=passed,
        total_count=len(test_cases),
        score=score,
        max_score=max_score,
        compile_output=compile_out,
        execution_environment="EXTERNAL_SANDBOX_API",
        case_results=case_outputs,
    )


def _execute_isolated_cpp_subprocess(
    source_code: str,
    test_cases: list[dict[str, Any]],
    time_limit_ms: int,
    memory_limit_mb: int,
    max_score: float,
    gpp_path: str,
) -> CodingRunResult:
    """Compile and run C++17 code in an isolated ephemeral temp directory and child OS process."""
    settings = get_settings()
    compile_timeout = float(settings.CODE_COMPILE_TIMEOUT_SECONDS)
    run_timeout_s = max(0.5, float(time_limit_ms) / 1000.0)
    gpp_dir = os.path.dirname(gpp_path)

    # Minimal clean child environment (preserve only compiler bin dir so MinGW/libstdc++ DLLs load)
    clean_env = {"PATH": gpp_dir}
    if os.name == "nt":
        clean_env["SystemRoot"] = os.environ.get("SystemRoot", r"C:\Windows")

    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)

    def _posix_limits() -> None:  # pragma: no cover (POSIX hosts like Render Linux)
        try:
            import resource
            mem_bytes = int(memory_limit_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
            cpu_s = max(1, int(run_timeout_s) + 1)
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        except Exception:
            pass

    with tempfile.TemporaryDirectory(prefix="skillbridge_cpp_") as tmpdir:
        src_path = os.path.join(tmpdir, "main.cpp")
        exe_name = "solution.exe" if os.name == "nt" else "solution"
        exe_path = os.path.join(tmpdir, exe_name)

        with open(src_path, "w", encoding="utf-8") as f:
            f.write(source_code)

        # 1. Compile
        try:
            comp_proc = subprocess.run(
                [gpp_path, "-std=c++17", "-O2", src_path, "-o", exe_path],
                cwd=tmpdir,
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=compile_timeout,
                creationflags=creationflags,
            )
        except subprocess.TimeoutExpired:
            return CodingRunResult(
                status="COMPILE_ERROR",
                passed_count=0,
                total_count=len(test_cases),
                score=0.0,
                max_score=max_score,
                compile_output=f"Compilation timed out after {compile_timeout}s.",
                execution_environment="ISOLATED_SUBPROCESS_CPP17",
                case_results=[],
            )

        if comp_proc.returncode != 0 or not os.path.exists(exe_path):
            err_msg = (comp_proc.stderr or comp_proc.stdout or "Compilation failed").strip()[:4000]
            return CodingRunResult(
                status="COMPILE_ERROR",
                passed_count=0,
                total_count=len(test_cases),
                score=0.0,
                max_score=max_score,
                compile_output=err_msg,
                execution_environment="ISOLATED_SUBPROCESS_CPP17",
                case_results=[],
            )

        # 2. Execute each test case independently with wall-clock timeout
        case_results: list[CaseExecutionOutput] = []
        passed_weight = 0.0
        total_weight = sum(float(tc.get("weight", 1.0)) for tc in test_cases) or 1.0
        passed_count = 0
        had_tle = False
        had_rte = False

        for tc in test_cases:
            t0 = time.perf_counter()
            try:
                proc = subprocess.run(
                    [exe_path],
                    cwd=tmpdir,
                    env=clean_env,
                    input=tc["input_data"],
                    capture_output=True,
                    text=True,
                    timeout=run_timeout_s,
                    creationflags=creationflags,
                    preexec_fn=None if os.name == "nt" else _posix_limits,
                )
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                raw_out = (proc.stdout or "")[:MAX_OUTPUT_BYTES]
                raw_err = (proc.stderr or "")[:2000]

                if proc.returncode != 0:
                    had_rte = True
                    verdict = "RUNTIME_ERROR"
                else:
                    actual_norm = _normalize_output(raw_out)
                    expected_norm = _normalize_output(tc["expected_output"])
                    if actual_norm == expected_norm:
                        verdict = "PASSED"
                        passed_count += 1
                        passed_weight += float(tc.get("weight", 1.0))
                    else:
                        verdict = "WRONG_ANSWER"

                case_results.append(
                    CaseExecutionOutput(
                        test_case_id=tc["id"],
                        is_sample=bool(tc["is_sample"]),
                        verdict=verdict,
                        runtime_ms=elapsed_ms,
                        memory_kb=None,
                        actual_output_excerpt=raw_out.strip()[:400] if tc["is_sample"] else None,
                        error_excerpt=(raw_err.strip()[:400] or None) if tc["is_sample"] else None,
                    )
                )
            except subprocess.TimeoutExpired:
                had_tle = True
                elapsed_ms = round(run_timeout_s * 1000.0, 2)
                case_results.append(
                    CaseExecutionOutput(
                        test_case_id=tc["id"],
                        is_sample=bool(tc["is_sample"]),
                        verdict="TLE",
                        runtime_ms=elapsed_ms,
                        memory_kb=None,
                        actual_output_excerpt=None,
                        error_excerpt=f"Time limit exceeded ({time_limit_ms} ms)" if tc["is_sample"] else None,
                    )
                )

    score = round((passed_weight / total_weight) * max_score, 2)
    if passed_count == len(test_cases):
        status = "PASSED"
    elif passed_count > 0:
        status = "PARTIAL"
    elif had_tle:
        status = "TLE"
    elif had_rte:
        status = "RUNTIME_ERROR"
    else:
        status = "FAILED"

    return CodingRunResult(
        status=status,
        passed_count=passed_count,
        total_count=len(test_cases),
        score=score,
        max_score=max_score,
        compile_output="Compiled cleanly with g++ -std=c++17 -O2.",
        execution_environment="ISOLATED_SUBPROCESS_CPP17",
        case_results=case_results,
        limitation_note=(
            "Executed in isolated child OS process with wall-clock timeout, stripped env, and static syscall filter; "
            "for multi-tenant container cgroup/seccomp isolation on free-tier cloud, configure CODE_EXECUTION_API_URL."
        ),
    )


async def execute_code_submission(
    source_code: str,
    language: str,
    test_cases: list[dict[str, Any]],
    time_limit_ms: int = 2000,
    memory_limit_mb: int = 256,
    max_score: float = 50.0,
) -> CodingRunResult:
    """Execute code via configured secure execution adapter. Never evaluates inside FastAPI process."""
    if language.lower() != "cpp":
        return CodingRunResult(
            status="RUNNER_UNAVAILABLE",
            passed_count=0,
            total_count=len(test_cases),
            score=0.0,
            max_score=max_score,
            compile_output=f"Language '{language}' is not enabled yet in this runner (currently supports 'cpp').",
            execution_environment="UNAVAILABLE",
            case_results=[],
        )

    safety_err = validate_cpp_source_safety(source_code)
    if safety_err:
        return CodingRunResult(
            status="REJECTED_UNSAFE",
            passed_count=0,
            total_count=len(test_cases),
            score=0.0,
            max_score=max_score,
            compile_output=safety_err,
            execution_environment="SECURITY_POLICY_GATE",
            case_results=[],
        )

    cap = detect_execution_capability()
    if not cap["operational"]:
        return CodingRunResult(
            status="RUNNER_UNAVAILABLE",
            passed_count=0,
            total_count=len(test_cases),
            score=0.0,
            max_score=max_score,
            compile_output=cap["detail"],
            execution_environment="UNAVAILABLE",
            case_results=[],
            limitation_note=cap["detail"],
        )

    if cap["mode"] == "EXTERNAL_SANDBOX_API":
        return await _execute_via_external_api(
            source_code=source_code,
            language=language,
            test_cases=test_cases,
            time_limit_ms=time_limit_ms,
            max_score=max_score,
        )

    return _execute_isolated_cpp_subprocess(
        source_code=source_code,
        test_cases=test_cases,
        time_limit_ms=time_limit_ms,
        memory_limit_mb=memory_limit_mb,
        max_score=max_score,
        gpp_path=cap["compiler_path"],
    )
