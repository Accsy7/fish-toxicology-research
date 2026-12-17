"""Summarize a hosted CodeQL run without publishing source locations or SARIF."""
import json
import math
import os
from pathlib import Path


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def check(sarif):
    require(sarif.get("version") == "2.1.0" and sarif.get("runs"), "Missing SARIF run")
    total = flagged = elevated = 0
    for run in sarif["runs"]:
        tool = run["tool"]
        require(tool["driver"]["name"] == "CodeQL", "Unexpected analysis tool")
        require(all(item.get("executionSuccessful", True) is True for item in run.get("invocations", [])),
                "Incomplete source review")
        rules = {}
        for pack in [tool["driver"], *tool.get("extensions", [])]:
            for rule in pack.get("rules", []):
                rules[rule["id"]] = rule
        require(rules and isinstance(run.get("results"), list), "No rule metadata or analysis result")
        total += len(rules)
        for item in run["results"]:
            if item.get("kind", "fail") in {"notApplicable", "pass"}:
                continue
            rule = rules[item["ruleId"]]
            level = item.get("level", rule.get("defaultConfiguration", {}).get("level", "warning"))
            severity = rule.get("properties", {}).get("security-severity")
            score = float(severity) if severity is not None else None
            require(score is None or math.isfinite(score) and 0 <= score <= 10, "Unexpected SARIF severity")
            flagged += 1
            if level == "error" or (score is not None and score >= 7) or (score is None and level == "warning"):
                elevated += 1
    return total, flagged, elevated


def main():
    env = os.environ
    require(env.get("GITHUB_ACTIONS") == "true" and env.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and env.get("GITHUB_REPOSITORY") == "Accsy7/fish-toxicology-research", "Original hosted checks only")
    language = env["REVIEW_LANGUAGE"]
    require(language in {"python", "actions", "javascript-typescript", "csharp"}, "Unexpected review language")
    folder = Path(env["REVIEW_RESULTS"])
    files = list(folder.glob("*.sarif"))
    require(len(files) == 1, "Expected one analysis per job")
    total, flagged, elevated = check(json.loads(files[0].read_bytes()))
    print("SOURCE_REVIEW", language, "rules", total, "findings", flagged, "blocking", elevated, flush=True)
    require(not elevated, "Review blocking source findings before signing or attesting this build")
    report = dict(schema=1, engine="CodeQL", version=env["REVIEW_VERSION"], language=language, rules=total,
                  findings=flagged, blocking=elevated, suite="default", build_mode="none",
                  commit=env["GITHUB_SHA"], run=env["GITHUB_RUN_ID"])
    target = Path(env["RUNNER_TEMP"]) / ("code-" + language + ".json")
    target.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
