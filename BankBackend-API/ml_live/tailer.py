"""Read complete appended OTLP lines once, preserving file identity across rotation."""

import json
import os


class JsonlTail:
    def __init__(self, directory, from_end=True, max_read=8 * 1024 * 1024):
        self.directory, self.max_read = directory, max_read
        self.files, self.notices = {}, []
        if from_end:
            for path in directory.glob("*.jsonl"):
                stat = path.stat()
                with path.open("rb") as source:
                    source.seek(max(0, stat.st_size - 1))
                    partial = stat.st_size > 0 and source.read(1) != b"\n"
                self.files[stat.st_dev, stat.st_ino] = {"offset": stat.st_size, "buffer": b"", "skip": partial}

    def poll(self):
        documents, present = [], set()
        for path in sorted(self.directory.glob("*.jsonl")):
            try:
                with path.open("rb") as source:
                    stat = os.fstat(source.fileno())
                    key = stat.st_dev, stat.st_ino
                    present.add(key)
                    cursor = self.files.setdefault(key, {"offset": 0, "buffer": b"", "skip": False})
                    if stat.st_size < cursor["offset"]:
                        cursor.update(offset=0, buffer=b"", skip=False)
                        self.notices.append({"kind": "truncated_file", "file": path.name})
                    source.seek(cursor["offset"])
                    chunk = source.read(self.max_read)
                    cursor["offset"] += len(chunk)
            except FileNotFoundError:
                continue
            parts = (cursor["buffer"] + chunk).split(b"\n")
            cursor["buffer"] = parts.pop()
            if len(cursor["buffer"]) > self.max_read:
                raise ValueError("OTLP line exceeds bounded read buffer")
            if cursor["skip"] and parts:
                parts.pop(0)
                cursor["skip"] = False
            for line in parts:
                if not line.strip():
                    continue
                try:
                    documents.append(json.loads(line))
                except (ValueError, UnicodeError) as error:
                    self.notices.append({"kind": "invalid_json_line", "file": path.name})
        if len(self.files) > 100:
            self.files = {k: v for k, v in self.files.items() if k in present}
        return documents
