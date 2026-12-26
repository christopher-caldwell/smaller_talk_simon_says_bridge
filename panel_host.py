"""Host-only operations for the shared Simon viewer."""
from viewer import ACTION, Changed
from ui_server import WorkspaceHandler


class HostHandler(WorkspaceHandler):
    def started(self, result, data, focus):
        if data.get("chat") == "new" and focus is not None:
            self.server.out.emit({"type": "open_thread", "thread": result["launch"], "focus": focus})

    def extra_action(self, path, data, name, focus, text):
        panel, out = self.server.panel, self.server.out
        if path in ("/api/chat", "/api/step", "/api/draft", "/api/explain") and focus != panel.focus[0]:
            raise Changed("The active chat changed. Try again in the intended conversation.")
        if path == "/api/chat" and panel.threads is not None:
            target, request = panel.question(name, text("request"))
            out.emit({"type": "open_thread", "thread": target, "focus": focus, "request": request})
            return self.json(200, {"ok": True})
        if path == "/api/step":
            title, body = panel.step_draft(name, data.get("index"), text("rev", 20))
            out.emit({"type": "draft", "title": title, "text": body, "focus": focus})
            return self.json(200, {"ok": True})
        if path == "/api/draft":
            action, rev = text("action", 20), text("rev", 20)
            if not (name and action and rev and ACTION.fullmatch(action)):
                return self.fail(400, "Bad draft request.")
            title, body = panel.draft(name, action, rev)
            out.emit({"type": "draft", "title": title, "text": body, "focus": focus})
            return self.json(200, {"ok": True, "bytes": len(body.encode())})
        if panel.allow_review:
            if path == "/api/explain":
                title, body, excerpt = panel.diff_draft(name, data)
                out.emit({"type": "draft", "title": title, "text": body, "focus": focus,
                          "prompt": "Explain this diff, what it changes, and what I should verify before approving."})
                return self.json(200, {"excerpt": excerpt})
        self.fail(404, "Not found.")
