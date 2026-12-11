#!/usr/bin/env python3
"""Print a GitHub ruleset ready to PUT back with deploy keys allowed to bypass it."""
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
