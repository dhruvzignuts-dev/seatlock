"""Create a private .env file from .env.example.

Every "generate-me" value becomes a different random secret. An existing .env is
never overwritten, because replacing the database password would lock you out of
the database that was already created with the old one.

Uses only the standard library, so it works before any library is installed.
"""

import secrets
from pathlib import Path

PROJECT_FOLDER = Path(__file__).resolve().parent.parent
EXAMPLE_FILE = PROJECT_FOLDER / ".env.example"
ENV_FILE = PROJECT_FOLDER / ".env"
PLACEHOLDER = "generate-me"


def main() -> None:
    if ENV_FILE.exists():
        print(".env already exists, so it was left unchanged.")
        return

    lines = []
    for line in EXAMPLE_FILE.read_text(encoding="utf-8").splitlines():
        if line.endswith(f"={PLACEHOLDER}"):
            line = line.replace(PLACEHOLDER, secrets.token_urlsafe(48))
        lines.append(line)

    ENV_FILE.touch(mode=0o600)  # Only your own user account can read it.
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Created .env with new random secrets.")


if __name__ == "__main__":
    main()
