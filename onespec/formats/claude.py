"""Claude Code format: the plugin marketplace manifest."""

from __future__ import annotations

import json
from pathlib import Path

from onespec.build import BuiltFile


def marketplace_files(output_dir: Path) -> list[BuiltFile]:
    """Plugin marketplace manifest for a local-directory install: see
    /plugin marketplace add <output_dir>. output_dir becomes the marketplace
    root, so this must be written alongside the skills/ tree assemble()
    produces there.
    """
    manifest = {
        "name": "onespec",
        "owner": {"name": "Sasha Ovsankin"},
        "plugins": [
            {
                "name": "onespec",
                "description": "OneSpec methodology skills: onboard a project to its specs, plan and build changes, review spec coverage, wrap up change specs, and take unplanned fixes from report to delivery.",
                "source": "./",
            }
        ],
    }
    content = json.dumps(manifest, indent=2) + "\n"
    return [BuiltFile(path=Path(output_dir) / ".claude-plugin" / "marketplace.json", content=content)]
