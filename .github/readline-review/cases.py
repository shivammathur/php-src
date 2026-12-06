import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback


def fresh_worker(config_path):
    cfg = json.loads(config_path.read_text())
    case = config_path.parent
    child = None
    try:
        # This worker starts with CREATE_NEW_CONSOLE. Pass its actual console
        # output handle to PHP, but attach an anonymous pipe to PHP's stdin.
        import msvcrt
        from ctypes import wintypes
        console = os.open("CONOUT$", os.O_RDWR | os.O_BINARY)
        try:
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(console))
            if not ctypes.windll.kernel32.SetConsoleCursorPosition(handle, 0):
                raise ctypes.WinError()
            child = subprocess.Popen(cfg["args"], cwd=cfg["cwd"],
                                     stdin=subprocess.PIPE, stdout=console, stderr=console)
        finally:
            os.close(console)
        deadline = time.monotonic() + 20
        while not (case / "ready").exists():
            if child.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"PHP did not reach probe startup, exit={child.poll()}")
            time.sleep(0.02)
        if not ctypes.windll.kernel32.FreeConsole():
            raise ctypes.WinError()
        child.communicate(cfg["input"].encode(), timeout=20)
        result = {"exit": child.returncode}
    except BaseException:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait()
        result = {"error": traceback.format_exc()}
    (case / "worker.json").write_text(json.dumps(result))


def run_suite(work, revision, flavor, report):
    runtime = work / "runtime"
    pgo = runtime / "php.exe"
    headers = work / "headers" / "php.exe"
    no_headers = work / "no-headers" / "php.exe"
    dll = work / "compiler" / "dll-host.exe"
    probe = work / "compiler" / "review_probe.dll"
    output = {"revision": revision, "flavor": flavor, "cases": {}}
    cases = output["cases"]
    errors = []
    shell_input = """file_put_contents(getenv('READLINE_MARKER'), 'shell');\nexit\n"""
    script_input = """<?php file_put_contents(getenv('READLINE_MARKER'), 'stdin'); exit(42); ?>\nexit\n"""
    direct = """file_put_contents(getenv('READLINE_MARKER'), 'direct'); echo 'DIRECT_OK'; exit(43);"""

    def observe(name, exe, options, data="", hook="none", fresh=False):
        case = work / "observations" / name
        case.mkdir(parents=True)
        trace, marker = case / "trace", case / "marker"
        env = os.environ.copy()
        env.update(READLINE_TRACE=str(trace), READLINE_MARKER=str(marker),
                   READLINE_HOOK=hook, READLINE_PROBE=str(probe), USERPROFILE=str(case))
        if hook == "retained":
            env["READLINE_KEEP_WRAPPER"] = "1"
        args = [str(exe), "-n", "-d", f"extension={probe}", *options]
        if fresh:
            env.update(READLINE_FRESH="1", READLINE_READY=str(case / "ready"))
            cfg = {"args": args, "cwd": str(runtime), "input": data}
            config_path = case / "config.json"
            config_path.write_text(json.dumps(cfg))
            subprocess.run([sys.executable, __file__, "--worker", str(config_path)],
                           env=env, creationflags=subprocess.CREATE_NEW_CONSOLE, check=True, timeout=50)
            result = json.loads((case / "worker.json").read_text())
            if "error" in result:
                raise RuntimeError(result["error"])
        else:
            process = subprocess.run(args, input=data.encode(), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, cwd=runtime, env=env, timeout=25)
            result = {"exit": process.returncode, "stdout": process.stdout.decode(errors="replace").strip()}
        if not trace.exists():
            raise RuntimeError(f"{name}: missing observer: {result}")
        result.update(dict(line.split("=", 1) for line in trace.read_text().splitlines()))
        result["marker"] = marker.read_text() if marker.exists() else None
        cases[name] = result
        print(name, json.dumps(result), flush=True)
        report.write_text(json.dumps(output, indent=2))
        if hook != "none":
            assert result["after_hook_owner"].lower() == "review_probe.dll", name
            assert result["after_hook_owner_exports_getter"] == "0", name
        assert result["stdin_pipe"] == "1", name
        if fresh:
            assert (result["stdout_console"], result["own_console"], result["cursor"],
                    result["console_processes"], result["screen_read"]) == ("1", "1", "0,0", "1", "1"), name
        return result

    def exercise(name, *args, **kwargs):
        try:
            return observe(name, *args, **kwargs)
        except Exception:
            details = traceback.format_exc()
            errors.append(name)
            cases.setdefault(name, {})["harness_error"] = details
            report.write_text(json.dumps(output, indent=2))
            print(name, details, flush=True)
            return {"stdout": "", "exit": None, "marker": None}

    def check(passed, label):
        if not passed:
            errors.append(label)
            print("Failed control:", label, flush=True)

    for hook in ("none", "early", "late"):
        loaded = exercise(f"release-loaded-{hook}", pgo,
                          ["-r", """echo PHP_VERSION,'|',(int)PHP_ZTS,'|',(int)extension_loaded('readline'),'|',(int)extension_loaded('review_probe');"""],
                          hook=hook)
        check(loaded["stdout"] == "8.6.2-dev|" + ("1" if flavor == "ts" else "0") + "|1|1", f"loaded-{hook}")
        shell = exercise(f"release-shell-{hook}", pgo, ["-a"], shell_input, hook)
        if hook == "none":
            check(shell["marker"] == "shell" and shell["exit"] == 0, "unwrapped release shell")

    for label, exe in (("release", pgo), ("headers", headers), ("no-headers", no_headers)):
        redirected = exercise(f"{label}-pipe-output-control", exe, [], script_input)
        check(redirected["exit"] == 42 and redirected["marker"] == "stdin", f"{label} redirected script")
        repl = exercise(f"{label}-explicit-a-control", exe, ["-a"], shell_input)
        check(repl["exit"] == 0 and repl["marker"] == "shell", f"{label} explicit shell")
        exercise(f"{label}-fresh-console-stdin", exe, [], script_input, fresh=True)
        exercise(f"{label}-fresh-console-r", exe, ["-r", direct], fresh=True)

    for hook in ("none", "late", "retained"):
        run = exercise(f"custom-shutdown-{hook}", no_headers, ["-r", "echo 'OK';"], hook=hook)
        check(run["exit"] == 0 and run["stdout"] == "OK", f"{hook} shutdown control")
    for hook in ("none", "early"):
        exercise(f"dll-host-shell-{hook}", dll, ["-a"], shell_input, hook)
    if errors:
        raise RuntimeError("Invalid controls: " + ", ".join(errors))


if __name__ == "__main__":
    if sys.argv[1] == "--worker":
        fresh_worker(Path(sys.argv[2]))
    else:
        run_suite(Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4]))
