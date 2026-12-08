#!/usr/bin/env python3
"""Desktop-user-only, deliberately narrow Chrome MCP to JobPilot Unix-socket bridge."""
import asyncio
import fcntl
import hmac
import json
import os
from pathlib import Path
import re
import signal
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.browser_bridge_protocol import (MAX_PACKET, TOKEN_PATTERN, canonical_job_url,
                                         page_for_url, selection_function, parse_selection)

DIRECTORY = ROOT / ".local" / "browser-bridge"
SOCKET = DIRECTORY / "bridge.sock"
VERSION = "1.15.0"


def read_token():
    lines = (ROOT / ".env").read_text().splitlines()
    values = [line.partition("=")[2].strip() for line in lines if line.startswith("BROWSER_BRIDGE_TOKEN=")]
    if len(values) != 1 or not TOKEN_PATTERN.fullmatch(values[0]):
        raise RuntimeError("Run scripts/setup-browser.sh first")
    return values[0]


class Chrome:
    def __init__(self):
        self.proc = None
        self.seq = 0
        self.connected = False

    async def send(self, packet):
        if not self.proc or not self.proc.stdin:
            raise RuntimeError("MCP unavailable")
        self.proc.stdin.write(json.dumps(packet, ensure_ascii=True).encode() + b"\n")
        await self.proc.stdin.drain()

    async def request(self, method, params):
        self.seq += 1
        ident = self.seq
        await self.send({"jsonrpc":"2.0","id":ident,"method":method,"params":params})
        async with asyncio.timeout(70):
            for _ in range(1000):
                line = await self.proc.stdout.readline()
                if not line or len(line) > MAX_PACKET:
                    raise RuntimeError("MCP unavailable")
                packet = json.loads(line)
                if "method" in packet and "id" in packet:
                    # No server sampling, roots, elicitation or other client-side capabilities.
                    if packet["method"] == "ping":
                        await self.send({"jsonrpc":"2.0","id":packet["id"],"result":{}})
                    else:
                        await self.send({"jsonrpc":"2.0","id":packet["id"],"error":{"code":-32601,"message":"Unsupported"}})
                    continue
                if packet.get("id") != ident:
                    continue
                if "error" in packet or not isinstance(packet.get("result"), dict):
                    raise RuntimeError("MCP request failed")
                return packet["result"]
        raise RuntimeError("MCP unavailable")

    async def tool(self, name, args):
        if name not in {"list_pages", "evaluate_script"}:
            raise RuntimeError("Tool not allowed")
        result = await self.request("tools/call", {"name":name,"arguments":args})
        if result.get("isError"):
            raise RuntimeError("Browser permission or connection unavailable")
        return result

    async def connect(self):
        if self.proc is not None and self.proc.returncode is None:
            await self.tool("list_pages", {})
            self.connected = True
            return
        await self.close()
        profile = Path.home() / ".config" / "chromium"
        if not (profile / "DevToolsActivePort").is_file():
            raise ValueError("Enable remote debugging in Chromium first")
        self.proc = await asyncio.create_subprocess_exec(
            "npx", "-y", "chrome-devtools-mcp@" + VERSION, "--autoConnect",
            "--userDataDir=" + str(profile), "--experimentalStructuredContent",
            "--pageIdRouting", "--no-usage-statistics", "--no-performance-crux",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=MAX_PACKET, start_new_session=True,
        )
        initialized = await self.request("initialize", {
            "protocolVersion":"2025-11-25","capabilities":{},
            "clientInfo":{"name":"JobPilot browser selection","version":"1.0.0"}
        })
        if initialized.get("protocolVersion") not in {"2025-11-25","2025-06-18","2025-03-26"}:
            raise RuntimeError("Unsupported MCP protocol")
        await self.send({"jsonrpc":"2.0","method":"notifications/initialized"})
        await self.tool("list_pages", {})
        self.connected = True

    async def capture(self, url):
        if not self.connected or self.proc is None or self.proc.returncode is not None:
            raise ValueError("Connect Browser first")
        canonical = canonical_job_url(url)
        pages = await self.tool("list_pages", {})
        page = page_for_url(pages, canonical)
        result = await self.tool("evaluate_script", {
            "pageId":page, "function":selection_function(canonical),
            "waitForStableDom":False, "dialogAction":"dismiss",
        })
        return {"url":canonical,"description":parse_selection(result)}

    async def close(self):
        self.connected = False
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if proc.stdin:
            proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except asyncio.TimeoutError:
            # Only the MCP subprocess group created above, never the existing Chromium.
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.wait()


async def serve():
    if os.geteuid() == 0:
        raise RuntimeError("Run as the desktop user, not root")
    token = read_token()
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    if DIRECTORY.is_symlink() or DIRECTORY.stat().st_uid != os.getuid():
        raise RuntimeError("Bridge directory must be owned by the desktop user")
    os.chmod(DIRECTORY, 0o711)
    with (DIRECTORY / "bridge.lock").open("a") as lockfile:
        try:
            fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Browser bridge is already running") from None
        if SOCKET.exists():
            SOCKET.unlink()
        chrome = Chrome()
        busy = asyncio.Lock()

        async def handle(reader, writer):
            response = {"ok":False,"error":"Invalid bridge request"}
            try:
                line = await asyncio.wait_for(reader.readline(), 5)
                if len(line) > 8192:
                    raise ValueError("Invalid bridge request")
                request = json.loads(line)
                supplied = request.get("token","")
                if not isinstance(supplied,str) or not supplied.isascii() or not hmac.compare_digest(token, supplied):
                    raise ValueError("Invalid bridge request")
                action = request.get("action")
                if action == "status":
                    response = {"ok":True,"connected":bool(chrome.connected and chrome.proc and chrome.proc.returncode is None)}
                elif busy.locked():
                    response = {"ok":False,"error":"Browser bridge is busy"}
                elif action in {"connect","capture","disconnect"}:
                    async with busy:
                        try:
                            if action == "connect":
                                await chrome.connect()
                                response = {"ok":True,"connected":True}
                            elif action == "disconnect":
                                await chrome.close()
                                response = {"ok":True,"connected":False}
                            elif request.get("confirm") is True:
                                response = {"ok":True, **await chrome.capture(request.get("url"))}
                        except ValueError as exc:
                            response = {"ok":False,"error":str(exc)[:180]}
                        except Exception:
                            await chrome.close()
                            response = {"ok":False,"error":"Browser connection failed. Check the Chromium permission prompt and retry."}
            except (ValueError, TypeError, AttributeError, asyncio.TimeoutError):
                pass
            try:
                writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
                await asyncio.wait_for(writer.drain(), 5)
            except (OSError, asyncio.TimeoutError):
                pass
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

        server = await asyncio.start_unix_server(handle, path=SOCKET, limit=8192)
        # Container runs as UID 10001. The private directory cannot be listed by
        # other host users; every request must also authenticate with the 256-bit token.
        os.chmod(SOCKET, 0o666)
        print("Browser bridge ready (private Unix socket). Open JobPilot Sources > Connect Browser.", flush=True)
        stop = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        try:
            async with server:
                await stop.wait()
        finally:
            async with busy:
                await chrome.close()
            SOCKET.unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        asyncio.run(serve())
    except (RuntimeError, OSError) as exc:
        print("Bridge setup failed:", str(exc), file=sys.stderr)
        sys.exit(1)
