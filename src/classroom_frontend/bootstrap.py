"""Generate private credentials for a new local installation only."""

import os
import secrets
from getpass import getpass
from pathlib import Path

import bcrypt


def main():
    paths = [Path(os.environ[name + '_FILE']) for name in ('CODE_PEPPER', 'PUBLISH_KEY', 'TEACHER_PASSWORD_HASH')]
    if len(set(paths)) != 3 or any(path.exists() for path in paths):
        raise SystemExit('Nur neue, getrennte Schlüsseldateien verwenden')
    password = getpass('Eigenes Passwort für das Code-Dashboard: ').encode()
    if not 12 <= len(password) <= 72:
        raise SystemExit('12 bis 72 Bytes erforderlich')
    values = (secrets.token_hex(32), secrets.token_hex(32), bcrypt.hashpw(password, bcrypt.gensalt()).decode())
    for path, value in zip(paths, values):
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as stream:
            stream.write(value + '\n')


if __name__ == '__main__':
    main()
