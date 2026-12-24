# About this build

This documentation was built on **2026-12-24 10:21 UTC** from commit 5bc2b96 on branch main, for **heed-feedback 0.0.1** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 5bc2b96171c2220c22803690e951ccd5a35531c5 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/heed           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/heed                                                                   |
| Run          | 51564225763                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 5bc2b96171c2220c22803690e951ccd5a35531c5 (in the history of the built commit) |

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
git checkout 5bc2b96171c2220c22803690e951ccd5a35531c5
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
