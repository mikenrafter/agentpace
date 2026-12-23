"""Small standard-library CDP client for the exported panel's JavaScript tests."""

import json
import os
import select
import subprocess


class Browser:
    def __init__(self, executable, root):
        self.root = root
        self.stderr = (root / "chromium.log").open("w")
        self.process = subprocess.Popen(
            [
                "bash",
                "-c",
                'exec 3<&0 4>&1; exec "$@"',
                "cdp",
                executable,
                "--headless",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--no-first-run",
                "--disable-background-networking",
                "--remote-debugging-pipe",
                "--user-data-dir=" + str(root / "profile"),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.stderr,
        )
        self.sequence = 0
        self.pending = b""
        self.errors = []

    def call(self, method, params=None, session=None):
        self.sequence += 1
        payload = dict(id=self.sequence, method=method, params=params or {})
        if session:
            payload["sessionId"] = session
        self.process.stdin.write(json.dumps(payload).encode() + b"\0")
        self.process.stdin.flush()
        while True:
            while b"\0" not in self.pending:
                readable, _, _ = select.select([self.process.stdout], [], [], 30)
                if not readable:
                    raise TimeoutError(method)
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(
                        "Chromium closed: " + (self.root / "chromium.log").read_text()[-1000:]
                    )
                self.pending += chunk
            message, self.pending = self.pending.split(b"\0", 1)
            response = json.loads(message)
            event = response.get("method")
            if event == "Runtime.exceptionThrown":
                self.errors.append(response["params"]["exceptionDetails"])
            if event == "Runtime.consoleAPICalled" and response["params"]["type"] == "error":
                self.errors.append(response["params"])
            if event == "Log.entryAdded" and response["params"]["entry"]["level"] == "error":
                self.errors.append(response["params"])
            if response.get("id") == self.sequence:
                if response.get("error"):
                    raise RuntimeError(response["error"])
                return response.get("result", {})

    def evaluate(self, expression, session):
        result = self.call(
            "Runtime.evaluate",
            dict(expression=expression, returnByValue=True, awaitPromise=True),
            session,
        )
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"])
        return result.get("result", {}).get("value")

    def close(self):
        self.call("Browser.close")
        self.process.wait(timeout=10)
        self.process.stdin.close()
        self.process.stdout.close()
        self.stderr.close()
