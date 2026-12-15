"""Serve LiteLLM's app on a socket that notostack already bound.

Run by the gateway venv's python, never imported by notostack at run time, so it uses only the
standard library and the venv's packages. Argument 1 is the descriptor of a listening socket on
127.0.0.1. LiteLLM's own command line is not used, so the port is always the one notostack bound.

The LiteLLM internals it relies on are the three constants below. LiteLLM reads CONFIG_FILE_PATH
and LITELLM_MASTER_KEY from the environment when the app starts. Upgrading LiteLLM means updating
these and rerunning the live handoff check.
"""

import socket
import sys
from importlib import import_module, metadata

LITELLM_VERSION = "1.110.1"
APP_MODULE = "litellm.proxy.proxy_server"
APP_NAME = "app"
LOOPBACK = "127.0.0.1"


def _fail(message: str) -> None:
    print(f"notostack gateway launcher: {message}", file=sys.stderr, flush=True)
    sys.exit(4)


def main(descriptor: int) -> None:
    listener = socket.socket(fileno=descriptor)
    if listener.getsockname()[0] != LOOPBACK:
        _fail(f"the socket is not bound to {LOOPBACK}")
    listener.set_inheritable(False)  # a child of the proxy must not keep the port after the proxy
    held = listener.dup()  # keeps the port taken until this process ends, server shutdown included
    try:
        found = metadata.version("litellm")
        if found != LITELLM_VERSION:
            _fail(f"expected LiteLLM {LITELLM_VERSION}, found {found}; reinstall the gateway")
        import uvicorn

        app = getattr(import_module(APP_MODULE), APP_NAME)
        config, server = uvicorn.Config, uvicorn.Server
    except (ImportError, AttributeError) as exc:
        _fail(f"LiteLLM {LITELLM_VERSION} internals are missing ({exc}); reinstall the gateway")
    try:
        server(config(app)).run(sockets=[listener])
    finally:
        held.close()


if __name__ == "__main__":
    main(int(sys.argv[1]))
