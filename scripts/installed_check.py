"""Verify the built wheel in a fresh, dependency-free runtime environment."""

import json
import os
import subprocess
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"


def main():
    BUILD.mkdir(exist_ok=True)
    wheels = sorted((ROOT / "dist").glob("project100_safe_sync-*.whl"))
    if len(wheels) != 1:
        raise RuntimeError("Expected exactly one built project wheel")
    with tempfile.TemporaryDirectory(prefix="installed-check-", dir=BUILD) as temporary:
        scratch = Path(temporary).resolve()
        environment = scratch / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python = environment / "bin/python"
        env = dict(os.environ, PIP_CACHE_DIR=str(BUILD / "pip-cache"), PYTHONNOUSERSITE="1")
        env.pop("PYTHONPATH", None)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--no-index", "--no-deps", str(wheels[0])],
            cwd=scratch,
            env=env,
            check=True,
            timeout=60,
        )
        subprocess.run(
            [
                str(python),
                "-I",
                "-c",
                "import pathlib,p100sync,sys; assert pathlib.Path(p100sync.__file__).is_relative_to(sys.prefix)",
            ],
            cwd=scratch,
            env=env,
            check=True,
            timeout=10,
        )
        source, destination = scratch / "source", scratch / "destination"
        source.mkdir()
        destination.mkdir()
        (source / "sample.txt").write_text("synthetic installed-wheel fixture\n")

        def invoke(command, *flags):
            result = subprocess.run(
                [
                    str(python),
                    "-I",
                    "-m",
                    "p100sync",
                    command,
                    str(source),
                    str(destination),
                    *flags,
                ],
                cwd=scratch,
                env=env,
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )
            return json.loads(result.stdout)

        assert invoke("plan")["counts"]["missing"] == 1
        assert not list(destination.iterdir())
        assert invoke("apply", "--confirm-copy-missing")["counts"]["copied"] == 1
        assert (source / "sample.txt").read_bytes() == (destination / "sample.txt").read_bytes()
        assert invoke("apply", "--confirm-copy-missing")["counts"]["identical"] == 1
        console = environment / "bin/p100-sync"
        help_result = subprocess.run(
            [str(console), "--help"],
            cwd=scratch,
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        assert "usage:" in help_result.stdout
        console_plan = subprocess.run(
            [str(console), "plan", str(source), str(destination)],
            cwd=scratch,
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        assert json.loads(console_plan.stdout)["counts"]["identical"] == 1
        print(
            "Installed wheel: isolated import, module/console CLI, dry run, verified copy and repeat no-op PASS"
        )


if __name__ == "__main__":
    main()
