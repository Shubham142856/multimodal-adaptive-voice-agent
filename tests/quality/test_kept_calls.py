"""Every call that once went wrong, again. They come from `python -m src.quality` and from the Quality screen."""
from pathlib import Path

import pytest

from src.quality.keep import Kept, replay

KEPT = Kept(Path(__file__).parent / "calls").all()


@pytest.mark.parametrize("kept", KEPT, ids=[k["id"] for k in KEPT])
async def test_it_does_not_happen_again(kept):
    r = await replay(kept)
    assert r["passed"], [c for c in r["checks"] if not c["ok"]] + r["lines"]
