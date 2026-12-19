"""Conditional GET and bounded compression cache for the Next.js export."""
from functools import lru_cache
import gzip
import os
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from starlette.staticfiles import StaticFiles


@lru_cache(maxsize=48)
def compressed(path, etag):
    with open(path, "rb") as stream:
        return gzip.compress(stream.read(), compresslevel=5, mtime=0)


class Dashboard(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        name = path.replace(os.sep, "/")
        hashed = name.startswith("_next/static/")
        response.headers["Cache-Control"] = ("public, max-age=31536000, immutable"
                                              if hashed else "no-cache")
        response.headers.add_vary_header("Accept-Encoding")
        if response.status_code != 200 or not hasattr(response, "path"):
            return response
        headers = dict(scope["headers"])
        accepts = headers.get(b"accept-encoding", b"").lower().split(b",")
        if (b"range" in headers or not any(value.strip()==b"gzip" for value in accepts)
                or int(response.headers.get("content-length",0)) not in range(1500, 2000001)
                or not str(response.path).endswith((".html",".js",".css",".obj",".mtl",".txt"))):
            return response
        data = await run_in_threadpool(compressed, response.path, response.headers["etag"])
        response.headers["Content-Encoding"] = "gzip"
        response.headers["Content-Length"] = str(len(data))
        return Response(data if scope["method"]=="GET" else b"", headers=response.headers)
