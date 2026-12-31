"""The other side of the door for the tests: the line protocol, a key file, and how an answer compares to an example."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

EXAMPLES = Path(__file__).parent / "fixtures" / "phone"


def new_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def signature(key: ec.EllipticCurvePrivateKey, text: str) -> str:
    return base64.b64encode(key.sign(text.encode("utf-8"), ec.ECDSA(hashes.SHA256()))).decode("ascii")


def write_key_file(path: Path, key: ec.EllipticCurvePrivateKey | None = None) -> Path:
    public = (key or new_key()).public_key()
    line = public.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    path.write_text(f"# a test's own\n\n{line.decode()} test\n", encoding="utf-8")
    return path


class Closed(Exception):
    pass


class Phone:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.pushes: list[dict[str, Any]] = []  # those that came and nobody has taken
        self.sizes: list[int] = []
        self._number = 0

    @classmethod
    async def connect(cls, data: Path, key: str | None = None, **how: Any) -> Phone:
        said = json.loads((data / "phone.json").read_text(encoding="utf-8"))
        reader, writer = await asyncio.open_connection("127.0.0.1", said["port"], limit=8 * 1024 * 1024, **how)
        phone = cls(reader, writer)
        await phone.send({"key": said["key"] if key is None else key})
        return phone

    async def send(self, *messages: Any) -> None:
        self.writer.write(b"".join(m if isinstance(m, bytes) else json.dumps(m).encode() + b"\n" for m in messages))
        await self.writer.drain()

    async def read(self, timeout: float = 5.0) -> dict[str, Any]:
        line = await asyncio.wait_for(self.reader.readline(), timeout)
        if not line.endswith(b"\n"):
            raise Closed
        self.sizes.append(len(line))
        return json.loads(line.decode("utf-8"))

    async def answer(self, op: str, **args: Any) -> dict[str, Any]:
        self._number += 1
        await self.send({"id": self._number, "op": op, "args": args})
        while True:
            said = await self.read()
            if "push" in said:
                self.pushes.append(said)
                continue
            assert said["id"] == self._number, said
            return said

    async def ask(self, op: str, **args: Any) -> dict[str, Any]:
        said = await self.answer(op, **args)
        assert said["ok"], said
        return said["result"]

    async def push(self, kind: str, timeout: float = 5.0, **having: Any) -> dict[str, Any]:
        def _wanted(push: dict[str, Any]) -> bool:
            return push["push"] == kind and all(push.get(k) == v for k, v in having.items())

        for i, push in enumerate(self.pushes):
            if _wanted(push):
                return self.pushes.pop(i)
        while True:
            said = await self.read(timeout)
            if "push" in said and _wanted(said):
                return said
            self.pushes.append(said)

    async def closed(self, timeout: float = 5.0) -> bytes:
        """Wait until Bridge closes, and give what it said before."""
        try:
            return await asyncio.wait_for(self.reader.read(), timeout)
        except ConnectionError:
            return b""

    def close(self) -> None:
        self.writer.close()


def example(name: str) -> dict[str, Any]:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


_BY_ID = ("new_chat", "by_model", "chats")  # objects whose keys are ids; a list of that name is no object


def unlike(got: Any, want: Any, where: str = "result") -> str | None:
    """Where an answer differs from an example in its keys or in the kind of a value, or None. null stands for any."""
    if got is None or want is None:
        return None
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return f"{where}: {got!r} is no object"
        if where.rsplit(".", 1)[-1] in _BY_ID:
            want = {key: next(iter(want.values())) for key in got}
        if set(got) != set(want):
            return f"{where}: {sorted(got)} is not {sorted(want)}"
        return next((found for key in got if (found := unlike(got[key], want[key], f"{where}.{key}"))), None)
    if isinstance(want, list):
        if not isinstance(got, list):
            return f"{where}: {got!r} is no list"
        for i, one in enumerate(got):
            found = [unlike(one, other, f"{where}[{i}]") for other in want]
            if want and all(found):
                alike = [f for f, other in zip(found, want) if isinstance(one, dict) and other.get("kind") == one.get("kind")]
                return (alike or found)[0]
        return None
    number = (int, float)
    same = isinstance(got, number) and isinstance(want, number) if not isinstance(want, bool) else isinstance(got, bool)
    return None if same and isinstance(got, bool) == isinstance(want, bool) or type(got) is type(want) else f"{where}: {got!r} is not like {want!r}"
