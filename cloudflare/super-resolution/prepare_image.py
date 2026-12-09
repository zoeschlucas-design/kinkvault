"""Stage an isolated Docker context containing only the synthetic benchmark."""

from pathlib import Path
from shutil import copyfile, copytree

here = Path(__file__).resolve().parent
repo = here.parents[1]
target = here / ".image"
target.mkdir(exist_ok=True)
for name in ("Dockerfile", "benchmark.py", "server.py"):
    copyfile(here / name, target / name)
for name in ("super_resolution.py", "requirements-super-resolution.txt"):
    copyfile(repo / "scripts" / name, target / name)
copytree(repo / "scripts/models/fsrcnn", target / "models/fsrcnn", dirs_exist_ok=True)
