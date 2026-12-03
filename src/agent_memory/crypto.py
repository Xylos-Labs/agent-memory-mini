"""Store encryption: stdlib-only authenticated encryption.

Construction (documented; no invented cipher or key-derivation scheme):

- Key derivation: PBKDF2-HMAC-SHA256, 600,000 iterations, a random 16-byte
  salt per store, 64 bytes derived and split into two separate 32-byte
  keys, one for encryption and one for authentication.
- Encryption: HMAC-SHA256 used as a pseudorandom function in counter mode
  (HMAC-CTR). Keystream block i is HMAC(enc_key, nonce || counter), XORed
  with the plaintext. A fresh random 16-byte nonce is drawn for every
  encryption, so the same plaintext never encrypts to the same ciphertext
  and a keystream is never reused.
- Authentication: encrypt-then-MAC. The tag is HMAC-SHA256(mac_key,
  salt || nonce || ciphertext), checked with hmac.compare_digest before
  any decryption. A wrong passphrase, or any tampering with the file,
  fails the tag check and raises DecryptionError; nothing is written.

Limits, stated plainly:

- This is not AES. Python's standard library has no AES, and this project
  has no runtime dependencies, so the construction above is used instead.
  It rests on HMAC-SHA256 being a pseudorandom function, the standard
  assumption behind HMAC-based encryption in textbooks (Katz and Lindell,
  Introduction to Modern Cryptography). If AES-GCM is ever wanted, add the
  `cryptography` package and a new envelope format version; the `format`
  field exists so a future version can be told apart from this one.
- PBKDF2 is deliberately slow (roughly a quarter of a second per unlock),
  and a weak passphrase is still guessable, so use a strong one. There is
  no passphrase recovery: lose the passphrase and the notes are unreadable.
- The encrypted file hides note text, tags, sessions and ids, but not the
  file size or the fact that the store is encrypted.

The encrypted store file holds one line: a JSON envelope with base64
fields. It is not readable as plain JSONL.
"""

import base64
import hashlib
import hmac
import json
import secrets

FORMAT = "agent-memory-encrypted-v1"
PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
NONCE_BYTES = 16
KEY_BYTES = 32


class DecryptionError(ValueError):
    """Wrong passphrase, or the encrypted data was tampered with."""


def _b64encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _b64decode(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def _derive_keys(passphrase: str, salt: bytes) -> tuple[bytes, bytes]:
    """Derive separate encryption and authentication keys with PBKDF2."""
    derived = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=KEY_BYTES * 2
    )
    return derived[:KEY_BYTES], derived[KEY_BYTES:]


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    """HMAC-SHA256 counter-mode keystream of exactly `length` bytes."""
    blocks = bytearray()
    counter = 0
    while len(blocks) < length:
        blocks.extend(hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(blocks[:length])


def _xor(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right))


def _check_passphrase(passphrase: str) -> None:
    if not isinstance(passphrase, str) or not passphrase:
        raise ValueError("passphrase must not be empty")


def encrypt_text(plaintext: str, passphrase: str) -> str:
    """Encrypt `plaintext` under `passphrase`; return one envelope line."""
    _check_passphrase(passphrase)
    salt = secrets.token_bytes(SALT_BYTES)
    nonce = secrets.token_bytes(NONCE_BYTES)
    enc_key, mac_key = _derive_keys(passphrase, salt)
    raw = plaintext.encode("utf-8")
    ciphertext = _xor(raw, _keystream(enc_key, nonce, len(raw)))
    tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    envelope = {
        "format": FORMAT,
        "kdf": "pbkdf2-hmac-sha256",
        "iterations": PBKDF2_ITERATIONS,
        "salt": _b64encode(salt),
        "nonce": _b64encode(nonce),
        "ciphertext": _b64encode(ciphertext),
        "tag": _b64encode(tag),
    }
    return json.dumps(envelope, sort_keys=True)


def decrypt_text(envelope_text: str, passphrase: str) -> str:
    """Decrypt one envelope line. Raises DecryptionError on a wrong
    passphrase or tampered data, and ValueError on a malformed envelope."""
    _check_passphrase(passphrase)
    try:
        envelope = json.loads(envelope_text)
    except json.JSONDecodeError as exc:
        raise DecryptionError("not an encrypted store file") from exc
    if not isinstance(envelope, dict) or envelope.get("format") != FORMAT:
        raise DecryptionError("not an encrypted store file")
    try:
        salt = _b64decode(str(envelope["salt"]))
        nonce = _b64decode(str(envelope["nonce"]))
        ciphertext = _b64decode(str(envelope["ciphertext"]))
        tag = _b64decode(str(envelope["tag"]))
        iterations = int(envelope["iterations"])
    except (KeyError, TypeError, ValueError) as exc:
        raise DecryptionError("encrypted store file is damaged") from exc
    if (
        len(salt) != SALT_BYTES
        or len(nonce) != NONCE_BYTES
        or len(tag) != hashlib.sha256().digest_size
    ):
        raise DecryptionError("encrypted store file is damaged")
    if iterations < 1:
        raise DecryptionError("encrypted store file is damaged")
    derived = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, iterations, dklen=KEY_BYTES * 2
    )
    enc_key, mac_key = derived[:KEY_BYTES], derived[KEY_BYTES:]
    expected_tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise DecryptionError("wrong passphrase for the encrypted store")
    try:
        return _xor(ciphertext, _keystream(enc_key, nonce, len(ciphertext))).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DecryptionError("encrypted store file is damaged") from exc


def is_encrypted_text(text: str) -> bool:
    """True when `text` starts with an encryption envelope line."""
    first = (text or "").strip().splitlines()
    if not first:
        return False
    try:
        parsed = json.loads(first[0])
    except json.JSONDecodeError:
        return False
    return isinstance(parsed, dict) and parsed.get("format") == FORMAT
