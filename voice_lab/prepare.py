"""Cache only model data during setup. Avoid network calls at audition time."""
import json
from pathlib import Path
from time import sleep

from huggingface_hub import snapshot_download
from . import HOME, MODELS

PATTERNS = ["*.json", "*.safetensors", "*.txt", "*.model", "*.jinja", "*.tiktoken"]


def installed(key, repo):
    try:
        manifest = json.loads((HOME / (key + ".files")).read_text(encoding="utf-8"))
        if manifest["repo"] != repo:
            return False
        root = Path(snapshot_download(repo, local_files_only=True, allow_patterns=PATTERNS))
        return all((root / name).stat().st_size == size
                   for name, size in manifest["files"].items())
    except (ValueError, KeyError, OSError):
        return False


def prepare():
    for key, repo in MODELS.items():
        if installed(key, repo):
            continue
        # An interrupted large download can leave a usable partial snapshot.
        # Only mark complete after snapshot_download has fetched every file.
        print(f"Preparing {repo}…", flush=True)
        for attempt in range(4):
            try:
                root = Path(snapshot_download(repo, allow_patterns=PATTERNS, max_workers=3))
                files = {str(p.relative_to(root)): p.stat().st_size
                         for p in root.rglob("*") if p.is_file()}
                if not any(name.endswith(".safetensors") for name in files):
                    raise RuntimeError("Missing model weights")
                (HOME / (key + ".files")).write_text(
                    json.dumps({"repo": repo, "files": files}), encoding="utf-8")
                break
            except Exception as exc:
                if attempt == 3:
                    raise
                print(f"{type(exc).__name__} while downloading {key}. Retrying…", flush=True)
                sleep(2 ** (attempt + 1))
    print("Voice Lab models are ready.")


if __name__ == "__main__":
    prepare()
