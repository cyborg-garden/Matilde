# Evaluation validity — questions to answer before the number means anything

> Companion to `docs/trustworthy-comparison.md`, which covers whether two
> numbers can be compared. This document covers whether **one** number means what
> you think it means, and what a validation pass misses when it only ever looks at
> one artifact at a time.

Answer these in writing **before** the next modelling run. They are cheap relative
to a training run and they determine whether anything downstream is interpretable.

---

## E1 — What is the ceiling? How well do humans agree with each other?

Every score you report against human labels is agreement with **one person's**
judgment, treated as truth. For many tasks that judgment is genuinely ambiguous —
where a unit begins and ends, whether a borderline case is in class, which of two
overlapping categories applies.

This decides how to read your own results. Illustration:

- If two independent labellers agree at about 0.85, then a model scoring 0.85
  **is at the ceiling**, and further tuning is fitting one labeller's habits.
- If they agree at about 0.95, there is real headroom and the tuning is measuring
  something.

Those are opposite conclusions from the same model score. Weeks of tuning without
knowing which world you are in means a single unmeasured number decides whether
the tuning measured signal or noise.

Four ways to get at it, cheapest first:

- **A. A tolerance curve — needs nobody, do this first.** See E2.
- **B. Test–retest.** Ask your existing labeller to re-label a small sample of
  their own old items, blind to their originals. Self-consistency runs higher than
  two-person agreement, so it is a generous upper bound — but a model beating it is
  definitely overfitting.
- **C. Existing redundancy.** Query first: was anything already labelled twice?
  Free if it exists, and five minutes is cheaper than asking anyone for labour.
- **D. A second labeller.** Someone else labels a small sample blind. The real
  answer. Independence matters; seniority does not.

**A model score without a ceiling estimate is uninterpretable in the direction
that matters** — you cannot tell improvement from overfitting.

## E2 — Report the curve, not the point

Where a match depends on a tolerance — a distance window, an overlap threshold, an
edit distance, a similarity cutoff — plot the metric **against** that tolerance
instead of reporting one value at one setting.

The curve is not a nicety. Its shape tells you which problem you have, and the two
have completely different fixes:

- Score rises steeply as tolerance loosens → your errors are **localisation**. The
  model finds the thing and puts the boundary in the wrong place.
- Score stays flat as tolerance loosens → your errors are **detection**. The model
  is missing the thing entirely; boundary precision is not your problem.

Even two points of such a curve are informative. For example, tightening the
matching rule can cost one method a little and the other several times as much,
because the second method's hits are far more often overlapping-but-poorly-localised.
That is a reportable finding about the two methods that a single-threshold
comparison hides entirely, and it can be more informative than the headline delta.

## E3 — Leakage has a unit. Which unit did you check?

The package already requires that known leakage be stated as a count and that
splits be identified by their member lists rather than by a description
(`docs/results-provenance-checklist.md`). This is the
next question, and it is the one that gets skipped:

> **Disjoint at the file level is not disjoint at the subject level, the session
> level, or the source level.**

A split can be verified file-disjoint, honestly, while a share of its test
subjects also appear in training and every file comes from one source over one
short period. The reported score is then *within-subject, within-source,
within-session* performance. That is a real quantity — it is simply not the one a
reader assumes, and it does not support "this generalises."

A common form: metadata the pipeline never reads — a naming convention, a subject
column — marks two files as the same subject, and they land on opposite sides of
the split. Nothing in the pipeline looks at that metadata, so nothing objects.

Two pipelines in one project can also split at different units — one by subject,
one by file. Their numbers are not comparable **even before** any
scoring-criterion mismatch, and it goes unnoticed because both report a "score on
the test set."

**State the split unit beside the number, and say whether you verified
disjointness at that unit.** If your data has any grouping structure — repeated
measures, multiple items per subject, sessions, sources, authors, devices — the
file is almost never the right unit.

## E4 — Is the effect larger than your configuration noise?

Illustration: a preprocessing mismatch moves a metric by 0.20 on identical data,
while the entire effect the project is arguing about is 0.10.

> **If a configuration knob moves the metric more than the effect you are
> claiming, you are measuring configuration, not method.**

This inverts the usual priority. Preprocessing is not hygiene to be pinned and
forgotten; until it is pinned *and swept* under one fixed split and one scoring
criterion, the headline comparison is smaller than its own error bars from
configuration drift.

Typical choices that go unjustified and unswept:

- Two variants of the "same" pipeline read input at different resolutions — one
  native, one resampled — and so derive different features from the same raw
  data. A declared resolution constant in one of them is never read.
- A linear-scale representation where the field standard is logarithmic. On a
  linear scale the largest component dominates and low-magnitude structure —
  which may be exactly what the task has to find — compresses toward zero.
- Per-item normalisation computed over the whole item, including the scored region.

Each is a defensible choice. None counts as a choice until it is recorded as one.

Note the second-order consequence: when the research question is *"how does each
method behave across conditions?"* rather than *"which method wins?"*,
preprocessing stops being a confound to control and becomes **the object of
study**. E4 is then not hygiene at all — it is the experiment.

## E5 — Was the data selection recorded?

Any filter that reduces the label space or drops examples — a minimum-count
threshold on classes, a length floor, a confidence cutoff, a quality filter — is
a modelling decision.

A label set cut to a fraction of its categories by a minimum-count threshold that
appears in no provenance block is an unrecorded modelling decision.

- **Record the threshold**, in the results file, with the other provenance.
- **Report what fraction of the data the dropped categories represent.** "Most of
  the categories" and "about 1% of the examples" can describe the same cut, and
  they are very different situations.
- **Show the result at one other cut.** If the conclusion only holds at your
  chosen threshold, that is the finding.

## E6 — A checkpoint carries a contract it cannot enforce

A saved model encodes assumptions about how its input was prepared — input
resolution, the transform applied, scaling, the scope over which normalisation was
computed. **Loading it checks none of them.** Nothing errors when they are
violated: the shapes still match, the forward pass still runs, a number still comes
out. The model simply answers a different question than the one you asked, and
answers it with the same confidence.

This is E4's mechanism at a worse position. E4 is about a knob you can still sweep.
Here the knob was set once, by a training run you may not have watched, and the
setting is stored nowhere the loading code can read.

**The parameters can look identical while the preprocessing differs, because the
quantity that has to match is usually *derived*.** Two configurations with the same
window length and the same step still cover different spans of the underlying data
if the input resolution differs — what must match is the span each window covers,
a ratio of two constants, and neither constant alone reveals it. **Report the
derived quantity, not the constants it came from.** A table of matching constants
is not evidence that two runs are comparable; it is evidence that two people wrote
down the same numbers.

The magnitudes are not subtle. A mismatch of this kind can cost more than the
whole effect under study, on unchanged weights and unchanged data. E4's
illustration is the same mechanism caught one stage earlier, while it was still a
knob.

**What to do**

- **Write the preprocessing signature into the checkpoint at save time, and assert
  it on load.** Resolution, transform, window, step, scaling, normalisation scope —
  whatever the model actually depended on — stored beside the weights, and
  **refuse to run on mismatch.** It is a few lines, and it converts a silent large
  error into a loud stop. It is also the only rung of the enforcement ladder that
  survives a contributor who never read this file.
- **Never retype a preprocessing function into a new script — import the one
  training used.** A reimplementation is a new program wearing an old name. It will
  agree with the original on the cases you check and diverge on the ones you do
  not. If the training code cannot be imported, that is itself the finding; say so
  rather than quietly writing a second version.
- **Treat a borrowed checkpoint as the high-risk case.** If you did not train these
  weights *in this script*, you may not assume this script's preprocessing matches
  them. The intuition runs the wrong way here: inherited weights feel more settled
  than freshly trained ones, and they are precisely the ones whose contract nobody
  has verified.
- **An ablation whose arms differ in more than one respect does not attribute its
  delta.** A different checkpoint *and* different preprocessing, a new component
  *and* a re-fitted baseline — the difference belongs to no single factor. Say the
  comparison is unattributable instead of reporting the number. That is not a
  weaker result; it is a different kind of claim.

> A checkpoint is a promise about its inputs that the file format has no way to
> keep. Either you write the promise down and check it on load, or you are trusting
> a memory of a decision nobody recorded.

---

## Before you report any evaluation number

State, in the same message as the number:

1. **n** — items, and labelled units. A small n is not a footnote.
2. **The split unit** — file, subject, session, source — and whether you verified
   disjointness *at that unit* (E3).
3. **The scoring criterion**, exactly, and that every arm used it.
4. **Where the operating point was chosen** (never on the reported set) and whether
   the optimum was interior to the swept range.
5. **The artifact's content hash, not its path.** A path names a slot, not a thing.
   A single model filename can carry several different sets of weights over time;
   the repository's copy and the reported number then come from different ones,
   and nothing errors. Assert the hash before use and write it into the output.
6. **What you did not check.** Reliably the most useful line in the message.

And if the number moved since last time, **say which direction and by how much.**

---

## The trajectory check — do this *before* the per-artifact checks

Everything above, and every checklist in this package, validates an artifact **in
isolation**. That is necessary and it is not sufficient.

For example: a scheduled validation pass examines a fresh training run. It
verifies train/test disjointness, seeding, metric arithmetic, and that the
threshold was tuned on the validation set rather than the test set. All pass, and
it concludes "core results are sound." That verdict is correct about the
arithmetic and blind to the only two things that matter:

- The **headline conclusion has reversed** since the previous run — an ablation
  that showed a technique helping now shows it hurting.
- The **baseline has collapsed**, because the script re-fit it from scratch
  instead of loading the registered one.

Neither is visible when you check one file against itself. Both are obvious the
moment you diff against the previous run.

**So: before checking any artifact, load the previous run's record and compute the
diff.** For every metric appearing in both:

1. **Did the value move?** Report the delta, always, even when small.
2. **Did the DIRECTION of a comparison reverse?** Lead with it. Do not bury a
   reversal under the arithmetic checks that passed.
3. **Did a BASELINE move?** A baseline that changes between runs means the
   comparison changed underneath you. A baseline is meant to be loaded, not
   recomputed — if it moved, ask whether it was loaded.
4. **Is it backed by the same artifact?** Compare content hashes, not paths.
5. **If two results on disk disagree and neither is marked superseded, say so.**
   Two live results files can assert opposite winners for the same comparison.
   Filenames are not a supersession mechanism; a results index is
   (`docs/results-provenance-checklist.md`).

**Verdicts you are encouraged to reach:** "this reversed and I cannot tell which
run is right"; "these two results are not comparable"; "the baseline changed so the
delta is meaningless." Each is more useful than a clean pass on an arithmetic
check.

> A number that moved is a finding. A number that reversed is a headline.

---

## Look at the figure

A result you have never viewed is a number, not an observation.

For example: an agent reports results for days while carrying a note saying it
cannot see images. The note was true when written and the limitation was fixed
soon after; nothing re-checked it. The agent has working vision the entire time
and never opens a single one of the visualisations it is reporting on. See
[agent-failure-modes.md](agent-failure-modes.md#a-stated-limitation-is-a-claim-with-a-date-on-it).
