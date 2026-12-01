# Results provenance checklist

**The test:** a results file is finished when a second script — or you, six weeks
later, with the conversation gone — can **regenerate its headline number from the
file alone.** Not "understand roughly what was done." Regenerate.

Everything below exists because its absence makes a number non-reproducible. The
failure modes are described in
[trustworthy-comparison.md](trustworthy-comparison.md).

---

## The checklist

A results JSON must carry:

- [ ] **Seed, and which RNGs it was applied to.** Not a bare `"seed"` value —
      seeding only the standard-library RNG fixes an item-level split while
      weight init, dropout and dataloader shuffling draw unseeded, and the same
      script on the same data then returns a different score on each run.
      Record the list of libraries actually seeded, so an unseeded library
      cannot look like a seeded one.
- [ ] **Library versions** for anything whose behaviour affects the number
      (numpy, torch, scipy, the model library), plus the Python version.
- [ ] **Git SHA** of the code, and the script filename. A number produced by
      uncommitted code should say so.
- [ ] **The exact split member lists** — train, dev, test — or a hash of each.
      A *description* is not enough: two runs described with the same seed and
      the same ratio can produce test splits of equal size that share only part
      of their members.
- [ ] **The ground-truth unit count per split**, derived (e.g. `tp + fn`), as an
      independent fingerprint. It catches "same items, different label
      extraction", and a mismatch in it is often visible before anyone compares
      the member lists.
- [ ] **Every data-reduction decision**: length caps, item caps, subsetting,
      decimation, resampling, range bounds, minimum-size filters. A script that
      reads only the first part of each input and scores against annotations
      for the whole input makes a large share of the ground truth unreachable
      by construction — an engineering shortcut reported as an algorithmic
      result.
- [ ] **The preprocessing configuration used at evaluation**, stated explicitly
      and asserted identical to the training one. A single preprocessing
      setting that differs between training and inference can change the
      true-positive count severalfold.
- [ ] **The matching / scoring criterion** as structured fields, with operators
      — `match_threshold`, `fallback_threshold`, `match_op`, tie-breaking order
      — not as a sentence. And know that the sentence can be wrong: a file's
      prose can say `>` where the code evaluates `>=`.
- [ ] **How the operating point was chosen.** Which split the threshold was
      selected on, the full sweep that was searched, and whether the best value
      landed on the boundary of that range. If it was chosen on the reported
      set, name the key `test_set_oracle_best` so nobody quotes it as held-out.
- [ ] **Known leakage between splits**, if any, stated as a count. "N of M test
      items were in the other arm's training set" belongs beside the number, not
      in someone's memory.
- [ ] **The tuned parameters actually passed to each arm** — not the names of
      the functions, the values. Re-runs at library signature defaults are
      indistinguishable from tuned runs otherwise.
- [ ] **Every diagnostic that was computed**, including the unflattering ones. A
      pipeline that computes a low agreement figure and reports only a flattering
      figure for the same thing elsewhere has chosen; the choice is the problem.

## Two rules about the file itself

- [ ] **Never write a rerun into an existing output path.** Stamp it
      (`run_stamped()`). A rerun that overwrites the artifact a published figure
      was read from leaves the published number existing nowhere on disk. An
      artifact behind a published figure must be immutable.
- [ ] **Keep one results index** — one row per run: script, git SHA, date,
      dataset, `n_train`/`n_test`, ground-truth unit count, matching criterion,
      threshold-selection procedure, headline metrics. **A run not in the index
      does not exist.** Without one, two files can claim very different scores
      for the same model on the same data with nothing reconciling them.

## Assertions that cost nothing

Put these in the producing script and let them kill the run. Each one catches a
distinct bug:

- [ ] per-item counts sum to the reported aggregate
- [ ] `tp + fn` is constant across every point of a threshold sweep
- [ ] combined counts equal the sum of the per-class counts
- [ ] the evaluation preprocessing config equals the training config
- [ ] the number of distinct label values is far below the number of examples
      (a label column with one value per example is a continuous measurement)
- [ ] every configuration constant declared in the file is read somewhere in it

---

## In code

`matilde_plugin/engine/comparison.py` supplies the parts that can be collected
automatically:

```python
from matilde_plugin.engine.comparison import (
    set_all_seeds, provenance_block, run_stamped)

seed_info = set_all_seeds(42)          # returns what it actually seeded, + versions
...
out = run_stamped("results.json")      # results.20250101T000000Z.json
json.dump({
    "provenance": provenance_block(
        seed_info,                     # seed, seeded libs, library versions
        # ... and the parts only this script knows:
        test_items=test_items,
        n_gt_units=len(gt),
        matching_criterion=criterion.as_dict(),
        threshold_selected_on="dev",
        threshold_sweep=sweep,
        input_cap=None,
        preprocessing=preprocessing_config,
        train_items=train_items,
    ),
    "aggregate": metrics,
}, open(out, "w"), indent=2)
```

`provenance_block()` fills in the timestamp, script name, git SHA and Python
version, and merges the seed info. Everything else you must pass, because only
the calling script knows it — and the checklist above is the list of what to
pass.
