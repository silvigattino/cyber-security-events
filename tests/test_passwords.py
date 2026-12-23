"""Step 17: password hashing for the dashboard login."""
from intrusos import passwords


def test_hash_verifies_and_is_salted():
    h1, h2 = passwords.hash_password("Good-Pass-2026"), passwords.hash_password("Good-Pass-2026")
    assert h1 != h2                                    # random salt
    assert h1.startswith("scrypt$") and "Good-Pass-2026" not in h1
    assert passwords.verify_password("Good-Pass-2026", h1)
    assert not passwords.verify_password("good-pass-2026", h1)


def test_garbage_hash_is_rejected():
    assert not passwords.verify_password("x", "")
    assert not passwords.verify_password("x", "bcrypt$1$2$3$4$5")


def test_strength():
    assert passwords.check_strength("Short-1") is not None
    assert passwords.check_strength("onlylowercaseletters") is not None
    assert passwords.check_strength("Good-Pass-2026") is None
