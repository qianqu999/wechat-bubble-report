"""Run "python -B verify.py" offline. Add --build to regenerate the small release ZIP."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import re
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / "wechat-bubble-report"
ARCHIVE = ROOT / "wechat-bubble-report.zip"
# No recursive collection of files from a user's working tree.
FILES = """
SKILL.md
agents/openai.yaml
assets/example.json assets/fiction.csv assets/layout.css assets/team.csv assets/team.json
references/io.md references/macos.md references/setup.md references/story.md references/windows.md
scripts/bootstrap.py scripts/capture.py scripts/history_common.py scripts/history_scan.py
scripts/mac_history.py scripts/mac_layout.py scripts/posters.py scripts/render.py scripts/report.py
scripts/requirements-mac-render.txt scripts/requirements-mac.txt scripts/requirements-ocr.txt
scripts/requirements-render.txt scripts/requirements-windows.txt
scripts/start-mac.sh scripts/start.ps1 scripts/transcript.py scripts/win_history.py
""".split()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def inputs():
    entries = {}
    for name in sorted(FILES + ["LICENSE"]):
        source = ROOT / name if name == "LICENSE" else SKILL / name
        require(source.resolve() == source and source.is_file(), f"Unexpected source: {name}")
        raw = source.read_bytes()
        text = raw.decode("utf-8")
        if name.endswith(".py"):
            compile(text, name, "exec")
        if name.endswith(".sh"):
            require(b"\r" not in raw, "Mac launcher must use LF endings")
        entries[f"{SKILL.name}/{name}"] = raw
    return entries


def package(entries):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for path, raw in entries.items():
            info = ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if path.endswith(".sh") else 0o100644) << 16
            archive.writestr(info, raw, compress_type=ZIP_DEFLATED, compresslevel=9)
    return stream.getvalue()


def inspect_examples():
    sys.path.insert(0, str(SKILL / "scripts"))
    from report import material
    from transcript import statistics
    from posters import pages
    from history_common import check_title

    for name, expected in [("example.json", (53, 19, 11)), ("team.json", (10, 4, 5))]:
        path = SKILL / "assets" / name
        _, plan, _, rows, _ = material(path)
        stats = statistics(rows)
        panels = pages(plan, rows, stats, path.parent)
        actual = len(rows), stats["days"], len(panels)
        require(actual == expected, f"Check {name}: {actual} != {expected}")
        print(name, actual)
    require(check_title("与“松子”的聊天记录", "松子"), "Exact title failed")
    require(not check_title("与“松子二号”的聊天记录", "松子"), "Partial title accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    options = parser.parse_args()
    entries = inputs()
    inspect_examples()
    if options.build:
        require(not ARCHIVE.is_symlink(), "Refusing to replace a symbolic link")
        ARCHIVE.write_bytes(package(entries))
    with ZipFile(ARCHIVE) as archive:
        require(archive.testzip() is None, "Invalid archive")
        require(sorted(archive.namelist()) == sorted(entries), "Unexpected release contents")
        for name, raw in entries.items():
            require(archive.read(name) == raw, f"Rebuild needed: {name}")
    for doc in [ROOT / "README.md", SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]:
        for href in re.findall(r"\]\(([^)\s]+)\)", doc.read_text(encoding="utf-8")):
            if href.startswith(("https://", "#")):
                continue
            target = (doc.parent / href.split("?")[0].split("#")[0]).resolve()
            require(target.is_relative_to(ROOT) and target.is_file(), f"Broken link: {href}")
    print(f"{len(entries)} files, SHA-256 {hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
