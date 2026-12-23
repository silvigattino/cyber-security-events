"""Step 17: password hashing for the dashboard login (no extra library: hashlib.scrypt).

Only the hash is stored (app.DashboardUsers.password_hash), never the password. The hash
carries its own parameters and a random salt, so two users with the same password get
different hashes, and the cost can be raised later without breaking the old ones:
    scrypt$<n>$<r>$<p>$<salt base64>$<hash base64>
scrypt is slow on purpose (~0.1 s and 64 MB per try): fine for a person, very costly for
someone trying millions of passwords.
"""
import base64
import hashlib
import hmac
import os

N, R, P = 2 ** 15, 8, 1          # cost: 32 MB of memory per hash (128 * N * R bytes)
MAXMEM = 64 * 1024 * 1024
MIN_LENGTH = 12


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    """Return the string to store for this password."""
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=N, r=R, p=P, maxmem=MAXMEM, dklen=32)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """True if the password matches the stored hash. Constant-time comparison."""
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt), n=int(n), r=int(r),
                                p=int(p), maxmem=MAXMEM, dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def check_strength(password: str) -> str | None:
    """None if the password is acceptable, otherwise the reason (shown when creating a user)."""
    if len(password) < MIN_LENGTH:
        return f"at least {MIN_LENGTH} characters"
    kinds = sum([any(c.islower() for c in password), any(c.isupper() for c in password),
                 any(c.isdigit() for c in password), any(not c.isalnum() for c in password)])
    if kinds < 3:
        return "mix at least 3 of: lowercase, uppercase, digits, symbols"
    return None


# Hash of a random password, checked when the user does not exist, so an unknown user takes
# as long to reject as a wrong password (the timing does not reveal which users exist).
DUMMY_HASH = hash_password(_b64(os.urandom(24)))
