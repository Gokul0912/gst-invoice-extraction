# Changelog

## Unreleased

Fixed

- A row with CGST and SGST is withheld when the headers print only IGST, and a row with IGST is withheld when they print only CGST or SGST (#3).

Changed

- One general tax message is now several specific ones. A wrong amount shows the expected and received figures and the difference when the tax type is clear (#4).

## 0.1.1

Fixed

- The checker could return double the correct tax when the full amount appeared in both CGST and SGST. These lines are now withheld unless the headers print a rate for each component.
- Amounts in parentheses were read as positive. They are now negative, and withheld.
- Contradictory CGST, SGST and IGST amounts are withheld.
- Tax is rounded to the nearest paisa instead of cut off.
- Oversized numbers and deeply nested JSON give a clear error. One rejected response no longer stops a whole extraction run.
- A malformed row is named in `issues` instead of returning an empty list.

Added

- Support for per-component rates such as 9% + 9%, for `Central Tax`, `State Tax`, `Integrated Tax` and combined rate-and-amount headers, and for amounts written with `Rs.`.
- `replay.py` runs the full checker on 25 saved synthetic photo responses.
- CI tests the installed wheel on Linux and Windows.

Changed

- HSN/SAC codes must be plain digits with no spaces inside.
- `vlm_server.ps1` takes the server, model and projector paths as parameters.
