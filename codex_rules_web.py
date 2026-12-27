"""Local, single-file web interface for codex-prefix-rule.py."""

from __future__ import annotations

import ast
import hashlib
import json
import secrets
import shlex
import subprocess
import sys
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ASSETS = Path(__file__).resolve().with_name("web")
FILES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
}


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def argument(data, name, default=None):
    value = data.get(name, default)
    if not isinstance(value, str) or "\0" in value:
        raise RequestError(400, f"参数无效：{name}")
    value.encode("utf-8")
    return value


def split_command(data, name="command"):
    try:
        parts = shlex.split(argument(data, name))
    except ValueError as exc:
        raise RequestError(400, "请检查命令的引号和转义字符。") from exc
    if not parts or not parts[0]:
        raise RequestError(400, "请输入命令。")
    return parts


def check_command(path, data):
    parts = split_command(data)
    if not path.exists():
        return {"matchedRules": []}
    try:
        result = subprocess.run(
            ["codex", "execpolicy", "check", "--pretty", "--rules", str(path), "--", *parts],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise RequestError(503, "找不到 codex，请检查启动服务时的 PATH。") from exc
    except subprocess.TimeoutExpired as exc:
        raise RequestError(504, "Codex 检查超时，请重试。") from exc
    if result.returncode:
        raise RequestError(400, result.stderr.strip() or "Codex 无法检查该命令。")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise RequestError(502, "无法解析 Codex 的检查结果。") from exc


def describe(text, rule, redundant=False):
    return dict(pattern=rule.pattern, command=shlex.join(rule.pattern), decision=rule.decision,
                justification=rule.justification, line=rule.line, redundant=redundant,
                source=text[rule.start:rule.end])


def difference(text, before, after):
    """Compare multisets so that duplicates and line shifts do not hide changes."""
    def key(rule):
        return rule.pattern, rule.decision, rule.justification

    remaining = Counter(map(key, after))
    changed = []
    for rule in before:
        if remaining[key(rule)]:
            remaining[key(rule)] -= 1
        else:
            changed.append(describe(text, rule))
    return changed


def plan(core, text, data):
    action = argument(data, "action")
    if action == "organize":
        return core.organize_rules_text(text)[0], None
    if action not in ("remove", "edit", "add"):
        raise RequestError(400, "未知操作。")

    command = split_command(data)
    if action in ("edit", "remove"):
        original = split_command(data, "original") if action == "edit" else command
        if action == "edit":
            for rule in core.parse_rules(text):
                if rule.pattern != tuple(original):
                    continue
                block = text[rule.start:rule.end]
                call = ast.parse("prefix_rule" + block[block.index("("):], mode="eval").body
                if call.args or {kw.arg for kw in call.keywords} - {"pattern", "decision", "justification"}:
                    raise RequestError(400, f"第 {rule.line} 行有附加字段，请在规则文件中编辑以保留这些字段。")
        text, count = core.remove_rule_text(text, original)
        if not count:
            raise RequestError(400, "找不到原规则，请重新加载。")
        if action == "remove":
            return text, None
    decision = argument(data, "decision")
    reason = argument(data, "justification", "").strip()
    if decision not in core.DECISIONS or not all(command):
        raise RequestError(400, "请选择有效的策略，命令参数不能为空。")
    if any(r.pattern == tuple(command) for r in core.parse_rules(text)):
        raise RequestError(400, "该命令前缀已有规则，请直接编辑已有规则。")
    text, result = core.add_rule_text(text, command, decision, reason or None, False)
    warning = None if result.retained else "上级已有同等或更严格的规则，新前缀不会写入。"
    return text, warning


def version(text):
    return hashlib.sha256(text.encode()).hexdigest()


class RuleServer(ThreadingHTTPServer):
    def __init__(self, path, port, core):
        super().__init__(("127.0.0.1", port), Handler)
        self.authority = f"127.0.0.1:{self.server_port}"
        self.token = secrets.token_urlsafe()
        self.lock = threading.Lock()
        self.path = path
        self.core = core

    def snapshot(self):
        text = self.core.read_rules(self.path)
        rules = self.core.parse_rules(text)
        redundant = set(self.core.redundant_descendant_rules(rules))
        return dict(path=str(self.path), version=version(text), token=self.token,
                    rules=[describe(text, rule, rule in redundant) for rule in rules])

    def change(self, data, apply):
        with self.lock:
            text = self.core.read_rules(self.path)
            if data.get("version") != version(text):
                raise RequestError(409, "文件已变化，请重新加载后核对规则。")
            updated, warning = plan(self.core, text, data)
            before, after = map(self.core.parse_rules, (text, updated))
            removed, added = difference(text, before, after), difference(updated, after, before)
            if not apply:
                return dict(removed=removed, added=added, warning=warning)
            if removed or added:
                if self.core.read_rules(self.path) != text:
                    raise RequestError(409, "文件已变化，本次未写入，请重新加载。")
                self.core.write_rules(self.path, updated)
            return self.snapshot()


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Keep paths and rule data out of the terminal.
        pass

    def reply(self, status, data, mime="application/json"):
        if mime == "application/json":
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def payload(self):
        if self.headers.get("Origin") != "http://" + self.server.authority:
            raise RequestError(403, "仅允许从本地管理页面提交。")
        if self.headers.get("X-Rules-Token") != self.server.token:
            raise RequestError(403, "会话已失效，请重新加载页面。")
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "请使用 JSON。")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 65536:
            raise RequestError(413, "请求为空或超过 64 KiB。")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise RequestError(400, "需要 JSON 对象。")
        return data

    def dispatch(self):
        if self.headers.get("Host") != self.server.authority:
            raise RequestError(403, "本地地址无效。")
        if self.command == "GET":
            if self.path in FILES:
                name, mime = FILES[self.path]
                return self.reply(200, (ASSETS / name).read_bytes(), mime)
            if self.path == "/api/rules":
                return self.reply(200, self.server.snapshot())
        elif self.path in ("/api/preview", "/api/apply", "/api/check"):
            data = self.payload()
            if self.path == "/api/check":
                result = check_command(self.server.path, data)
                if "version" in data and data["version"] != version(self.server.core.read_rules(self.server.path)):
                    raise RequestError(409, "文件已变化，请重新加载后再检查。")
                return self.reply(200, result)
            return self.reply(200, self.server.change(data, self.path == "/api/apply"))
        raise RequestError(404, "页面不存在。")

    def do_GET(self):
        try:
            self.dispatch()
        except RequestError as exc:
            self.reply(exc.status, {"error": str(exc)})
        except (self.server.core.RulesError, ValueError, RecursionError) as exc:
            self.reply(400, {"error": str(exc)})
        except OSError as exc:
            self.reply(500, {"error": str(exc)})

    do_POST = do_GET


def serve(path, port, core):
    if not 0 <= port <= 65535:
        raise core.RulesError("port must be between 0 and 65535")
    try:
        with RuleServer(path.resolve(), port, core) as server:
            print(f"http://{server.authority}/", flush=True)
            print(f"规则文件：{server.path}  ·  按 Ctrl+C 停止", file=sys.stderr)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        raise core.RulesError(f"无法启动本机服务：{exc}，可以尝试 web --port 0") from exc
    return 0
