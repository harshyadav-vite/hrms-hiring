import io
import os
import struct

import pytest

from apps.ops.services import backup_crypto as crypto

PASS = "correct horse battery"


def seal(data: bytes, passphrase: str = PASS) -> bytes:
    out = io.BytesIO()
    crypto.encrypt_stream(io.BytesIO(data), out, passphrase)
    return out.getvalue()


def unseal(blob: bytes, passphrase: str = PASS) -> bytes:
    return b"".join(crypto.decrypt_stream(io.BytesIO(blob), passphrase))


@pytest.mark.parametrize("size", [0, 1, 1000, crypto.CHUNK_SIZE, crypto.CHUNK_SIZE + 1, 2_500_000])
def test_round_trip_for_every_chunk_boundary(size):
    data = os.urandom(size)
    blob = seal(data)
    assert blob.startswith(crypto.MAGIC)
    assert unseal(blob) == data


def test_ciphertext_hides_plaintext_and_differs_each_time():
    data = b"PGDMP secret candidate resume " * 100
    first, second = seal(data), seal(data)
    assert b"secret candidate" not in first
    assert first != second  # random salt and nonces


def test_header_has_salt_and_per_frame_nonce():
    blob = seal(b"x")
    assert blob[: len(crypto.MAGIC)] == b"HRMSBK1"
    flag, length = struct.unpack(">BI", blob[23 : 23 + 5])
    assert flag == 0 and length == len(crypto.VERIFIER) + crypto.TAG_LEN


def test_wrong_passphrase_is_a_clear_error_before_any_output():
    blob = seal(os.urandom(5000))
    with pytest.raises(crypto.WrongPassphrase) as caught:
        crypto.decrypt_stream(io.BytesIO(blob), "another passphrase!")
    assert "passphrase is wrong" in str(caught.value)
    assert PASS not in str(caught.value)


def test_short_passphrase_refused_both_ways():
    with pytest.raises(crypto.BackupError):
        seal(b"x", "short")
    with pytest.raises(crypto.BackupError):
        crypto.decrypt_stream(io.BytesIO(seal(b"x")), "")


def test_tampered_chunk_is_detected_not_silently_restored():
    data = os.urandom(2 * crypto.CHUNK_SIZE + 10)
    blob = bytearray(seal(data))
    blob[len(blob) // 2] ^= 0x01  # flip one bit in the middle (second data frame)
    with pytest.raises(crypto.BackupCorrupt) as caught:
        unseal(bytes(blob))
    assert "tampered" in str(caught.value)


def test_truncated_file_is_detected():
    blob = seal(os.urandom(2 * crypto.CHUNK_SIZE + 10))
    with pytest.raises(crypto.BackupCorrupt):
        unseal(blob[: len(blob) - 100])
    # cut exactly at a frame boundary: the last (final-flagged) frame is gone
    first_frame_end = 23 + 5 + crypto.NONCE_LEN + len(crypto.VERIFIER) + crypto.TAG_LEN
    second_frame_end = first_frame_end + 5 + crypto.NONCE_LEN + crypto.CHUNK_SIZE + crypto.TAG_LEN
    with pytest.raises(crypto.BackupCorrupt):
        unseal(blob[:second_frame_end])


def test_frames_cannot_be_reordered():
    data = os.urandom(3 * crypto.CHUNK_SIZE)
    blob = seal(data)
    head = 23 + 5 + crypto.NONCE_LEN + len(crypto.VERIFIER) + crypto.TAG_LEN
    frame = 5 + crypto.NONCE_LEN + crypto.CHUNK_SIZE + crypto.TAG_LEN
    a, b = blob[head : head + frame], blob[head + frame : head + 2 * frame]
    swapped = blob[:head] + b + a + blob[head + 2 * frame :]
    with pytest.raises(crypto.BackupCorrupt):
        unseal(swapped)


def test_extra_data_after_last_block_is_refused():
    with pytest.raises(crypto.BackupCorrupt):
        unseal(seal(b"hello") + b"junk")


def test_not_a_backup_file():
    with pytest.raises(crypto.BackupCorrupt):
        crypto.decrypt_stream(io.BytesIO(b"PGDMP not encrypted at all......"), PASS)
    with pytest.raises(crypto.BackupCorrupt):
        crypto.decrypt_stream(io.BytesIO(b""), PASS)


def test_works_with_a_pipe_that_returns_short_reads():
    data = os.urandom(300_000)

    class Dribble(io.RawIOBase):
        def __init__(self, payload):
            self._buf = io.BytesIO(payload)

        def readable(self):
            return True

        def read(self, n=-1):
            return self._buf.read(min(n, 7777) if n and n > 0 else n)

    out = io.BytesIO()
    crypto.encrypt_stream(Dribble(data), out, PASS)
    assert unseal(out.getvalue()) == data
