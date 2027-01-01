"""Download the models that run on this computer. Once, about 1 GB.

    python -m src.live.fetch                 # recogniser, turn detector and voice
    python -m src.live.fetch turn kokoro     # only some of them

Every file has a fixed version and a checksum. A file that does not match is not kept.
"""

from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

MODELS = Path(os.getenv("LIVE_MODELS", "data/models"))


@dataclass(frozen=True)
class File:
    path: str
    url: str
    sha256: str
    size: int


_HF = "https://huggingface.co/{}/resolve/{}/{}"
_PARAKEET = ("istupakov/parakeet-tdt-0.6b-v3-onnx", "14bad591109f9512ad41f964d38c55b3c5d4a67e")
_KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"

FILES: dict[str, tuple[File, ...]] = {
    "parakeet": tuple(File(f"parakeet/{n}", _HF.format(*_PARAKEET, n), sha, size) for n, sha, size in (
        ("config.json", "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c", 221),
        ("vocab.txt", "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d", 93939),
        ("decoder_joint-model.int8.onnx", "4a4a463225c6fb65618ce2d26b4a38e825a372a170b7dcbc1cd23a3e6d6dc5b0", 23543873),
        ("encoder-model.int8.onnx", "9aae7296cc0207f48dab8f983a8a359ec21cf7bdc224d0e70af1a817681cc441", 636386400))),
    "turn": (File("turn/smart-turn-v3.2-cpu.onnx",
                  _HF.format("pipecat-ai/smart-turn-v3", "f766f81d3cfdf7737ac64aad813d91bbfd56bf93", "smart-turn-v3.2-cpu.onnx"),
                  "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f", 8679182),),
    "kokoro": (File("kokoro/kokoro-v1.0.onnx", _KOKORO + "kokoro-v1.0.onnx",
                    "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5", 325532387),
               File("kokoro/voices-v1.0.bin", _KOKORO + "voices-v1.0.bin",
                    "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d", 28214398)),
}


def have(name: str, folder: Path = MODELS) -> bool:
    return all((folder / f.path).exists() for f in FILES[name])


def keep(file: File, folder: Path, chunks: Iterator[bytes]) -> None:
    """Write next to the target and move it there only when the checksum is right."""
    target = folder / file.path
    target.parent.mkdir(parents=True, exist_ok=True)
    part, seen, n = target.with_name(target.name + ".part"), hashlib.sha256(), 0
    try:
        with part.open("wb") as out:
            for c in chunks:
                out.write(c)
                seen.update(c)
                n += len(c)
                if sys.stdout.isatty():
                    print(f"\r  {target.name}  {n / max(file.size, 1):4.0%}", end="", flush=True)
        if seen.hexdigest() != file.sha256:
            raise ValueError(f"{target.name} is not the file it should be. It was not kept.")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def main(names: list[str]) -> None:
    import httpx
    unknown = set(names) - set(FILES)
    if unknown:
        raise SystemExit(f"Unknown: {', '.join(sorted(unknown))}. Choose from {', '.join(FILES)}.")
    for name in names or list(FILES):
        for f in FILES[name]:
            if (MODELS / f.path).exists():
                continue
            print(f"{name}: {Path(f.path).name}, {f.size / 1e6:.0f} MB")
            with httpx.stream("GET", f.url, follow_redirects=True, timeout=60) as r:
                r.raise_for_status()
                keep(f, MODELS, r.iter_bytes(1 << 20))
        print(f"{name}: ready")


if __name__ == "__main__":
    main(sys.argv[1:])
