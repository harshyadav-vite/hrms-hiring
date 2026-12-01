"""Convert every .woff2 in a folder to .ttf (used by Dockerfile.server for LibreOffice fonts)."""

import pathlib
import sys

from fontTools.ttLib import TTFont

source, target = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
count = 0
for path in sorted(source.glob("*.woff2")):
    font = TTFont(path)
    font.flavor = None
    font.save(target / (path.stem + ".ttf"))
    count += 1
if count == 0:
    sys.exit("no woff2 fonts found")
print(f"converted {count} fonts")
