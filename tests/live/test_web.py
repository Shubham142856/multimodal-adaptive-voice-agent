"""The pages are written by hand, without a build step, so a slip of the pen would only be seen in a browser."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path("src/live/web")
SCRIPTS = sorted(WEB.rglob("*.js"))


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("file", SCRIPTS, ids=lambda f: str(f.relative_to(WEB)))
def test_every_script_can_be_read(file):
    r = subprocess.run(["node", "--input-type=module", "--check"], input=file.read_text(encoding="utf-8"), capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr[:400]


@pytest.mark.parametrize("file", SCRIPTS, ids=lambda f: str(f.relative_to(WEB)))
def test_everything_that_is_imported_exists(file):
    for names, where in re.findall(r"^import \{([^}]*)\} from '([^']+)'", file.read_text(encoding="utf-8"), re.M):
        other = (file.parent / where).read_text(encoding="utf-8")
        for name in names.split(","):
            name = name.split(" as ")[0].strip()
            assert re.search(rf"export (?:async )?(?:const|let|function\*?|class) {re.escape(name)}\b|export const [^;]*\b{re.escape(name)} = ", other, re.S), f"{where} has no {name}"


def test_the_settings_template_can_be_copied_as_it_is():
    """An empty value followed by a comment on the same line is read as the comment, by Docker and others."""
    for line in (Path(__file__).parents[2] / ".env.example").read_text(encoding="utf-8").splitlines():
        assert not re.match(r"\w+=\s*#", line), line
