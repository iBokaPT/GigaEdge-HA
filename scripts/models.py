"""Install the locked model parts in one directory and verify every file."""
import argparse
import concurrent.futures
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / ".local/src/giga-edge-sdk/example/offline_assistant/model"


def matches(path, spec):
    if not path.is_file() or path.stat().st_size != spec["bytes"]:
        return False
    if "sha256" in spec:
        digest = hashlib.sha256()
        expected = spec["sha256"]
    else:
        digest = hashlib.sha1(f"blob {spec['bytes']}\0".encode())
        expected = spec["git_blob"]
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected


def install(task):
    path, url, spec, offline = task
    if matches(path, spec):
        return
    if offline:
        raise ValueError(f"Файл отсутствует или повреждён: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        partial = Path(tmp.name)
    try:
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                        "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "20",
                        "--retry", "3", "--output", str(partial), url], check=True)
        if not matches(partial, spec):
            raise ValueError(f"Ошибка проверки файла: {path}")
        partial.chmod(0o644)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    tasks = []
    for repo, lock in json.loads((ROOT / "locks/models.json").read_text()).items():
        for name, spec in lock["files"].items():
            rel = name if "/" in name else f"licenses/{repo.split('/')[-1]}/{name}"
            url = f"https://huggingface.co/{repo}/resolve/{lock['revision']}/{name}"
            tasks.append((args.dest / rel, url, spec, args.verify))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(install, tasks))
    print(f"Проверено файлов: {len(tasks)}, байт: {sum(item[2]['bytes'] for item in tasks)}")


if __name__ == "__main__":
    main()
