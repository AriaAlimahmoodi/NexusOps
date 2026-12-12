"""Run the Phase 17 browser interface on this computer."""
import argparse
import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8017)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--env-file", type=Path, help="Existing NexusOps environment file")
    args = parser.parse_args()
    if args.env_file and not args.env_file.is_file():
        parser.error("--env-file must name an existing file")
    if args.workers < 1:
        parser.error("--workers must be at least one")
    load_dotenv(args.env_file)
    v1_enabled = os.getenv("NEXUSOPS_V1_UI_ENABLED") == "1"
    if v1_enabled and args.workers != 1:
        parser.error("The V1 UI requires one worker for owner sessions and staged grants.")
    app_factory = "create_v1_app" if v1_enabled else "create_app"
    uvicorn.run(
        f"tools.persian_ui.app:{app_factory}",
        factory=True,
        host=args.host,
        port=args.port,
        workers=args.workers,
    )


if __name__ == "__main__":
    main()
