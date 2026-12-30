# How one posting is read on Sigmajobs: a part for each prompt that reads postings, as jobsearchai/prompts.py (READING_PROMPTS) lists them; this line goes to no agent
<!-- prompts/add.md -->
On a Sigmajobs posting (`sigmajobs.example`),
   where a posting is folded, open the part `Whole text` first, then read it with one `get_page_text`.
<!-- prompts/reassess.md -->
On a Sigmajobs posting (`sigmajobs.example`),
   where a posting is folded, open the part `Whole text` first and read it with one `get_page_text`, in
   one `browser_batch`.
<!-- prompts/phases/add-read.md -->
On a Sigmajobs posting (`sigmajobs.example`), where a posting is folded, open the part `Whole text` first, then read it with that one `get_page_text`.
<!-- prompts/phases/score-read.md -->
On a Sigmajobs posting (`sigmajobs.example`), where a posting is folded, open the part `Whole text` first, then read it with that one `get_page_text`, one posting in a `browser_batch`.
<!-- prompts/phases/score.md -->
On a Sigmajobs posting (`sigmajobs.example`), where a posting is folded, open the part
   `Whole text` first, then read it with that one `get_page_text`, one posting in a `browser_batch`.
