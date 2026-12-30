#!/usr/bin/env python3
"""Lightweight Unix-socket HTTP proxy that upgrades legacy Docker API v1.18 requests to v1.44."""
import asyncio
import os
import re
import signal

UPSTREAM_SOCK = os.environ.get("UPSTREAM_SOCK", "/var/run/docker.sock")
LISTEN_SOCK = os.environ.get("LISTEN_SOCK", "/var/run/skydive-docker/docker.sock")
TARGET_API_VERSION = os.environ.get("TARGET_API_VERSION", "v1.44")

VERSION_RE = re.compile(rb"^([A-Z]+\s+)/v1\.(?:[0-3]?[0-9])(/|\s|\?)")


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        pass
    finally:
        try:
            if not writer.is_closing():
                writer.close()
        except Exception:
            pass


def rewrite_request_head(raw_head: bytes) -> bytes:
    lines = raw_head.split(b"\r\n")
    if not lines:
        return raw_head
    req_line = VERSION_RE.sub(
        lambda m: m.group(1) + b"/" + TARGET_API_VERSION.encode("ascii") + m.group(2),
        lines[0],
        count=1,
    )
    out_lines = [req_line]
    for line in lines[1:]:
        if line.lower().startswith(b"connection:"):
            continue
        out_lines.append(line)
    out_lines.append(b"Connection: close")
    return b"\r\n".join(out_lines) + b"\r\n\r\n"


async def handle_client(
    client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
) -> None:
    upstream_writer = None
    try:
        head = await asyncio.wait_for(client_reader.readuntil(b"\r\n\r\n"), timeout=10.0)
        rewritten = rewrite_request_head(head[:-4])
        upstream_reader, upstream_writer = await asyncio.open_unix_connection(UPSTREAM_SOCK)
        upstream_writer.write(rewritten)
        await upstream_writer.drain()
        await asyncio.gather(
            pipe(client_reader, upstream_writer),
            pipe(upstream_reader, client_writer),
            return_exceptions=True,
        )
    except Exception:
        pass
    finally:
        for w in (upstream_writer, client_writer):
            if w is not None and not w.is_closing():
                try:
                    w.close()
                except Exception:
                    pass


async def main() -> None:
    listen_dir = os.path.dirname(LISTEN_SOCK)
    os.makedirs(listen_dir, exist_ok=True)
    if os.path.exists(LISTEN_SOCK):
        os.unlink(LISTEN_SOCK)

    server = await asyncio.start_unix_server(handle_client, path=LISTEN_SOCK)
    os.chmod(LISTEN_SOCK, 0o660)
    print(f"Docker API shim listening on {LISTEN_SOCK} -> {UPSTREAM_SOCK} ({TARGET_API_VERSION})", flush=True)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    async with server:
        await stop_event.wait()


if __name__ == "__main__":
    asyncio.run(main())
