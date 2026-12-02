"""Small file helpers shared by the pipeline."""

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic_write(path, content):
    """Write bytes to a temporary file, then move it into place so readers never see half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def file_sha256(path):
    """SHA-256 of a file's exact bytes (used for data files)."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_hash(*paths):
    """SHA-256 of source-code files, treating Windows (CRLF) and Unix (LF) line endings as the same.

    A frozen model procedure records this hash, so it must not change when a teammate's
    Git checkout converts line endings.
    """
    digest = hashlib.sha256()
    for path in paths:
        digest.update(Path(path).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()
