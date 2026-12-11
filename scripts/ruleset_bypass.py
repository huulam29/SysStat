#!/usr/bin/env python3
"""Used by setup-release-bot.sh: print a ruleset (as GET returns it) ready to PUT back, with deploy keys
added to its bypass list. Exits 1 (printing nothing) if deploy keys can already bypass it."""
import json
import sys

FIELDS = ("name", "target", "enforcement", "conditions", "rules", "bypass_actors")

with open(sys.argv[1]) as fh:
    ruleset = json.load(fh)
actors = ruleset.get("bypass_actors") or []
if any(a.get("actor_type") == "DeployKey" for a in actors):
    sys.exit(1)
actors.append({"actor_id": None, "actor_type": "DeployKey", "bypass_mode": "always"})
ruleset["bypass_actors"] = actors
print(json.dumps({k: ruleset[k] for k in FIELDS if k in ruleset}))
