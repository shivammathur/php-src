import json
from pathlib import Path
import subprocess
import sys

directory, revision, flavor, report = sys.argv[1:]
observations = {}
for host, filename in (("exe", "external-shell.exe"), ("dll", "shell-loader.exe")):
    for label, args, stdin in [
        ("shell", ["-a"], b"exit\n"),
        ("writer", ["-r", "echo extension_loaded('readline') ? 'READLINE_LOADED' : 'MISSING';"], b""),
    ]:
        p = subprocess.run([Path(directory) / filename, "-n", *args], input=stdin,
                           capture_output=True, timeout=25)
        result = dict(exit=p.returncode, stdout=p.stdout.decode(errors="replace"),
                      stderr=p.stderr.decode(errors="replace"))
        observations[f"{host}-{label}"] = result
        print(host, label, result, flush=True)

Path(report).write_text(json.dumps(dict(revision=revision, flavor=flavor, cases=observations), indent=2))
# PHP-8.6 registers readline into the EXE's table; the independent DLL owns its own hooks.
assert observations["exe-shell"]["exit"] == 0 and "Interactive shell" in observations["exe-shell"]["stdout"]
assert observations["exe-writer"]["exit"] == 0 and observations["exe-writer"]["stdout"] == "READLINE_LOADED"
assert observations["dll-shell"]["exit"] == 71 and "HOST_SHELL" in observations["dll-shell"]["stdout"]
assert observations["dll-writer"]["exit"] == 0 and "HOST_WRITE:READLINE_LOADED" in observations["dll-writer"]["stdout"]
assert all(f"HOST_CALLBACKS_RETAINED={int(k.startswith('dll-'))}" in v["stderr"] for k, v in observations.items())
