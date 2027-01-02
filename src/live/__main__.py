"""python -m src.live"""

from __future__ import annotations

import os
from pathlib import Path


def main() -> None:
    from dotenv import load_dotenv
    load_dotenv()
    import uvicorn

    from .parts import Parts
    from .server import Options, create_app
    from .stores import open_store
    env = os.environ.get
    options = Options(host=env("LIVE_HOST", "127.0.0.1"), port=int(env("LIVE_PORT", "8100")), staff_key=env("LIVE_STAFF_KEY", ""),
                      names=tuple(n.strip() for n in env("LIVE_NAMES", "").split(",") if n.strip()),
                      data=Path(env("LIVE_DATA", "data/live")), keep=int(env("LIVE_KEEP_CALLS", "12")),
                      numbers=int(env("LIVE_KEEP_NUMBERS", "400")), receipts=int(env("LIVE_KEEP_RECEIPTS", "30")), link_key=env("LIVE_LINK_KEY", ""),
                      lines=int(env("LIVE_LINES", "4")), phone_token=env("LIVE_PHONE_TOKEN", ""), phone_url=env("LIVE_PHONE_URL", ""))
    try:
        shop = open_store(env("LIVE_SHOP", ""), env("LIVE_SHOP_TOKEN", ""), int(env("LIVE_RETURN_DAYS", "30")))
        options.check(shop)
    except ValueError as e:
        raise SystemExit(str(e))
    parts = Parts.from_env(options.data)
    now = parts.setup()
    for kind, verb in (("hears", "hears with"), ("thinks", "thinks with"), ("speaks", "speaks with")):
        chosen = next(o for o in now[kind] if o["id"] == now["defaults"][kind])
        print(f"Mava {verb} {chosen['label']}" + (f"  (missing: {chosen['missing']})" if chosen["missing"] else ""))
    home = f"http://{'127.0.0.1' if options.host in ('0.0.0.0', '127.0.0.1') else options.host}:{options.port}"
    print(f"\nStudio, for you and your colleagues:  {home}/" + ("staff?key=<LIVE_STAFF_KEY>" if options.staff_key else "studio/")
          + f"\nCall page, for your customers:        {home}/\n")
    if options.phone_token:
        print(f"Phone: have your number ask {options.phone_url.rstrip('/')}/phone/call when a call comes in (POST).\n"
              "For another assistant than Mava, add ?to= and its id, which the address of its page in the studio ends with.\n")
    uvicorn.run(create_app(parts, options, shop), host=options.host, port=options.port, log_level="warning", ws_max_size=1 << 20)


if __name__ == "__main__":
    main()
