from pathlib import Path


def get_tempdir() -> str | None:
    if (devshm := Path("/dev/shm")).is_dir():
        return str(devshm)
    return None
