from os import getenv
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from minipbx.api import create_app
from minipbx.store import Configuration, Store
from tests.fixtures import seed_full_configuration
from tests.test_minipbx import FakeAsterisk


def main():
    web = Path(getenv("PBX_TEST_WEB", "frontend/dist")).resolve(strict=True)
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        store = Store(root / "test.sqlite")
        seed_full_configuration(store)
        print('TEST_SETUP_CODE=' + store.issue_setup_code(), flush=True)
        engine = FakeAsterisk(root / "asterisk")
        uvicorn.run(create_app(Configuration(store, engine), web),
                    host="127.0.0.1", port=int(getenv("PBX_TEST_PORT", "18765")), access_log=False)


if __name__ == "__main__":
    main()
