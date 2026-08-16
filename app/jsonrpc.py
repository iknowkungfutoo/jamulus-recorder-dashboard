from __future__ import annotations

import json
import logging
import socket
from typing import Any

logger = logging.getLogger(__name__)

RECV_TIMEOUT_SECONDS = 5


class JsonRpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"JSON-RPC error {code}: {message}")
        self.code = code
        self.message = message


class JamulusRpcClient:
    """One-shot JSON-RPC 2.0 client over a raw newline-delimited TCP socket,
    matching Jamulus's --jsonrpcport API (auth handshake via jamulus/apiAuthentication,
    then jamulusserver/* methods). A fresh connection is opened per call since this
    is only used for occasional admin actions and low-frequency dashboard polling."""

    def __init__(self, host: str, port: int, secret: str):
        self._host = host
        self._port = port
        self._secret = secret
        self._next_id = 1

    def _call(self, method: str, params: dict | None = None) -> Any:
        sock = socket.create_connection((self._host, self._port), timeout=RECV_TIMEOUT_SECONDS)
        sock.settimeout(RECV_TIMEOUT_SECONDS)
        try:
            self._send(sock, "jamulus/apiAuth", {"secret": self._secret})
            auth_response = self._recv(sock)
            if "error" in auth_response:
                raise JsonRpcError(auth_response["error"]["code"], auth_response["error"]["message"])

            self._send(sock, method, params)
            response = self._recv(sock)
            if "error" in response:
                raise JsonRpcError(response["error"]["code"], response["error"]["message"])
            return response.get("result")
        finally:
            sock.close()

    def _send(self, sock: socket.socket, method: str, params: dict | None) -> None:
        # Jamulus's JSON-RPC server requires a `params` object on every call,
        # even ones that take no arguments -- omitting it entirely is rejected.
        request_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params if params is not None else {},
            "id": request_id,
        }
        logger.debug("JSON-RPC -> %s:%s %s", self._host, self._port, _redact(payload))
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))

    def _recv(self, sock: socket.socket) -> dict:
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        response = json.loads(buf.decode("utf-8"))
        logger.debug("JSON-RPC <- %s:%s %s", self._host, self._port, response)
        return response

    def get_recorder_status(self) -> dict:
        return self._call("jamulusserver/getRecorderStatus")

    def start_recording(self) -> Any:
        return self._call("jamulusserver/startRecording")

    def stop_recording(self) -> Any:
        return self._call("jamulusserver/stopRecording")

    def restart_recording(self) -> Any:
        return self._call("jamulusserver/restartRecording")

    def set_recording_directory(self, directory: str) -> Any:
        return self._call("jamulusserver/setRecordingDirectory", {"recordingDirectory": directory})


def _redact(payload: dict) -> dict:
    params = payload.get("params")
    if not params or "secret" not in params:
        return payload
    return {**payload, "params": {**params, "secret": "***"}}
