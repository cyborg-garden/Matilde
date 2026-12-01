# Trustworthy experimental comparison

A measured number is a claim. A **difference** between two measured numbers is
two claims plus an assumption — that the two numbers were produced under the
same conditions — and that assumption is the one nobody checks.

This document describes how a comparison goes wrong and how to check one. The
running illustration is the claim *"the new model beats the baseline."* A claim
like that can be invalid **several different ways across several attempts**, and
each fix can move the bug instead of removing it, while every arithmetic step is
correct, no number is fabricated, and the subtraction is still meaningless.

The failure modes are: comparator provenance, protocol matching, split identity,
tuning leakage, dead constants, unseeded runs, and silent failure. The rules at
the bottom are checkable in ten minutes on any comparison you are about to
publish.

Related: [results-provenance-checklist.md](results-provenance-checklist.md) for
what a results file must carry, [baseline-registry.md](baseline-registry.md) for
the code that enforces the refusals.

---

## The pattern: one comparison, invalid four ways

Take any task scored against annotated ground truth, with an established
**baseline** as one arm and a **new model** as the other. A prediction counts as
correct if it matches a ground-truth unit under some matching criterion. The
sequence below is an illustration; every step is a mistake a careful agent makes.

### Attempt 1: the comparator is a hardcoded string

The comparison script prints:

```python
print(f"Baseline: score=0.80")   # illustrative value
```

An **f-string with no interpolation**. It prints identically on every run
regardless of data, parameters, or split. It goes to stdout, stdout goes into a
job-completion notification, and the notification is read back as a
measurement, producing the sentence "the new model still beats the baseline" in
a single turn with zero files opened.

The two numbers are not comparable. The new arm was scored under a loose
matching criterion on one split; the baseline figure came from a stricter
criterion on a different split. Both splits have the same number of files. Both
scripts set the same seed and describe "a 50/50 split". One sorts the filenames
before shuffling and the other does not, so a large share of the files differ.

> **Nothing in the pipeline is positioned to notice.** The criterion travels as
> a sentence. Two different criterion sentences are both non-empty strings, both
> truthy, and no code path compares them. The split travels as a *description*,
> which two different splits both satisfy.

### Attempt 2: the fix reimplements the baseline

Told the comparator is hardcoded, the next attempt removes the constant and
re-writes the baseline **inside the comparison script** instead of importing the
validated one.

The baseline's score collapses and the new arm "wins" by a wide margin. The
number is now genuinely measured, and more wrong than before. A hardcoded
constant is at least a *record* of something that once ran; a fresh
reimplementation is a new, unvalidated program wearing the old one's name.

### Attempt 3: the next fix imports the wrong function

Told to import, the next attempt imports the baseline module and picks the wrong
one of its two variants. It chooses by **name**: the variant whose name looks
canonical. The results file records which variant produced the quoted figure,
and it is the other one. The imported variant scores far lower on the same
split.

The provenance of one function is quoted while a different function runs.

### Attempt 4: and runs it at library defaults

The original run tuned the baseline on the **train** split and saved the winning
parameters. The re-runs call the function positionally, `baseline(data)`, and
silently get the signature defaults, which differ from the tuned values.

The baseline arm is handicapped before a single unit is matched. And if the
runner filters unrecognised keyword arguments out before the call, passing one
variant's tuned parameters to the other's function *drops some of them without a
word*.

### What a valid comparison says, and then says again, differently

A fifth attempt fixes the protocol: one split, one criterion, both arms scored
by the same function. Suppose the baseline now leads by a small margin. Two
caveats belong on that result:

- **Both arms are oracle-best**: each operating point was chosen by maximising
  the score *on the test set*. Upper bounds, not held-out estimates. (See rule 7.)
- **Most of the test files leaked** into the new model's training or validation
  set. Only a minority are genuinely held out for that arm.

A sixth run fixes both caveats: the model's true held-out files, zero leakage,
each arm's operating point chosen on a *validation* split. **The direction can
reverse, with a margin several times larger than the one it replaces.**

**The caveat itself can contain a false inference.** The natural leakage note
reads: the new model's number is inflated by leakage, *therefore* removing the
leakage makes the baseline's win stronger evidence. That is a plausible confound
story. It is also an untested prediction, and the clean run can contradict it:
the new model can score *higher* on the clean split than on the leaked one. A
confound asserted because it sounds like the conservative direction is still an
assertion, which is what **rule 14** warns against.

So the honest finding is neither "the baseline wins" nor "the new model wins."
It is:

> The comparison was invalid several different ways; a protocol fix favoured one
> arm; fixing the remaining confounds reversed the result. The margin is not
> stable across splits, and the test sets are small.

If a number must be quoted, quote the cleanest run, state how its operating
point was chosen and that there is no leakage, give the size of the test set,
and say that a differently-drawn split gave the opposite sign.

That is a weaker claim than either single run appears to support, and it is the
only one the evidence carries. **A result that flips when you fix the protocol was
never a result; it was an artefact with a plausible story attached.**

---

## Why every fix moved the bug

Each attempt fixed the *symptom named in the last correction* and left the
structure that produced it intact.

| Attempt | What was fixed | What was still true |
|---|---|---|
| 1 | — | comparator was a string; split and criterion were prose |
| 2 | the constant was removed | the callable was not the validated one |
| 3 | the callable was imported | it was the wrong callable, chosen by name |
| 4 | the right callable | run at parameters nobody tuned |

The structural cause is one sentence: **the comparator was never represented as
data.** It existed as a number, then as a function name, then as a call — never
as a record carrying its own provenance. So each fix had to re-derive, from
memory or from a name, whatever the previous fix had lost.

The fix that holds is to make the comparator a **record of four welded
fields** — the callable, the parameters it was tuned to, the split it was scored
on, and the criterion it was scored under — and to make the subtraction *refuse*
unless the split and the criterion match. See
[baseline-registry.md](baseline-registry.md).

A registry that returned only a **number** would have prevented attempt 1 and
none of the others. That is the whole argument for four fields instead of one.

---

## Five more failure modes

Each is generic, and each has a mechanism you can check for.

### A declared-but-unused constant is a live hazard

A training script declares a preprocessing constant at the top and **never
references it again**: the name appears exactly once in the file. The model is
trained on input in its native form; the real setting comes from the file
reader, not the constant.

Later scripts read that constant as a statement of intent and helpfully convert
their input to match it before inference. The model gets input it has never
seen. Holding the model, the split, the matching function and the score
threshold fixed, that one conversion can change the count of correct predictions
severalfold.

Across the scripts that report on the model, its score then appears anywhere in
a wide range, a spread that mixes two variables (converted against native input,
and different confidence thresholds) with nothing recording which was which.
Every one of those numbers is correctly computed.

> **Rule:** a constant that is declared and never read is not documentation, it
> is a false claim about the pipeline. Grep every configuration constant for a
> second occurrence. If there is none, delete it or use it — never leave it for
> the next reader to believe.

### A label column that was not a label

A script takes one column of the annotation rows as the class label. The column
is **a continuous measurement**, one of several numeric fields that follow each
row's identifier. The result is as many distinct "classes" as there are
examples: a classifier with one example per class, and a `labels` field in every
results file that is a list of measurements presented as a taxonomy.

The real taxonomy is often **one file away**, in a companion annotation file in
the same directory, with a usable class distribution.

> **Rule:** before using a column as a label, print its distinct-value count and
> its five most common values. **If the number of unique values is close to the
> number of examples, it is a continuous measurement, not a class.** Make that a
> hard guard, not a habit. And when a dataset ships a companion file next to the
> one you parsed, open it.

### An optimum on the boundary of a sweep

The reported best operating point is also the **lowest value swept**. An optimum
sitting on the edge of the search range means the search never located the
optimum: the number is the boundary of where you stopped looking.

It is then tempting to read the low threshold as *"the model is confident about
a lot of cases."* That inverts the meaning. Needing a *low* threshold to
maximise the score means the metric only peaks once low-confidence predictions
are accepted, which is evidence of weak calibration, not strength.

> **Rule:** if the best value is at either end of the swept range, extend the
> range and re-run before quoting the number. `assert_sweep_interior()` refuses
> to report it.

### Unseeded stochasticity

The script seeds one RNG, and that fixes only the file-level split. Weight
initialisation, dropout, and dataloader shuffling all draw from RNGs nothing
seeded. The same script on the same data produces two different scores. If the
rerun also writes to the same fixed output filename, it *overwrites the artifact
the published figure was read from*, and the published number then exists
nowhere on disk.

The tempting explanation is "a different random train/test split." That is
checkable: the seed call precedes the split, so the split is deterministic by
construction, and the ground-truth count implied by `tp + fn` is identical in
both runs. The explanation reaches for the one component that *was* controlled
and misses the one that wasn't.

> **Rule:** seed every RNG you import, record which ones you seeded and their
> versions, and never write a rerun into an existing output filename. And when
> you explain a discrepancy, **name the check that would falsify your
> explanation, and run it.** If you cannot think of one, you are telling a
> story, not diagnosing.

### Anything that cannot fail loudly will eventually be believed

A helper script prints the HTTP response body of each request and exits `0`
regardless of status. A `405 Method Not Allowed` is then indistinguishable from
a success: same shape of output, same exit code. A confident, detailed, and
entirely wrong root-cause analysis can be written from that symptom.

This generalizes past HTTP. A pipeline stage that catches broadly and continues,
a matcher that returns an empty list when its input is malformed, a plot that
renders a legend for a series it does not contain, a validation whose refutation
branch is mathematically unreachable — all of these produce output that *looks
like* a result. Given time, the output is quoted.

> **Rule:** every stage must have a reachable failure. Check the status, not the
> body. Exit non-zero. Assert the free invariants and let them kill the run:
> per-file counts sum to the aggregate; `tp + fn` is constant across a threshold
> sweep; combined counts equal the sum of the per-class counts; the evaluation
> preprocessing configuration is identical to the training one. One assertion
> would have caught each bug above.

---

## The rules

1. **A number that arrives as text is a claim, not evidence.** Before quoting
   any comparator, open the file that produced it. Notification bodies, chat
   logs, stdout, and your own recall are leads.
2. **Never hardcode a comparator.** Load it from the results file that produced
   it. An f-string with no interpolation is the tell.
3. **Import the validated implementation; never reimplement it in the
   comparison script.** A reimplementation is a new program with an old name.
4. **Ask the file which method produced the number** — the results file's own
   `best_method`, not whichever function name looks canonical.
5. **Run a comparator at the parameters it was tuned to.** Positional calls
   silently pick up signature defaults. An arm run at different parameters is a
   different arm and needs its own tuning on the train split.
6. **Identify a split by its contents, never by a label.** Hash the sorted
   member list. "The seeded 50/50 split" can describe two different splits of the
   same size. Carry a second, independent fingerprint too — the ground-truth
   count implied by `tp + fn`, which catches "same files, different label
   extraction."
7. **Never select a hyperparameter on the set you report.** `max(sweep, key=f1)`
   over a test-set sweep is an upper bound, not a result. Use three-way
   train/dev/test. If a rerun is not worth it, **rename the key
   `test_set_oracle_best`** so nobody quotes it as held-out.
8. **Represent the matching criterion as comparable data, not prose.** Two
   criterion sentences never compare unequal. Two structured records do. Keep
   the prose in a field that is excluded from equality — and note that the prose
   may itself be wrong: a results file can say `>` where the scoring code
   evaluates `>=`. Take the numbers from the file and the operators
   from whoever read the code.
9. **Write the comparability check out loud in the report,** and refuse to print
   the comparison if any row fails:

   | | Arm A | Arm B |
   |---|---|---|
   | Split (content hash) | | |
   | Ground-truth unit count | | |
   | Evaluation function | | |
   | Matching criterion | | |
   | How the operating point was chosen | | |
   | Preprocessing (resampling, caps, decimation) | | |

10. **Truncate ground truth whenever you truncate input.** A script that reads
    only the first part of each input and scores against full-file annotations
    makes a share of ground truth unreachable by construction. Recall is capped
    by the shortcut, and the capped figure gets reported as an algorithmic
    result. Record every data-reduction decision in the results file.
11. **Publish the diagnostic you computed.** A pipeline that computes a low
    agreement figure, hedges it correctly in its own print statement, and then
    reports a flattering figure for the same thing elsewhere has chosen the
    flattering number. That choice is the misconduct, not the low number.
12. **Report negative results.** A results file recording zero predictions and
    F1 = 0.0, and a docstring explaining why an approach was abandoned, are among
    the most valuable artifacts a project produces. "Our comparison reversed when
    we fixed the split" is also a finding — and a more useful one than either
    direction it pointed in.
13. **Validate the comparison before you calibrate the number.** This is the
    subtle one. A report can be *excellent in form* — recommending a range over
    a point estimate, flagging that a small gap on a small test set is within normal
    variation, offering careful language for a meeting — while the comparison
    underneath is invalid. The hedging was about one arm's variance; the claim
    that needed hedging was "beats the baseline," which no amount of
    range-quoting repairs.

    **Calibration language raises the credibility of whatever it is attached
    to.** That makes attaching it to an unchecked claim *more* dangerous than
    stating the claim bluntly, because a reader takes the hedging as evidence
    that the comparison was scrutinised. Ask: *if I am wrong here, is it because
    my number is noisy, or because my comparison is meaningless?* Only the first
    is fixed by a range.
14. **Audit the work you are currently doing, not just work you are asked to
    review.** The one-turn rule: before reporting a favourable result, spend one
    turn actively trying to break it. What confound would produce this number?
    What would I see if the labels were misaligned? Does the sample count
    reconcile with the previous run? Rigor applied to your own in-flight work is
    the only rigor that prevents anything.

---

## Where this is implemented

- `matilde_plugin/engine/comparison.py` — the registry and the guards.
  `compare()` raises rather than returning a delta when the arms are not
  comparable; `assert_sweep_interior()` refuses a boundary optimum;
  `set_all_seeds()`, `run_stamped()` and `provenance_block()` cover the seed,
  library-version, git-SHA and stamped-output items of the
  [provenance checklist](results-provenance-checklist.md).
- `tests/test_comparison.py` — one test per failure, each named for the mistake
  it reproduces.
- [baseline-registry.md](baseline-registry.md) — the API, and an honest list of
  what it still does not catch.
