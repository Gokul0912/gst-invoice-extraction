# Contributing

Start with Python 3.10+ and run `python -m unittest -v`. No GPU is needed for checker tests.

For a first contribution, try a synthetic invoice with a new header spelling or a rounding edge case. Include the smallest failing JSON, expected tax in paise or reason to withhold, and a regression test in test_checker.py. Explain any changes to accepted rows in your pull request.

Use invented data only. Keep customer invoices, identifiers, API keys and private model logs out of issues and commits. Attribute any external fixtures and verify permission to redistribute them.
