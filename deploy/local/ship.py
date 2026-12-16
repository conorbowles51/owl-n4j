"""Makes the code tree of a shipped image: compiled code only, no source, tests, documents or tooling.

  ship.py --repo /src --out /out --licence-values values.json | --no-licence  [--native patterns.txt] [--jobs N]

What it does, in order, and refuses to finish if any step leaves something behind:
1. copies the packages the images run, without tests, benchmarks, notes and the scripts nothing calls;
2. writes source-digests.json (the SHA-256 of every source file) beside each package, for services/own_source.py;
3. turns licence enforcement on and compiles the licence package to native code (licence/tools/harden.py);
4. compiles the modules named in the native list to native code with Cython;
   and every file that calls a licence check point, whose list (licence-callers.txt) the signing step takes;
5. compiles everything else to Python bytecode, without docstrings that only explain the code, and removes the source.

Bytecode is not encryption: a determined reader can recover readable code from it. Native modules are much harder to
read. Which modules are native is measured and listed in native.txt.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import importlib.util
import json
import marshal
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

# (source folder, folder in the output). The engine's phone_media and ontology are read by the backend by path.
PACKAGES = (("backend", "backend"), ("evidence-engine/app", "evidence-engine/app"),
            ("evidence-engine/alembic", "evidence-engine/alembic"))
FILES = (("evidence-engine/alembic.ini", "evidence-engine/alembic.ini"),
         ("shared/writing-standard.json", "shared/writing-standard.json"))
LEFT_OUT = {"tests", "benchmarks", "__pycache__", "evaluation", "evals"}
LEFT_OUT_FILES = ("*.md", "*.pyc", "*.jsonl", "Dockerfile*", "requirements*.txt", "pytest.ini", ".*", "conftest.py")
# The only scripts the running backend imports (grep "from scripts." backend/services backend/routers).
SCRIPTS = {"__init__.py", "backfill_case_ids.py", "backfill_chunk_embeddings.py", "backfill_entity_metadata.py",
           "backfill_document_summaries.py"}
COMPILED = "1"  # change when the compiler's options change
OPEN_STUBS = {"loupe_licence/__init__.py", "loupe_licence/__main__.py", "loupe_licence/points/__init__.py"}


def copy(repo: Path, out: Path) -> None:
    for source, target in PACKAGES:
        for folder, folders, names in os.walk(repo / source):
            relative = Path(folder).relative_to(repo / source)
            folders[:] = sorted(f for f in folders if f not in LEFT_OUT and not f.startswith("."))
            for name in sorted(names):
                if any(fnmatch.fnmatch(name, pattern) for pattern in LEFT_OUT_FILES):
                    continue
                if source == "backend" and relative.parts[:1] == ("scripts",) and name not in SCRIPTS:
                    continue
                goal = out / target / relative / name
                goal.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path(folder, name), goal)
    for source, target in FILES:
        (out / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo / source, out / target)
    for ini in ("backend/alembic.ini", "evidence-engine/alembic.ini"):
        text = (out / ini).read_text().replace("[alembic]\n", "[alembic]\nsourceless = true\n", 1)
        lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        lines = ["sqlalchemy.url =" if line.startswith("sqlalchemy.url") else line for line in lines]
        (out / ini).write_text("\n".join(lines) + "\n")


def digests(out: Path) -> None:
    for package in ("backend", "evidence-engine"):
        root = out / package
        found = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in sorted(root.rglob("*.py"))}
        (root / "source-digests.json").write_text(json.dumps(found, indent=0, sort_keys=True))


def without_notes(source: str, name: str) -> ast.Module:
    tree = ast.parse(source, filename=name)
    if "__doc__" in source or "StructuredTool" in source:  # command-line help; what a model is told a tool does
        return tree
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            if getattr(node, "decorator_list", None):
                continue  # a decorator may hand the text on: a route's description, a tool's instructions
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.copy_location(ast.Pass(), body[0])]
    return tree


def siblings_compiled(tree: ast.Module, path: Path) -> ast.Module:
    """A migration that loads another one by file name loads its compiled file."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith(".py") \
                and path.with_name(node.value) in names_of(path.parent):
            node.value += "c"
    return tree


@lru_cache(maxsize=None)
def names_of(folder: Path) -> frozenset[Path]:
    return frozenset(folder.glob("*.py"))


def bytecode(out: Path) -> int:
    count = 0
    for versions in out.rglob("versions"):
        names_of(versions)  # before any source is removed
    for path in sorted(out.rglob("*.py")):
        relative = path.relative_to(out).as_posix()
        if any(relative.endswith(stub) for stub in OPEN_STUBS):
            continue
        source = path.read_text(encoding="utf-8")
        tree = without_notes(source, relative)
        if path.parent.name == "versions":
            tree = siblings_compiled(tree, path)
        code = compile(tree, relative, "exec", dont_inherit=True, optimize=0)
        data = importlib.util.MAGIC_NUMBER + (0b01).to_bytes(4, "little")  # hash-based, never checked: no source
        data += importlib.util.source_hash(source.encode()) + marshal.dumps(code)
        path.with_suffix(".pyc").write_bytes(data)
        path.unlink()
        count += 1
    return count


def licence_callers(out: Path) -> list[Path]:
    """The files that call a licence check point. They are signed, so a changed one locks Loupe."""
    return [path for package in ("backend", "evidence-engine") for path in sorted((out / package).rglob("*.py"))
            if "loupe_licence" not in path.relative_to(out).parts and "loupe_licence" in path.read_text("utf-8")]


def shipped_form(path: Path) -> Path:
    built = sorted(path.parent.glob(path.stem + ".*.so")) or [path.with_suffix(".pyc")]
    if len(built) != 1 or not built[0].is_file():
        raise SystemExit(f"{path}: expected one compiled file, found {built}")
    return built[0]


def step(name: str, command: list[str], **kwargs) -> None:
    done = subprocess.run(command, capture_output=True, text=True, **kwargs)
    if done.returncode != 0:
        raise SystemExit(f"{name} could not be compiled:\n{done.stderr[-3000:]}")


def native(out: Path, patterns: list[str], jobs: int, kept: Path | None = None) -> int:
    wanted = []
    for package in ("backend", "evidence-engine"):
        root = out / package
        for path in sorted(root.rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            if "loupe_licence" in relative or path.name in ("__init__.py", "__main__.py"):
                continue
            if any(fnmatch.fnmatch(f"{package}/{relative}", p) for p in patterns if not p.startswith("!")) \
                    and not any(fnmatch.fnmatch(f"{package}/{relative}", p[1:]) for p in patterns if p.startswith("!")):
                wanted.append((root, relative))

    import sysconfig
    include = [sysconfig.get_paths()["include"]]
    suffix = sysconfig.get_config_var("EXT_SUFFIX")

    def one(item):
        root, relative = item
        started = time.monotonic()
        name = relative[:-3].replace("/", ".")
        goal = root / relative
        so = goal.with_name(goal.stem + suffix)
        # A module compiled in an earlier build from the same text, by the same compiler, is used again.
        key = hashlib.sha256("\0".join([COMPILED, sys.version, version("cython"), name]).encode() + goal.read_bytes()).hexdigest()
        if kept and (kept / key).is_file():
            shutil.copyfile(kept / key, so)
            so.chmod(0o755)
            goal.unlink()
            return relative, 0.0, so.stat().st_size
        with tempfile.TemporaryDirectory() as temp:
            c = Path(temp, "m.c")
            step(relative, [sys.executable, "-m", "cython", "-3", "--module-name", name, "-X", "annotation_typing=False",
                            "-X", "emit_code_comments=False", "-X", "binding=True", relative, "-o", str(c)], cwd=root)
            step(relative, ["gcc", "-shared", "-fPIC", "-O1", "-g0", "-w", "-s", *(f"-I{i}" for i in include), str(c),
                            "-o", str(so)])
        if kept:
            kept.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(so, kept / (key + ".part"))
            (kept / (key + ".part")).rename(kept / key)
        goal.unlink()
        return relative, round(time.monotonic() - started, 1), so.stat().st_size

    with ThreadPoolExecutor(jobs) as pool:
        for relative, seconds, size in pool.map(one, wanted):
            print(f"native {relative} {seconds}s {size // 1024} KB", flush=True)
    return len(wanted)


def check(out: Path) -> None:
    wrong = []
    for path in out.rglob("*"):
        relative = path.relative_to(out).as_posix()
        if path.is_dir():
            if path.name in LEFT_OUT or path.name == ".git":
                wrong.append(relative)
        elif path.suffix == ".py" and not any(relative.endswith(stub) for stub in OPEN_STUBS):
            wrong.append(relative)
        elif path.suffix in (".c", ".pem", ".key", ".md", ".ts", ".tsx", ".map") or path.name.startswith(".env"):
            wrong.append(relative)
    if wrong:
        raise SystemExit(f"left in the shipped tree: {wrong[:20]}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    licence = parser.add_mutually_exclusive_group(required=True)
    licence.add_argument("--licence-values", type=Path)
    licence.add_argument("--no-licence", action="store_true", help="an image for our own tests; never shipped")
    parser.add_argument("--native", type=Path)
    parser.add_argument("--kept", type=Path, help="folder of modules compiled in earlier builds")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    copy(args.repo, args.out)
    digests(args.out)
    callers = licence_callers(args.out)
    if not args.no_licence:
        subprocess.run([sys.executable, str(args.repo / "licence/tools/harden.py"), "build", "--package",
                        str(args.out / "backend/loupe_licence"), "--values", str(args.licence_values)], check=True)
    if args.native:
        patterns = [line.strip() for line in args.native.read_text().splitlines()
                    if line.strip() and not line.startswith("#")]
        print(native(args.out, patterns, args.jobs, args.kept), "modules compiled to native code")
    print(bytecode(args.out), "modules compiled to bytecode")
    check(args.out)
    (args.out.parent / "licence-callers.txt").write_text("".join(f"{shipped_form(path)}\n" for path in callers))
    print(len(callers), "files call a licence check point")


if __name__ == "__main__":
    main()
