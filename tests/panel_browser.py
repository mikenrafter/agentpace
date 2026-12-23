"""Small standard-library CDP client for the exported panel's JavaScript tests."""

import base64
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

    def screenshot(self, path, session, full=True):
        self.evaluate(
            "(async()=>{await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));await Promise.all(document.getAnimations().filter(a=>a.effect.getTiming().iterations!==Infinity).map(a=>a.finished));return true;})()",
            session,
        )
        layout = self.call("Page.getLayoutMetrics", session=session)["cssContentSize"]
        options = dict(format="png", captureBeyondViewport=full)
        if full:
            options["clip"] = dict(
                x=0, y=0, width=layout["width"], height=layout["height"], scale=1
            )
        result = self.call("Page.captureScreenshot", options, session)
        path.write_bytes(base64.b64decode(result["data"]))

    def tap(self, selector, session):
        rect = self.evaluate(
            f"(()=>{{const r=document.querySelector({json.dumps(selector)}).getBoundingClientRect();return {{x:r.x+r.width/2,y:r.y+r.height/2}};}})()",
            session,
        )
        self.call(
            "Input.dispatchMouseEvent",
            dict(type="mousePressed", button="left", buttons=1, clickCount=1, **rect),
            session,
        )
        self.call(
            "Input.dispatchMouseEvent",
            dict(type="mouseReleased", button="left", buttons=0, clickCount=1, **rect),
            session,
        )

    def close(self):
        self.call("Browser.close")
        self.process.wait(timeout=10)
        self.process.stdin.close()
        self.process.stdout.close()
        self.stderr.close()
