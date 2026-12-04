"""Compatibility entrypoint for the unified VetAgent brand generator."""

from pathlib import Path
import subprocess


if __name__ == "__main__":
    generator = Path(__file__).resolve().parents[1] / "brand" / "scripts" / "generate.mjs"
    subprocess.run(["node", str(generator)], check=True)
