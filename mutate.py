from pathlib import Path
import subprocess
import sys
import tempfile

source = Path("service.py").read_text()
for old, new in [
    ("return 403", "return 202"),
    ("else 409", "else 200"),
    ('if kind == "denied":', 'if kind == "ok":'),
    ("LIMIT 100", "LIMIT 1"),
    ("WHERE status=403", "WHERE status=200"),
]:
    assert source.count(old) == 1, old
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "service.py").write_text(source.replace(old, new))
        (root / "test_service.py").write_bytes(Path("test_service.py").read_bytes())
        run = subprocess.run(
            [sys.executable, "-B", "-m", "unittest"],
            cwd=root,
            capture_output=True,
            timeout=25,
        )
        if run.returncode != 1 or b"FAIL:" not in run.stderr:
            raise SystemExit(f"Survived or invalid mutant: {old}")
        print("Detected", old)
