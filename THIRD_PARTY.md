# Code and ideas from others

## Code

These projects are under the MIT license. Its text is below.

| Project | Used in | Copyright |
|---|---|---|
| [ternary-counter](https://github.com/pdstn12/ternary-counter) | `train/ternary.py`, `train/model.py`, `train/make_tiny.py`: the learning method and parts of the code | Copyright (c) 2026 Bacem Ben Hamed |
| [llama.cpp](https://github.com/PrismML-Eng/llama.cpp), PrismML's version | `train/model.py`, `train/vision.py`: written again in Python after its source | Copyright (c) 2023-2026 The ggml authors |

> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

## Programs and models that are used but not included

- **[Ternary Bonsai 2 2B](https://huggingface.co/prism-ml/Ternary-Bonsai-2-2B-gguf)** by Prism ML, the base model. Apache 2.0,
  copyright 2026-present Prism ML, Inc. It is built from Qwen3.5-2B, copyright 2026 Alibaba Cloud, also Apache 2.0. If you share a
  trained model, keep both notices, say that it was changed, and add "Created using Bonsai by Prism ML", as they ask.
- **llama-server** by PrismML, downloaded from its releases.
- **agent-iphone** by minpeter (AGPL-3.0). A separate program that you install yourself. No code of it is in this project.
- The Python packages in `pyproject.toml`, each with its own license.

## Ideas

- **Skydive** by OpenAI: a fast model that watches the screen while a larger one plans.
- **[Freefall](https://github.com/walidboulanouar/freefall)** (MIT): an open project with the same goal. We studied it. No code of it is in this project.
- **ESign**: the layout of the installer page for a-Shell, with lists, segments and a bar at the bottom.
- **Liquid Glass** by Apple: the look of the web app. It is drawn with plain CSS here, nothing of Apple is included.
