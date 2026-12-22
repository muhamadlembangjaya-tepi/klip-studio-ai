"""Offline-model preparation helper for Windows installer; no shell quoting tricks."""
from pathlib import Path
import argparse
import shutil
import tempfile

REQUIRED = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
REPO = "Systran/faster-whisper-small"

def complete(path):
    path = Path(path)
    return all((path / x).is_file() and (path / x).stat().st_size > 0 for x in REQUIRED)

def prepare_model(dst, reuse=None, download=None):
    dst = Path(dst).resolve()
    if complete(dst):
        return "EXISTING"
    if reuse and not dst.exists():
        reuse = Path(reuse).resolve()
        if complete(reuse) and reuse != dst:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".akc-asr-", dir=dst.parent) as temp:
                stage = Path(temp) / "small"
                # Copy model files, not cache, virtualenv, logs, or unrelated media.
                stage.mkdir()
                for filename in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt",
                                 "vocabulary.json", "preprocessor_config.json", "README.md"):
                    src = reuse / filename
                    if src.is_file():
                        shutil.copy2(src, stage / filename)
                if not complete(stage):
                    raise RuntimeError("Reused model incomplete")
                if dst.exists():
                    raise RuntimeError("Model destination changed while copying")
                stage.replace(dst)
            return "REUSED"
    if download is None:
        from huggingface_hub import snapshot_download
        download = snapshot_download
    download(repo_id=REPO, local_dir=str(dst))
    if not complete(dst):
        raise RuntimeError("Model download incomplete")
    return "DOWNLOADED"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--reuse", type=Path)
    a = p.parse_args()
    dst = a.root / "asr_models" / "small"
    status = prepare_model(dst, a.reuse)
    print("ASR MODEL:", status, flush=True)
    # Load with the same CPU mode used by the runtime worker. No online inference.
    from faster_whisper import WhisperModel
    model = WhisperModel(str(dst), device="cpu", compute_type="int8",
                         local_files_only=True, cpu_threads=2, num_workers=1)
    del model
    print("ASR MODEL LOAD PASS", flush=True)

if __name__ == "__main__":
    main()
