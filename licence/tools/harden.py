"""Turns licence enforcement on in an image being built, compiles it, and signs the list of shipped files.

  harden.py build  --package /app/loupe_licence --values values.json [--compile FILE ...]
  harden.py seal   --package /app/loupe_licence --values values.json --key /run/secrets/release_key [--file FILE ...]
  harden.py verify --package /app/loupe_licence

``values.json`` holds public values only (public keys, the server's address and certificate). The release key is given as
a BuildKit secret, so it is never in a layer. Needs Cython, setuptools and a C compiler, which the build then removes.
"""
import argparse
import ast
import importlib
import json
import os
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

VALUES = ("LICENCE_KEYS", "RELEASE_KEYS", "SERVER_URL", "SERVER_CERT")
BUILD_LINE = "from loupe_licence import _build as B  # harden: build values\n"
STUBS = {"__init__.py", "__main__.py"}


def literal(values: dict) -> dict:
    missing = [name for name in VALUES if not values.get(name)]
    if missing:
        raise SystemExit(f"values file lacks {', '.join(missing)}")
    return {"ENFORCED": True, "SHIPPED_LIST": "shipped.json", **{name: values[name] for name in VALUES}}


def core_source(package: Path, built: dict) -> str:
    text = (package / "_core.py").read_text()
    if text.count(BUILD_LINE) != 1:
        raise SystemExit("_core.py: the build values line is not where it is expected")
    block = "class B:\n" + "".join(f"    {name} = {value!r}\n" for name, value in built.items())
    return text.replace(BUILD_LINE, "\n\n" + block + "\n\n")


def prepare(package: Path, values: dict) -> None:
    """The source form of the shipped package: every check point self-contained."""
    built = literal(values)
    core = core_source(package, built)
    for point in sorted((package / "points").glob("*.py")):
        if point.name in STUBS:
            continue
        lines = point.read_text().splitlines(keepends=True)
        marked = [i for i, line in enumerate(lines) if line.startswith("from loupe_licence._core import")]
        if len(marked) != 1:
            raise SystemExit(f"{point.name}: expected one line importing the verifier")
        point.write_text("".join(lines[:marked[0]]) + core + "".join(lines[marked[0] + 1:]))
    (package / "_core.py").write_text(core)
    (package / "_build.py").write_text("".join(f"{name} = {value!r}\n" for name, value in built.items()))


def compile_files(root: Path, files: list[Path]) -> None:
    """Each .py becomes a native module beside it; the .py and .c are removed."""
    with tempfile.TemporaryDirectory() as temp:
        script = Path(temp, "setup.py")
        names = {str(f.relative_to(root).with_suffix("")).replace("/", "."): str(f.relative_to(root)) for f in files}
        script.write_text(
            "from setuptools import Extension, setup\nfrom Cython.Build import cythonize\n"
            f"names = {names!r}\n"
            "setup(name='loupe', packages=[], py_modules=[], ext_modules=cythonize([Extension(n, [p], "
            "extra_compile_args=['-O1', '-g0'], extra_link_args=['-s']) for n, p in names.items()], "
            "compiler_directives={'language_level': 3, 'annotation_typing': False, 'emit_code_comments': False}))\n")
        subprocess.run([sys.executable, str(script), "-q", "build_ext", "--inplace", "--build-temp", temp],
                       cwd=root, check=True)
    for file in files:
        if not list(file.parent.glob(file.stem + ".*.so")):
            raise SystemExit(f"{file} was not compiled")
        file.unlink()
        file.with_suffix(".c").unlink(missing_ok=True)


def refuse_open_code(files: list[Path]) -> None:
    """The entry files ship as readable source, so they may only import and call: no function or class of ours."""
    for stub in sorted({file.parent / name for file in files for name in STUBS}):
        if stub.exists() and any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))
                                 for node in ast.walk(ast.parse(stub.read_text()))):
            raise SystemExit(f"{stub} would ship as readable source: move its code into a module that is compiled")


def build(package: Path, values: dict, more: list[Path]) -> None:
    refuse_open_code([package / "_core.py", package / "points/_", *more])
    prepare(package, values)
    own = [p for p in sorted(package.rglob("*.py")) if p.name not in STUBS]
    compile_files(package.parent, own + more)


def seal(package: Path, values: dict, key_path: Path, more: list[Path]) -> int:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    key = load_pem_private_key(key_path.read_bytes(), None)
    files = [p for p in sorted(package.rglob("*")) if p.suffix in {".py", ".so"}] + more
    # Relative to the package, so the tree may be built in one folder and shipped in another.
    body = {"files": {os.path.relpath(p.resolve(), package): sha256(p.read_bytes()).hexdigest() for p in files}}
    sys.path.insert(0, str(package.parent))
    from loupe_licence.documents import sign
    (package / "shipped.json").write_text(json.dumps(sign("loupe-files", body, key, next(iter(values["RELEASE_KEYS"])))))
    for path in [package, *package.rglob("*")]:  # readable by a service that does not run as root
        path.chmod(0o755 if path.is_dir() else 0o644)
    return len(files)


def verify(package: Path) -> None:
    """Fails unless the package is compiled and every check point is locked on a machine with no licence."""
    source = [str(p) for p in package.rglob("*.py") if p.name not in STUBS]
    if source:
        raise SystemExit(f"source left in the image: {source}")
    sys.path.insert(0, str(package.parent))
    from loupe_licence.errors import LicenceLocked
    with tempfile.TemporaryDirectory() as empty:
        os.environ["LOUPE_LICENCE_DIR"] = empty
        points = sorted(p.name.split(".")[0] for p in (package / "points").glob("*.so"))
        if len(points) < 9:
            raise SystemExit(f"only {len(points)} check points were built")
        for point in points:
            try:
                importlib.import_module(f"loupe_licence.points.{point}").require()
            except LicenceLocked as locked:
                if locked.code == "no_licence":
                    continue
                raise SystemExit(f"{point}: {locked.code}") from None
            raise SystemExit(f"{point} is open without a licence")
    print(f"{len(points)} check points locked without a licence")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["build", "seal", "verify"])
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--values", type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--compile", type=Path, nargs="*", default=[])
    parser.add_argument("--file", type=Path, nargs="*", default=[])
    args = parser.parse_args()
    package = args.package.resolve()
    if args.step == "verify":
        verify(package)
        return
    values = json.loads(args.values.read_text())
    if args.step == "build":
        build(package, values, [p.resolve() for p in args.compile])
    else:
        print(f"{seal(package, values, args.key, args.file)} files signed")


if __name__ == "__main__":
    main()
