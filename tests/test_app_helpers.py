from pricewatch.textutil import md_escape


def test_markdown_escape_neutralises_links():
    assert md_escape("[clic](http://x)") == r"\[clic\]\(http://x\)"
    assert md_escape("**gras** 1.5") == r"\*\*gras\*\* 1\.5"
