# Phase: Sigmajobs

*A source of the example add-on. You collect candidates here; you score none.*

## Your section: `addons/three-made-up-sites/rules/two-job-sites.md`

Search every term of the Search terms entry of your run context, in its order, one address each:
`https://www.sigmajobs.example/jobs/<term>/in-germany?age=<window>`, the term in lower case with a hyphen for every
space. The window is the value that the Search window entry of your run context gives, copied as it stands.

Read the cards of a page and nothing beside them. A term you did not reach goes into your result file under
`notReached`, with the reason as its `why`.
