"""Persistenza cifrata dei secret privati di Bureau."""

import os
import tempfile
import threading
from pathlib import Path

from cryptography.fernet import Fernet


class EncryptedSecretStore:
    def __init__(self, directory, key_file):
        self.directory = Path(directory)
        self.key_file = Path(key_file)
        self.key_lock = threading.Lock()

    def cipher(self, *, create=True):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        with self.key_lock:
            try:
                key = self.key_file.read_bytes()
            except FileNotFoundError:
                if not create:
                    raise
                key = Fernet.generate_key()
                fd = os.open(
                    self.key_file,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                )
                with os.fdopen(fd, "wb") as key_file:
                    key_file.write(key)
            self.key_file.chmod(0o600)
        return Fernet(key)

    def store(self, secret_file, secret, *, encoding="utf-8"):
        encrypted = self.cipher().encrypt(secret.encode(encoding))
        fd, temporary_path = tempfile.mkstemp(
            prefix=".secret-", dir=self.directory,
        )
        try:
            with os.fdopen(fd, "wb") as secret_file_handle:
                secret_file_handle.write(encrypted)
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, secret_file)
        finally:
            Path(temporary_path).unlink(missing_ok=True)

    def read(self, secret_file, *, create=False, encoding="utf-8"):
        encrypted = Path(secret_file).read_bytes()
        return self.cipher(create=create).decrypt(encrypted).decode(encoding)
