# How one posting is read on Lambdajobs: a part for each prompt that reads postings, as jobsearchai/prompts.py (READING_PROMPTS) lists them; this line goes to no agent
<!-- prompts/add.md -->
On a Lambdajobs page
   (`lambdajobs.example/jobs/view/<number>/`), wait 6 seconds after it has loaded, then read it with one
   `get_page_text`.
<!-- prompts/reassess.md -->
On a Lambdajobs page
   (`lambdajobs.example/jobs/view/<number>/`), wait 6 seconds after it has loaded and read it with one
   `get_page_text`, both in one `browser_batch`.
<!-- prompts/phases/add-read.md -->
On a Lambdajobs page (`lambdajobs.example/jobs/view/<number>/`), wait 6 seconds after it has loaded, then read it with that one `get_page_text`.
<!-- prompts/phases/score-read.md -->
On a Lambdajobs page (`lambdajobs.example/jobs/view/<number>/`), wait 6 seconds after it has loaded, then read it with that one `get_page_text`, one posting in a `browser_batch`.
<!-- prompts/phases/score.md -->
On a Lambdajobs page (`lambdajobs.example/jobs/view/<number>/`), wait 6 seconds after it has
   loaded, then read it with that one `get_page_text`, one posting in a `browser_batch`.
