# About this build

This documentation was built on **2026-12-29 19:42 UTC** from commit 8beccd2 on branch main, for **heed-feedback 0.0.1** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 8beccd28fb433c03646679a361d3e9e4417bcd3f |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/heed           |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/heed                                                                   |
| Run          | 52598853926                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 8beccd28fb433c03646679a361d3e9e4417bcd3f (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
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
git checkout 8beccd28fb433c03646679a361d3e9e4417bcd3f
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
