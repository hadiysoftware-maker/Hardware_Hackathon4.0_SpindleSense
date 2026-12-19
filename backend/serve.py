"""Two loopback URLs share one operator lock, acquisition loop and hardware link."""
from contextlib import ExitStack
import socket
import sys
import uvicorn


def serve(api_port, web_port):
    with ExitStack() as stack:
        listeners = []
        for port in dict.fromkeys((api_port, web_port)):
            sock = stack.enter_context(socket.socket())
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                if port == api_port:
                    raise
                print(f"[WEB] Port {port} unavailable ({exc}). Using {api_port}.")
                continue
            sock.setblocking(False)
            listeners.append(sock)
        config = uvicorn.Config("main:app", access_log=False, log_level="warning",
                                ws_per_message_deflate=False, timeout_graceful_shutdown=3)
        uvicorn.Server(config).run(sockets=listeners)


if __name__ == "__main__":
    serve(int(sys.argv[1]), int(sys.argv[2]))
