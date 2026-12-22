"""Build the release assets Smaller Talk downloads: the archive, its signature and the public key.

    python3.13 package.py OUTPUT_DIR [--simon PATH] [--secret-key minisign.key --public-key minisign.pub]

Without keys only the archive is written; it cannot be installed from GitHub unsigned.
Nothing is uploaded. For Apple Silicon releases, --simon supplies the executable instead of asking users to locate it.
"""
import argparse
import base64
import gzip
import io
import json
from pathlib import Path
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
ARCHIVE = "smaller-talk-extension.tar.gz"


def build(out, simon=None):
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((HERE / "extension.json").read_text("utf-8"))
    if simon:
        manifest["files"].append("bin/simon-says")
        manifest["settings"] = [s for s in manifest["settings"] if s["name"] != "simon"]
        for helper in ("chat", "panel"):
            args = manifest[helper]["args"]
            args[args.index("{setting:simon}")] = "{package}/bin/simon-says"
    names = ["extension.json", *manifest["files"]]
    target = out / ARCHIVE
    with open(target, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as zipped, \
            tarfile.open(fileobj=zipped, mode="w") as tar:
        for name in names:
            binary = name == "bin/simon-says"
            path = simon if binary else HERE / name
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{name} is not a plain file")
            data = path.read_bytes()
            if name == "extension.json" and simon:
                data = json.dumps(manifest, indent=2).encode()
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755 if binary else 0o644
            tar.addfile(info, io.BytesIO(data))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path)
    parser.add_argument("--simon", type=Path)
    parser.add_argument("--secret-key", type=Path)
    parser.add_argument("--public-key", type=Path)
    args = parser.parse_args()
    if bool(args.secret_key) != bool(args.public_key):
        parser.error("give both --secret-key and --public-key, or neither")
    if args.public_key:
        lines = args.public_key.read_text("utf-8").strip().splitlines()
        public = lines[-1].strip() if lines else ""
        try:
            raw = base64.b64decode(public, validate=True)
        except ValueError:
            parser.error("Invalid Minisign public key")
        if len(raw) != 42 or raw[:2] != b"Ed":
            parser.error("Smaller Talk requires a Minisign Ed25519 key (minisign -G -E with Minisign 2)")
    if args.secret_key and not args.simon:
        parser.error("Provide the Apple Silicon Simon executable with --simon")
    if args.simon:
        subprocess.run(["lipo", str(args.simon), "-verify_arch", "arm64"], check=True)
        subprocess.run(["codesign", "--verify", "--strict", args.simon], check=True)
    archive = build(args.output, args.simon)
    if args.secret_key:
        signature = archive.with_suffix(".gz.minisig")
        subprocess.run(["minisign", "-S", "-s", args.secret_key, "-m", archive, "-x", signature], check=True)
        subprocess.run(["minisign", "-V", "-P", public, "-m", archive, "-x", signature], check=True)
        (args.output / "smaller-talk-extension.pub").write_text(public + "\n", encoding="ascii")
    print(archive)
