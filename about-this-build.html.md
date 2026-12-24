# About this build

This documentation was built on **2026-12-24 10:27 UTC** from commit 83a8b17 on branch main, for **heed-feedback 0.0.1** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 83a8b17f63641a7506d6a278be5e3acb69966584 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/heed           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/heed                                                                   |
| Run          | 51565327312                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 83a8b17f63641a7506d6a278be5e3acb69966584 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #006d48                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

heed-feedback is not on PyPI.

## Reproduce

```bash
git clone https://github.com/i2mint/heed && cd heed
git checkout 83a8b17f63641a7506d6a278be5e3acb69966584
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
