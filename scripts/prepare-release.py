"""Set repository coordinates before committing the public release."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("repository", help="GitHub OWNER/REPO")
args = parser.parse_args()
if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", args.repository):
    parser.error("Expected GitHub OWNER/REPO")
url = "https://github.com/" + args.repository
config = ROOT / "addon/config.yaml"
config.write_text(re.sub(r"^image: .+$", "image: ghcr.io/" + args.repository.lower(), config.read_text(), flags=re.M))
(ROOT / "repository.yaml").write_text(f"name: GigaEdge-HA\nurl: {url}\nmaintainer: {args.repository.split('/')[0]}\n")
manifest = ROOT / "custom_components/gigaedge/manifest.json"
metadata = json.loads(manifest.read_text())
metadata["documentation"] = url
manifest.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
