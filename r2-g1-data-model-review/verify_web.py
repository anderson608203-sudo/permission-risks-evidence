"""Recompute G1 webpage identities and counts without external dependencies."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(root):
    def read(name):
        return (root / name).read_bytes()

    def load(name):
        return json.loads(read(name))

    def tsv(name):
        return list(csv.DictReader(read(name).decode("utf-8").splitlines(), delimiter="\t"))

    manifest = load("Manifest.json")
    entries = manifest["files"]
    paths = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    check(set(entries) | {"Manifest.json"} == paths, "Unexpected or missing review files")
    check(sha(canonical(entries)) == manifest["payload_id"], "Wrong web manifest identity")
    for name, pins in entries.items():
        data = read(name)
        check(len(data) == pins["bytes"] and sha(data) == pins["sha256"], f"Web payload mismatch {name}")
        if name.endswith(".md"):
            for href in re.findall(r"\]\(([^)]+)\)", data.decode("utf-8")):
                if not (href.startswith("#") or "://" in href):
                    linked = (root / name).parent / href.partition("#")[0]
                    check(linked.resolve().is_relative_to(root) and linked.is_file(),
                          f"Broken link in {name}: {href}")

    audit = load("Data/Audit.json")
    plan = load("Data/CorpusPlan.json")
    index = load("Data/DatasetIndex.json")
    weights = load("Model/Weights.json")
    run = load("Model/TrainingReceipt.json")
    curve = load("Model/Curve.json")
    cohort = tsv("Data/Members.tsv")
    schedule = {r["id"]: r for r in plan["schedule"]}
    idx = {r["id"]: r for r in index["cases"]}
    members = {r["id"]: r for r in cohort}
    check(len(members) == len(cohort) == len(schedule) and set(members) == set(schedule), "Candidate count")
    check(sha(canonical(plan)) == index["plan_id"], "Frozen split ID")
    check(weights == run["weights"] == audit["model"], "Training/model metadata mismatch")
    check(weights["model_id"] == sha(canonical({k: v for k, v in weights.items() if k != "model_id"})),
          "Model metadata identity")
    check(sha(canonical(sorted([r for r in idx.values() if r["split"] != "test"], key=lambda r: r["id"])))
          == weights["fit_identity"], "Training cohort identity")
    check(len(curve) == weights["epochs_run"] and
          min(curve, key=lambda row: row["validation"]["loss"])["epoch"] == weights["selected_epoch"],
          "Model selection history")
    check(load("Model/TrainingConfig.json") == weights["config"], "Model configuration mismatch")

    groups = {}
    split_rows = defaultdict(list)
    finished = []
    failure = []
    for row in cohort:
        member = row["id"]
        fold = row["planned_split"]
        group = row["family_group"]
        original = schedule[member]
        check(fold == original["split"] and group == original["family_group"] and
              row["source_sha256"] == original["source"], f"Candidate lineage {member}")
        check(groups.setdefault(group, fold) == fold, f"Clone group crosses folds {member}")
        split_rows[fold].append(row)
        if row["build_status"] == "completed":
            finished.append(member)
        else:
            check(member not in idx and row["failure_reason"] and not row["labels_id"], f"Failure leakage {member}")
            failure.append(row)
    check(tsv("Data/Failures.tsv") == failure and set(finished) == set(idx), "Build roster mismatch")
    for filename in ("Train", "Validation", "Test"):
        check(tsv("Data/" + filename + ".tsv") == split_rows[filename.lower()],
              f"Split roster mismatch {filename}")

    found = set()
    counts = defaultdict(Counter)
    rules = defaultdict(Counter)
    state_count = Counter()
    actual = Counter()
    by_test = {}
    labels = {}
    for name in sorted(p for p in entries if p.startswith("Data/WeakLabels/Labels-") and p.endswith(".json")):
        for record in load(name)["members"]:
            member = record["member"]
            check(member not in found and member in idx, "Duplicate or unfrozen web label member")
            found.add(member)
            original, roster, case = idx[member], members[member], record["label_artifact"]
            check(case["graph_id"] == original["graph_id"] == roster["graph_id"] and
                  case["artifact_id"] == original["labels_id"] == roster["labels_id"] and
                  roster["build_id"] == case["build_id"], f"Wrong label binding {member}")
            check(record["original_path"] == original["labels"] and
                  sha(canonical(case) + b"\n") == record["original_decoded_sha256"] and
                  sha(canonical({k: v for k, v in case.items() if k != "artifact_id"})) == case["artifact_id"],
                  f"Changed label artifact {member}")
            fold = original["split"]
            check(len(case["rows"]) == int(roster["state_nodes"]), f"State denominator {member}")
            state_ids = set()
            used = False
            for row in case["rows"]:
                state = row["state"]
                check(state not in state_ids, f"Duplicate State {member}/{state}")
                state_ids.add(state)
                labels[member, state] = row
                targets = []
                for task in ("P", "F"):
                    label = row["labels"][task]
                    signs = {v["sign"] for v in label["votes"]}
                    expected = next(iter(signs)) if len(signs) == 1 else None
                    status = "resolved_weakly" if len(signs) == 1 else "conflict" if signs else "abstained"
                    confidence = max(v["confidence"] for v in label["votes"]) if len(signs) == 1 else 0
                    check((label["value"], label["status"], label["confidence"]) ==
                          (expected, status, confidence), f"Label fusion {member}/{state}/{task}")
                    bucket = {1: "positive", 0: "negative", None: "unknown"}[label["value"]]
                    counts[fold][task, bucket] += 1
                    if status == "conflict":
                        counts[fold][task, "conflict"] += 1
                    for vote in label["votes"]:
                        check(bool(vote["evidence"]), f"Evidence missing for vote {member}/{state}/{task}")
                        rules[f"{task}:{vote['rule']}"][str(vote["sign"])] += 1
                    targets.append(label["value"] if confidence >= weights["config"]["confidence_floor"] else None)
                if any(t is not None for t in targets):
                    used = True
                    if fold == "test":
                        by_test[case["graph_id"], state] = (member, targets)
            state_count[fold] += len(state_ids)
            actual[fold] += int(used)
            columns = {"train": "in_optimizer", "validation": "in_validation_selection", "test": "in_weak_test"}
            check(all(int(roster[column]) == int(used and f == fold) for f, column in columns.items()),
                  f"Actual training/validation/test role {member}")
    check(found == set(idx), "Missing State label objects")
    for fold, expected in audit["fold_members"].items():
        check(len(split_rows[fold]) == expected["scheduled"] and state_count[fold] == expected["states"] and
              actual[fold] == expected["actual_use"] == run["split"][fold]["labeled_graphs"], f"Fold summary {fold}")
        check(all(counts[fold][task, bucket] == n for task, values in expected["weak_counts"].items()
                  for bucket, n in values.items()), f"Label count {fold}")
    combined = sum(counts.values(), Counter())
    check(all(combined[task, bucket] == n for task, values in audit["totals"]["weak_counts"].items()
              for bucket, n in values.items()), "Aggregate P/F count")
    check({k: dict(v) for k, v in rules.items()} == audit["rule_hits"], "Rule count mismatch")

    predictions = load("Model/TestPredictions.json")
    check(len(predictions) == len(by_test), "Holdout prediction coverage")
    confusion = defaultdict(Counter)
    visited = set()
    for row in predictions:
        match = row["graph"], row["state"]
        check(match not in visited and by_test[match] == (row["case"], row["weak_targets"]), "Test prediction binding")
        visited.add(match)
        for task, target, prob in zip(("P", "F"), row["weak_targets"], row["scores"]):
            if target is None:
                continue
            pred = int(prob >= weights["thresholds"][task.lower()])
            confusion[task][{(1, 1): "tp", (0, 1): "fp", (1, 0): "fn", (0, 0): "tn"}[target, pred]] += 1
    for task, table in run["test"]["weak_agreement"].items():
        record = confusion[task]
        check(sum(record.values()) == table["observed"] and
              all(record[k] == table[k] for k in ("tp", "fp", "fn", "tn")), f"{task} weak confusion mismatch")

    examples = load("Cases/RuleExamples.json")["examples"]
    check({f"{q['task']}:{q['vote']['rule']}" for q in examples} == set(rules), "Rule examples incomplete")
    for example in examples:
        row = labels[example["member"], example["state"]]
        check(example["vote"] in row["labels"][example["task"]]["votes"] and
              members[example["member"]]["source_sha256"] == sha(read(example["source_path"])),
              "Example source or vote mismatch")
    pins = load("Evidence/TrainingSourceIdentity.json")["files"]
    for original, pin in pins.items():
        check(sha(read("Code/" + Path(original).name)) == pin["sha256"], "Training source drift")
    check(load("Evidence/ReserveSummary.json")["status"] == "reserved_source_only", "Reserve status mismatch")
    check(load("Evidence/ArchiveIdentity.json")["weights_sha256"] == weights["weights_sha256"],
          "Archive weight identity metadata mismatch")

    return {"files": len(paths), "candidates": len(cohort), "clone_groups": len(groups), "graphs": len(idx),
            "failed_or_limited": len(failure), "state_nodes": sum(state_count.values()),
            "rule_examples": len(examples), "weak_test_states": len(by_test),
            "weak_test_observed": {k: sum(v.values()) for k, v in confusion.items()}}


if __name__ == "__main__":
    print(json.dumps(verify(Path(__file__).resolve().parent), ensure_ascii=False, indent=2))
