# comic-spread-matching

[繁體中文](README_zh.md)

A lightweight Python library for detecting comic double-page spreads using image edge matching and inferring chapter-level page pairing for RTL and LTR reading.

Requires Python 3.11+. Pillow is installed as a dependency. The library returns analysis results without changing or writing images.

Multi-frame files use the first frame. Pillow image objects use their currently selected frame.

## Install

Install a released version from PyPI in your virtual environment:

```sh
python -m pip install comic-spread-matching
```

For a source checkout, including before the first PyPI release, run `python -m pip install .` from the project directory.

## Check two pages

Replace these example paths with two images in reading order:

```python
from comic_spread_matching import match_spread

result = match_spread("page-01.jpg", "page-02.jpg", direction="rtl")
print(result.matched)
```

`True` means the detector found matching seam evidence. `False` means it found no qualifying match.

Use `"rtl"` for right-to-left reading or `"ltr"` for left-to-right. The default is `"rtl"`.

## Pair a chapter

Supply one chapter's images in reading order. The library leaves sorting and chapter boundaries to you.

```python
from comic_spread_matching import analyze_chapter

pages = ["page-01.jpg", "page-02.jpg", "page-03.jpg", "page-04.jpg"]
analysis = analyze_chapter(pages, direction="rtl")
pairing = analysis.get_pairing()
print([group.pages for group in pairing.groups])
```

Each group contains page indices starting at zero. These are reading pairs; not every group is a detected double-page illustration.

By default, the opening and body are analyzed separately. If neither yields a match, pairing starts with the first two pages.

If a chapter contains any wide or square image, its groups use `native` mode and leave layout to your application.

## More options

- [Python API reference](docs/api.md): pairing modes, input types, feature reuse, batch processing, and result fields.
- [Development](docs/development.md): editable installation, tests, typing, and benchmarks.

## License and attribution

Project-owned code uses the [MIT License](LICENSE).

RGB edge sampling and scoring are adapted from Mihon Desktop under [Apache-2.0](third_party/Apache-2.0.txt).

See [NOTICE](NOTICE) for the source revision and modifications.
