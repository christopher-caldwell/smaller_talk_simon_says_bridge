"""Connect a trusted workspace to one Smaller Talk profile. Never replace a binding."""
import argparse
import json
import os
from pathlib import Path
import sys

import workspace


def configure(config_path, root, profile, inbox, review, share_thread_history=False):
    config_path = config_path.resolve(strict=True)
    root = root.resolve(strict=True)
    config = workspace.load_config(config_path)
    if not profile.is_dir() or not root.is_dir():
        raise ValueError("Choose an existing Smaller Talk data folder and project folder.")
    if not all(workspace._inside(Path(f["project"]), root) for f in config["workflows"].values()):
        raise ValueError("Each workflow project must be in the selected folder.")
    if not inbox.strip() or len(inbox) > 80:
        raise ValueError("Supply a short display name for the configured chat.")
    here = Path(__file__).resolve().parent
    chat = config["chat"]
    panel_args = [str(here / "panel.py"), "--workspace", str(config_path),
                  "--project-root", str(root), "--inbox-name", inbox]
    if review:
        panel_args.append("--review-checkpoints")
    files = {
        profile / "chat-extension.json": dict(id="simon-local", panel="simon", chat=chat, command=sys.executable,
            args=[str(here / "bridge.py"), "--workspace", str(config_path), "--chat", chat]),
        profile / "panels/simon.json": dict(id="simon", name="Simon Says", command=sys.executable,
            args=panel_args),
    }
    if share_thread_history:
        files[profile / "chat-extension.json"]["share_thread_history"] = True
    panels = profile / "panels"
    if panels.is_symlink():
        raise ValueError(f"Choose a profile with a local panels directory. Review {panels}.")
    pending = {}
    for path, manifest in files.items():
        if path.is_symlink() or (path.exists() and workspace.read_json(path) != manifest):
            raise ValueError(f"Existing integration left unchanged. Review {path} before proceeding.")
        if not path.exists():
            pending[path] = manifest
    panels.mkdir(mode=0o700, exist_ok=True)
    created = {}
    try:
        for path, manifest in pending.items():
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                created[path] = os.fstat(f.fileno())
                json.dump(manifest, f, indent=2)
                f.write("\n")
    except OSError:
        # Keep pre-existing files and any replacements made by a concurrent installer.
        for path, original in created.items():
            try:
                if os.path.samestat(original, path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--inbox-name", required=True, help="display name of the workspace chat")
    parser.add_argument("--review-checkpoints", action="store_true")
    parser.add_argument("--share-thread-history", action="store_true",
                        help="Include recent extension messages when sending a model turn in extension-created chats.")
    args = parser.parse_args()
    if sys.version_info < (3, 13):
        parser.error("Use Python 3.13 or newer for the panel.")
    try:
        configure(args.workspace, args.project_root, args.data_dir, args.inbox_name, args.review_checkpoints, args.share_thread_history)
    except (OSError, ValueError, workspace.Refused) as error:
        parser.error(str(error))
    print(f"Restart Smaller Talk. Open {args.inbox_name} and choose Pane layout → Open Simon Says.")
