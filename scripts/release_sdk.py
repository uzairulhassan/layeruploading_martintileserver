"""Release the map script: make public/sdk/v1 an exact copy of public/sdk/next.

    python scripts/release_sdk.py

Edit and test in next/, never in v1/. External apps get the release with the next deploy.
To undo a release, revert its commit and deploy.
"""
import shutil
from pathlib import Path

SDK = Path(__file__).resolve().parent.parent / "public" / "sdk"

shutil.rmtree(SDK / "v1", ignore_errors=True)
shutil.copytree(SDK / "next", SDK / "v1")
print("public/sdk/v1 now matches public/sdk/next. Commit it and deploy.")
