# Copyright 2026 Drammeh Saleem Bashir
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The deliverable contract and the gate that checks it before the agent stops.

Early in a task the model declares, with the `declare_deliverables` tool, every
file the task asks for and every hard constraint (safety and feasibility) it
must meet. When the model then tries to finish, the harness checks each
declared file inside the task container: it exists, is not empty, and opens as
the format its name says (docx, xlsx, pptx, pdf, json, csv, png and so on). The
result goes back to the model with a review checklist, so a missing file, a
broken document or an unchecked hard constraint is fixed before the run ends.

The gate never looks at graders, reference files or the harness's own
artifacts: it only reads the files the model itself declared.
"""

from __future__ import annotations

import json
from typing import Any

# A Python program run in the task container. It reads a JSON list of paths on
# stdin and prints one JSON object per path. Standard library only, so it runs
# in any container that has python3.
CHECK_SCRIPT = r'''
import json, os, sys, zipfile, csv

def check(p):
    if not os.path.exists(p):
        return {"path": p, "ok": False, "why": "missing"}
    if os.path.isdir(p):
        n = sum(len(f) for _, _, f in os.walk(p))
        return {"path": p, "ok": n > 0, "why": f"folder with {n} files" if n else "empty folder"}
    size = os.path.getsize(p)
    if size == 0:
        return {"path": p, "ok": False, "why": "empty file"}
    ext = os.path.splitext(p)[1].lower()
    try:
        if ext in (".docx", ".xlsx", ".pptx", ".xlsm"):
            need = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".xlsm": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}[ext]
            with zipfile.ZipFile(p) as z:
                if need not in z.namelist():
                    return {"path": p, "ok": False, "why": f"not a real {ext} file (no {need})"}
        elif ext == ".pdf":
            with open(p, "rb") as f:
                head = f.read(5)
                f.seek(max(0, size - 2048))
                tail = f.read()
            if head != b"%PDF-":
                return {"path": p, "ok": False, "why": "not a real PDF (no %PDF- header)"}
            if b"%%EOF" not in tail:
                return {"path": p, "ok": False, "why": "PDF looks cut off (no %%EOF)"}
        elif ext == ".json":
            with open(p, encoding="utf-8") as f:
                json.load(f)
        elif ext in (".csv", ".tsv"):
            with open(p, encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f, delimiter="\t" if ext == ".tsv" else ","))
            if len(rows) < 2:
                return {"path": p, "ok": False, "why": f"only {len(rows)} row(s)"}
        elif ext == ".png":
            with open(p, "rb") as f:
                if f.read(8) != b"\x89PNG\r\n\x1a\n":
                    return {"path": p, "ok": False, "why": "not a real PNG"}
        elif ext in (".jpg", ".jpeg"):
            with open(p, "rb") as f:
                if f.read(2) != b"\xff\xd8":
                    return {"path": p, "ok": False, "why": "not a real JPEG"}
        elif ext in (".md", ".txt", ".py", ".tex", ".html", ".dxf", ".scr", ".svg", ".yaml", ".yml"):
            with open(p, encoding="utf-8") as f:
                text = f.read()
            if not text.strip():
                return {"path": p, "ok": False, "why": "only whitespace"}
            low = text.lower()
            for mark in ("todo", "tbd", "lorem ipsum", "placeholder"):
                if mark in low:
                    return {"path": p, "ok": True, "why": f"{size} bytes, but contains '{mark}'"}
    except Exception as e:
        return {"path": p, "ok": False, "why": f"does not open: {type(e).__name__}: {str(e)[:120]}"}
    return {"path": p, "ok": True, "why": f"{size} bytes"}

for p in json.load(sys.stdin):
    print(json.dumps(check(p)))
'''


def normalize(args: dict[str, Any]) -> dict[str, list[str]]:
  """Cleans the arguments of a `declare_deliverables` call."""

  def strings(value: Any) -> list[str]:
    if isinstance(value, str):
      value = [value]
    if not isinstance(value, list):
      return []
    out = []
    for item in value:
      text = (json.dumps(item) if isinstance(item, dict) else str(item)).strip()
      if text and text not in out:
        out.append(text[:400])
    return out[:60]

  return {
      "files": strings(args.get("files")),
      "hard_constraints": strings(args.get("hard_constraints")),
      "objective": strings(args.get("objective")),
  }


def merge(old: dict[str, list[str]], new: dict[str, list[str]]) -> dict[str, list[str]]:
  """Adds a later declaration to the contract (a later call refines, never shrinks it)."""
  out = {k: list(v) for k, v in old.items()}
  for key, values in new.items():
    have = out.setdefault(key, [])
    for v in values:
      if v not in have:
        have.append(v)
  return out


def command(paths: list[str]) -> str:
  """The bash command that runs the check in the task container."""
  data = json.dumps(paths).replace("'", "'\\''")
  script = CHECK_SCRIPT.replace("'", "'\\''")
  return f"printf '%s' '{data}' | python3 -c '{script}'"


def parse(output: str) -> list[dict[str, Any]]:
  """Reads the check's output lines; lines that are not results are ignored."""
  results = []
  for line in output.splitlines():
    line = line.strip()
    if line.startswith("{") and line.endswith("}"):
      try:
        results.append(json.loads(line))
      except json.JSONDecodeError:
        pass
  return results


def review_message(
    contract: dict[str, list[str]] | None,
    results: list[dict[str, Any]] | None,
    minutes_left: int | None,
) -> str:
  """The message that asks the model to review its work before it stops."""
  lines = ["Before you finish, review your work against the task."]
  if not contract or not contract.get("files"):
    lines.append(
        "You have not declared your deliverables. Call declare_deliverables"
        " with the path of every file the task asks for and every hard"
        " constraint, then check each one."
    )
  else:
    bad = [r for r in results or [] if not r.get("ok")]
    warn = [r for r in results or [] if r.get("ok") and "but" in str(r.get("why", ""))]
    lines.append("Deliverable check, run in the container just now:")
    for r in results or []:
      mark = "OK " if r.get("ok") else "FAIL"
      lines.append(f"  [{mark}] {r.get('path')}: {r.get('why')}")
    if results is None:
      lines.append("  (the check could not run; open each file yourself)")
    if bad:
      lines.append("Fix every FAIL first: a missing or broken deliverable scores nothing.")
    if warn:
      lines.append("Some files still hold placeholder text: replace it with the real content.")
    if contract.get("hard_constraints"):
      lines.append("Hard constraints you declared (breaking any one caps the score):")
      lines.extend(f"  - {c}" for c in contract["hard_constraints"])
      lines.append(
          "Re-check each one with code against your final numbers, and state in"
          " the deliverable the value you got, the limit, and the clause or"
          " rule it comes from."
      )
    if contract.get("objective"):
      lines.append(
          "Objective: " + "; ".join(contract["objective"]) + ". Once every hard"
          " constraint holds, improve the design toward it if time allows,"
          " keeping every constraint met."
      )
  lines.append(
      "Then read the task once more and confirm every requested item, value,"
      " table, drawing and file name is there, in the format and units asked."
  )
  if minutes_left is not None:
    lines.append(f"You have about {minutes_left} minutes left.")
  lines.append(
      "When everything is right, answer without calling a tool: your final"
      " summary, with the path of each file and the key results."
  )
  return "\n".join(lines)
