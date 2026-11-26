"""Step 3: the human reviewer.

For scoring 25 clients we can't have a person type answers each time, so `SimulatedHuman`
answers the AI's questions TRUTHFULLY from the answer key, the way a person who knows the
client's data would. It only answers what was asked: if the AI doesn't ask, it doesn't get told.

(Chunk 3 adds a real human: the same questions shown on a review screen.)
"""

from __future__ import annotations

import re


class SimulatedHuman:
    def __init__(self, answer_key: dict):
        self.key = answer_key
        self.unrecoverable = set(answer_key["unrecoverable"])

    def _resolve(self, q: dict) -> str | None:
        """Work out which table.field a question is about."""
        target = q.get("target", "")
        fields = [f"{t}.{f}" for t, fs in self.key["mapping"].items() for f in fs]
        if target in fields:
            return target
        hits = [f for f in fields if f.split(".")[1] == target.split(".")[-1]]
        if len(hits) == 1:
            return hits[0]
        text = (q.get("question", "") + " " + target).lower()
        hits = [f for f in fields if f.split(".")[1] in text or f.split(".")[1].replace("_", " ") in text]
        return hits[0] if len(hits) == 1 else None

    def answer(self, q: dict) -> dict:
        target = self._resolve(q)
        qtype = q.get("type", "other")
        text = q.get("question", "").lower()
        conv = self.key["conventions"]
        waive = None

        if target in self.unrecoverable:
            answer = ("Confirmed: the client did not send this field. Leave it empty for this load; "
                      "I accept the gap and will chase the client for it.")
            waive = target
        elif qtype == "date_order" or re.search(r"day.{0,20}month|month.{0,20}day|dd/mm|mm/dd", text):
            d = conv["dates"].get(target or "", {})
            if d.get("slash_order"):
                answer = ("Day first (DD/MM/YYYY)." if d["slash_order"] == "DMY" else "Month first (MM/DD/YYYY).")
                if d.get("two_digit_year"):
                    answer += " Years are written with 2 digits."
            else:
                answer = "These dates are not written as NN/NN/NNNN in this file, so day/month order doesn't apply."
        elif qtype == "amount_in_cents" or "cent" in text or "pence" in text:
            answer = ("Yes: amounts are in cents/pence, divide by 100." if conv["amount"]["cents"]
                      else "No: amounts are in the main currency unit (pounds, euros, dollars).")
        elif qtype == "decimal_comma" or "comma" in text:
            answer = ("Yes: a comma is the decimal mark (1.234,50 means 1234.50)." if conv["amount"]["decimal_comma"]
                      else "No: a dot is the decimal mark.")
        elif qtype in ("missing_field", "mapping") and target:
            table, f = target.split(".")
            cols = self.key["mapping"][table][f]
            answer = (f"It is in column(s) {cols}." if cols else "That field is not in the file.")
        else:
            answer = "I can't answer that one. Use what the data shows, and flag anything you're unsure of."
        return {"id": q.get("id"), "question": q.get("question"), "target": target, "answer": answer, "waive": waive}
