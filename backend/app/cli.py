from __future__ import annotations

import base64
import getpass
import secrets
import sys

import bcrypt


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("hash-password", "generate-secret"):
        print("Uso:")
        print("  python -m app.cli hash-password    # Genera ADMIN_PASSWORD_HASH (formato b64:...)")
        print("  python -m app.cli generate-secret  # Genera un JWT_SECRET aleatorio seguro")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "generate-secret":
        print(f"JWT_SECRET={secrets.token_urlsafe(48)}")
        return

    pwd1 = getpass.getpass("Nueva contraseña: ")
    pwd2 = getpass.getpass("Confirmar contraseña: ")
    if not pwd1:
        print("Error: La contraseña no puede estar vacía.", file=sys.stderr)
        sys.exit(1)
    if pwd1 != pwd2:
        print("Error: Las contraseñas no coinciden.", file=sys.stderr)
        sys.exit(1)

    hashed = bcrypt.hashpw(pwd1.encode("utf-8"), bcrypt.gensalt(rounds=12))
    encoded = base64.b64encode(hashed).decode("ascii")
    print("\nCopia esta línea en tu archivo .env (y deja ADMIN_PASSWORD vacío):")
    print(f"ADMIN_PASSWORD_HASH=b64:{encoded}")


if __name__ == "__main__":
    main()
