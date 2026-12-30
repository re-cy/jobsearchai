# Phase: Lambdajobs

*A source of the example add-on. You collect candidates here; you score none.*

## Your section: `addons/three-made-up-sites/rules/lambdajobs.md`

Search each term of the Search terms entry of your run context in each place of its Locations entry, in that order, and
read as many pages a term as the entry says for the place. The address is
`https://www.lambdajobs.example/jobs/search/?keywords=<term>&townNo=<number>&postedWithin=<window>`, with the window as
the Search window entry gives it and the `fromHome` filter where the Locations entry names one.

Read a page with one `get_page_text`: each card gives a title, a company, a place and an age. A candidate's link is
`https://www.lambdajobs.example/jobs/view/<number>/`, with the number the card itself carries.

After each page append one line to `$JOBSEARCHAI_SCRATCH/queryhits-lambdajobs.jsonl`: `{"query", "row", "cards",
"candidates": ["<company> | <role>", ...]}`, `row` the place as the Locations entry names it before its colon.

If the site refuses you or asks for a login, name it in your result file and end; do not try again.
