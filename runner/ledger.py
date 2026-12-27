"""epsiloneridani-review ledger — the on-disk review state (ledger.json).

Run as a script (runner/ on sys.path), so imports are flat siblings, not package-relative.

The ledger is one JSON file: {"days": {date: usd_spent}, "prs": {pr: {"rounds": [...],
"state": {rubric: case_file}, "scoreboard_comment_id": id}}}. This wraps that dict with the
load / per-day spend / persist operations; the format on disk is unchanged (json.dumps indent=2),
and `.data` is the same dict the rest of the runner reads and mutates directly.
"""
import json

# A store written by a --search-tools run (an opt-in test arm whose reviewers had tools outside the
# audited set) carries this file. Its verdicts must not be posted, and must not be carried forward
# by an ordinary round, so the engine refuses to continue such a store and post.py refuses to post
# from it. A file beside the ledger rather than a key inside it: the ledger's format is unchanged.
SEARCH_TOOLS_MARKER = "SEARCH_TOOLS_RUN"


def is_search_tools_store(store):
    return (store / SEARCH_TOOLS_MARKER).exists()


def mark_search_tools_store(store):
    (store / SEARCH_TOOLS_MARKER).write_text(
        "This review store was written by a --search-tools test run. Its verdicts are not posted\n"
        "and not reused: delete the directory rather than reviewing with it again.\n")


class Ledger:
    def __init__(self, path):
        self.path = path
        self.data = (json.loads(path.read_text()) if path.exists()
                     else {"days": {}, "prs": {}})

    def spent(self, day):
        """USD already spent today (across all PRs), the base for the daily-budget reservation."""
        return self.data["days"].get(day, 0.0)

    def set_spent(self, day, amount):
        self.data["days"][day] = round(amount, 6)

    def pr_state(self, pr):
        """The per-PR record, with its sub-structures defaulted (rounds / case files / scoreboard id)."""
        ps = self.data["prs"].setdefault(str(pr), {})
        ps.setdefault("rounds", [])
        ps.setdefault("state", {})            # per-rubric case files (= scoreboard/staleness)
        ps.setdefault("scoreboard_comment_id", None)
        return ps

    def persist(self):
        self.path.write_text(json.dumps(self.data, indent=2))
