import json
from pathlib import Path
import subprocess
import sys

exe, revision, flavor, report = sys.argv[1:]
observations = {}
for label, args, stdin in [
    ("shell", ["-a"], b"exit\n"),
    ("writer", ["-r", "echo extension_loaded('readline') ? 'READLINE_LOADED' : 'MISSING';"], b""),
]:
    p = subprocess.run([exe, "-n", *args], input=stdin, capture_output=True, timeout=25)
    result = dict(exit=p.returncode, stdout=p.stdout.decode(errors="replace"), stderr=p.stderr.decode(errors="replace"))
    observations[label] = result
    print(label, result, flush=True)

Path(report).write_text(json.dumps(dict(revision=revision, flavor=flavor, cases=observations), indent=2))
assert "READLINE_LOADED" in observations["writer"]["stdout"] and observations["writer"]["exit"] == 0
if revision == "PHP-8.6":
    assert observations["shell"]["exit"] == 71 and "HOST_SHELL" in observations["shell"]["stdout"]
    assert "HOST_WRITE:READLINE_LOADED" in observations["writer"]["stdout"]
    assert all("HOST_CALLBACKS_RETAINED=1" in x["stderr"] for x in observations.values())
