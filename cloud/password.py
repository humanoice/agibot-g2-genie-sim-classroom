"""Create the pilot credential once. Do not print credentials to the terminal."""

import secrets
from pathlib import Path

import modal


def main():
    file = Path(".env.classroom")
    if not file.exists():
        file.touch(mode=0o600, exist_ok=False)
        file.write_text("CLASSROOM_PASSWORD=" + secrets.token_urlsafe(18) + "\n")
    key, _, password = file.read_text().strip().partition("=")
    if key != "CLASSROOM_PASSWORD" or not password:
        raise ValueError("Missing classroom password")
    modal.Secret.objects.create("g2-classroom", {key: password}, allow_existing=False)
    print("Created g2-classroom. Password stored in .env.classroom")


if __name__ == "__main__":
    main()
