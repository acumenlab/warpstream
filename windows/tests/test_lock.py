from __future__ import annotations

import os
import uuid

import pytest

from warpstream.lock import AlreadyRunning, InstanceLock

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows only")


def test_second_acquire_fails_then_release_allows_reacquire(tmp_path) -> None:
    name = rf"Local\WarpStreamTest-{uuid.uuid4()}"
    first = InstanceLock(name)
    second = InstanceLock(name)
    first.path = tmp_path / "warpstream.lock"
    second.path = tmp_path / "warpstream.lock"

    first.acquire()
    try:
        with pytest.raises(AlreadyRunning):
            second.acquire()
    finally:
        first.release()

    second.acquire()
    second.release()
