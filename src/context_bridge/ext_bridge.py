"""Browser companion bridge over loopback JSON-RPC."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import struct
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .bundle import BundleOptions, create_bundle
from .patches import PatchOptions, apply_patch_text
from .safety import RootPolicy
from .select import SelectOptions, select_context


DEFAULT_TOKEN_FILE = Path.home() / ".config" / "context-bridge" / "ext-token"
NATIVE_HOST_NAME = "com.context_bridge.native_host"


def ensure_token(token_file: Path = DEFAULT_TOKEN_FILE) -> str:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    if token_file.exists():
        token = token_file.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(32)
    token_file.write_text(token, encoding="utf-8")
    return token


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def serve(port: int = 8765, token_file: Path = DEFAULT_TOKEN_FILE) -> None:
    token = ensure_token(token_file)
    digest = token_digest(token)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.headers.get("X-Context-Bridge-Token") != digest:
                self.send_response(401)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            response = handle_json_rpc(payload)
            body = json.dumps(response, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"context-bridge ext bridge listening on http://127.0.0.1:{port}")
    print(f"pairing token sha256: {digest}")
    server.serve_forever()


def native_host_loop() -> int:
    """Run a Chrome Native Messaging host.

    Chrome Native Messaging uses a 32-bit native-endian length prefix followed
    by one UTF-8 JSON message. We keep the payload as JSON-RPC so the browser
    extension and loopback bridge share one method surface.
    """

    while True:
        raw_length = sys.stdin.buffer.read(4)
        if raw_length == b"":
            return 0
        if len(raw_length) != 4:
            write_native_message({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "short native message header"}})
            return 1
        (length,) = struct.unpack("=I", raw_length)
        payload_bytes = sys.stdin.buffer.read(length)
        if len(payload_bytes) != length:
            write_native_message({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "short native message body"}})
            return 1
        try:
            payload = json.loads(payload_bytes.decode("utf-8"))
            response = handle_json_rpc(payload)
        except Exception as exc:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        write_native_message(response)


def write_native_message(payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("=I", len(body)))
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


def native_main() -> int:
    return native_host_loop()


def handle_json_rpc(payload: dict[str, Any]) -> dict[str, Any]:
    method = str(payload.get("method", ""))
    params = payload.get("params") or {}
    request_id = payload.get("id")
    try:
        result = call_method(method, params)
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32000, "message": str(exc)}}


def call_method(method: str, params: dict[str, Any]) -> Any:
    root = Path(params.get("root", ".")).expanduser().resolve()
    policy = RootPolicy.single(root)
    if method == "pack_context":
        result = create_bundle(
            BundleOptions(
                root=root,
                include_globs=tuple(params.get("include", ["**/*"])),
                max_files=int(params.get("max_files", 200)),
                max_total_bytes=int(params.get("max_total_bytes", 2 * 1024 * 1024)),
                visual=bool(params.get("visual", False)),
            ),
            policy=policy,
        )
        return result.text
    if method == "select_context_for_task":
        result = select_context(
            SelectOptions(
                root=root,
                task=str(params["task"]),
                max_files=int(params.get("max_files", 24)),
                max_tokens=int(params.get("max_tokens", 30_000)),
            ),
            policy=policy,
        )
        return result.text
    if method == "apply_patches":
        result = apply_patch_text(
            str(params["patch_text"]),
            PatchOptions(
                root=root,
                dry_run=not bool(params.get("write", False)),
                verify=bool(params.get("verify", True)),
            ),
            policy=policy,
        )
        return result.to_dict()
    raise ValueError(f"unsupported extension method: {method}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="context-bridge ext")
    sub = parser.add_subparsers(dest="command", required=True)
    serve_cmd = sub.add_parser("serve")
    serve_cmd.add_argument("--port", type=int, default=8765)
    serve_cmd.add_argument("--token-file", default=str(DEFAULT_TOKEN_FILE))
    token_cmd = sub.add_parser("token")
    token_cmd.add_argument("--token-file", default=str(DEFAULT_TOKEN_FILE))
    pair_cmd = sub.add_parser("pair")
    pair_cmd.add_argument("--token-file", default=str(DEFAULT_TOKEN_FILE))
    native_cmd = sub.add_parser("native-host")
    _ = native_cmd
    manifest_cmd = sub.add_parser("native-manifest")
    manifest_cmd.add_argument("--extension-id", required=True)
    manifest_cmd.add_argument("--output")
    manifest_cmd.add_argument("--host-path")
    args = parser.parse_args(argv)
    if args.command == "native-host":
        return native_host_loop()
    if args.command == "native-manifest":
        manifest_path = write_native_manifest(
            extension_id=args.extension_id,
            output=Path(args.output).expanduser() if args.output else default_native_manifest_path(),
            host_path=Path(args.host_path).expanduser() if args.host_path else None,
        )
        print(manifest_path)
        return 0
    token_file = Path(args.token_file).expanduser()
    if args.command == "serve":
        serve(args.port, token_file)
        return 0
    token = ensure_token(token_file)
    if args.command == "token":
        print(token)
    elif args.command == "pair":
        print(token_digest(token))
    return 0


def write_native_manifest(extension_id: str, output: Path, host_path: Path | None = None) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    host = host_path or default_native_host_command()
    manifest = {
        "name": NATIVE_HOST_NAME,
        "description": "Context Bridge native messaging host",
        "path": str(host),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id}/"],
    }
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return output


def default_native_manifest_path() -> Path:
    if os.name == "nt":
        return Path.home() / "AppData" / "Local" / "context-bridge" / f"{NATIVE_HOST_NAME}.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "NativeMessagingHosts" / f"{NATIVE_HOST_NAME}.json"
    return Path.home() / ".config" / "google-chrome" / "NativeMessagingHosts" / f"{NATIVE_HOST_NAME}.json"


def default_native_host_command() -> Path:
    found = shutil.which("context-bridge-native-host")
    if found:
        return Path(found)
    raise RuntimeError("context-bridge-native-host was not found on PATH; pass --host-path explicitly")
