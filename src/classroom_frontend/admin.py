"""Create the initial owner locally; never expose setup on the public web."""

from contextlib import closing
from datetime import datetime, timezone
from getpass import getpass

from classroom_core.db import connect
from classroom_core.instances import check_instance
from .classroom_konten import MIN_PASSWORT, USERNAME_RE, _hash_pass, _norm_user
from .main import settings_from_env


def create_owner(settings, username, password):
    username = _norm_user(username)
    if not USERNAME_RE.fullmatch(username) or len(password) < MIN_PASSWORT or len(password.encode()) > 72:
        raise ValueError(f'Kontoname ungültig oder Passwort nicht zwischen {MIN_PASSWORT} Zeichen und 72 Bytes')
    check_instance(settings)
    with closing(connect(settings.database)) as database, database:
        result = database.execute(
            "INSERT INTO classroom_lehrer(username, passwort_hash, rolle, created) "
            "SELECT ?, ?, 'admin', ? WHERE NOT EXISTS (SELECT 1 FROM classroom_lehrer)",
            (username, _hash_pass(password), datetime.now(timezone.utc).isoformat()))
        if not result.rowcount:
            raise RuntimeError('Bereits eingerichtet')
        database.execute("UPDATE teacher_settings SET key=? WHERE key='classroom_totp_secret'",
                         ('classroom_totp:' + username,))


if __name__ == '__main__':
    create_owner(settings_from_env(), input('Admin-Name: '), getpass('Classroom-Passwort: '))
