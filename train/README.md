# Train the pilot

**There is no trained model yet.** Everything here was tested from start to end on a normal processor, with a tiny random model.
With the real model file, the download, the match check and tests of the untouched model were run. Training it was not, and
nothing has run on Kaggle.

## On Kaggle, from an iPhone

Open `skydive_pilot_kaggle.ipynb` in Kaggle and follow its first section. It needs a Kaggle account with a confirmed phone
number. The repo has to be public for this, because the notebook downloads it.

## What happens

| Stage | |
|---|---|
| `check` | is there a graphics card and enough space |
| `base` | downloads the public model and checks its hashes |
| `data` | draws invented phone and desktop pages in Chromium and writes down the right action for each |
| `match` | compares the training code with the real llama-server on the same screens. Stops if they differ |
| `before` | tests the untouched model |
| `learn` | the training. Saves its state, so a new session can go on |
| `export` | writes the model file and proves that every weight is still -1, 0 or +1 |
| `after`, `report` | tests the result and says plainly whether it is better than the untouched model |

Run one stage with `python -m train.run STAGE`. `python -m train.run --help` lists the options.

## How the weights stay ternary

There is no hidden copy with full precision. Each weight has a small counter. Every training step adds a vote for the direction
the weight should move. When enough votes point the same way, the weight moves one step: -1 to 0, or 0 to +1. The method is from
[ternary-counter](https://github.com/pdstn12/ternary-counter) by Bacem Ben Hamed.

The scales and all other values stay as they are. So the difference to the public model is small and exact: `pilot.skypatch`.

## The match check

A mistake in how the training code reads pictures would waste a whole session, so `match` tests this in three ways:

- the picture values must be nearly the same as the server's own (likeness 0.9 or more; a wrong picture gets about 0.2),
- the answers must be close,
- the same comparison with a wrong picture must come out worse.

## Two packings of the same weights

`PQ2_0` and `Q2_0` hold the same kind of weights. The notebook takes `PQ2_0` when it is offered, because it is faster on a processor.
Measured on 4 cores of a 2.3 GHz server, with random weights in the full 2B size:

| | reading | one step, 1024 picture tokens | one step, 256 picture tokens |
|---|---|---|---|
| `Q2_0` | 23 tokens/s | 79 s or more | about 13 s |
| `PQ2_0` | 111 tokens/s | about 34 s | about 7.5 s |

So 256 is the default. Small text is hard to read then, which matters on screens that do not send a list of their controls. With a
graphics card in the hub, 1024 can be the better choice. Use the same number in training (`IMAGE_TOKENS` in the notebook,
`--image-tokens` here) and in the hub (`SKYDIVE_IMAGE_TOKENS`).

## The untouched model on made-up screens

Small samples, so only large differences mean anything. Only steps that press or drag something were tested.

| | picture tokens | right |
|---|---|---|
| no list of controls | 256 | 4 of 30 |
| | 512 | 3 of 30 |
| | 1024 | 4 of 30 |
| no list, asked for a box in the model's own format | 256 | 4 of 30 |
| | 1024 | 9 of 30 |
| with a list of controls (other screens) | 256 | 20 of 40 |
| the same 40 screens, simple rules without a model | - | 13 of 40, asked in 26 |

Without a list it was almost never sure when it was wrong. With a list it was sure in 9 of its 20 wrong answers.

## The test screens

All of them are made up. Good numbers there do not prove that the pilot is good on real apps. Two of the page layouts are never
used in training, and the report shows them separately.

`make_tiny.py` writes the small random model for the tests. The sizes for `--big` come from public configuration files of models
with the same structure, so that speed can be measured without the real file.
