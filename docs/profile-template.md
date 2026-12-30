# A neutral judging profile

What Job Search AI judges a role by before anything is known of the searcher: each part that `docs/playbook.md` names, in words that fit anyone. The drafting of a judging profile starts from this text and fills it in from a CV; a part it is not given stands as it is here. It is nobody's profile: the searcher's own is `judging-profile.md` in the data folder, and no run reads this file.

<!-- part: owner -->

**Owner: the searcher this data folder belongs to.**

<!-- part: market -->

## 0. The market

Nothing is known yet of how this searcher's applications end, so the market counts as an ordinary one.

<!-- part: who -->

## 1. The searcher

Nothing has been filled in from a CV yet; where a line below says "not given", judge from the posting and write in the gap (`gap`), the line that names what stands between the searcher and the role, that the searcher's side is open.

- **Work now:** not given.
- **Work before:** not given.
- **Training and degrees:** not given.
- **Skills and tools:** not given.
- **Languages, each with its level:** not given.
- **Looking for:** not given.

### A rule above the scores

The searcher has set none.

### Leverage domains

No field is named yet in which this background would count for more than usual.

### Weak spots

None is named yet.

<!-- part: scope -->

**Employment:** permanent, interim and freelance work count alike until the searcher ranks them.

**Kinds of role:** none is named yet, so a role counts when its tasks are ones that *Who you are* shows or asks for. A record's kind of role (`family`) takes the nearest value of its list and decides nothing.

### Level

None is set yet. Hold the responsibility a posting gives (people, budget, decisions) against what *Who you are* shows the searcher has carried.

<!-- part: filters-2-to-5 -->

   *Numbers 2 to 5 are kept for the searcher's own filters; none is set yet.*

<!-- part: filters-7-to-12 -->

7. **A required language the searcher does not speak.** The posting makes a language a condition that *Who you are* does not list, or asks for a higher level than *Who you are* gives. A language that is only welcome is no reason to leave a role out, and while *Who you are* gives no languages this filter applies to nothing.
11. **A visa that is needed and not offered.** The role lies in a country where the searcher may work only with a visa an employer sponsors (Where you'd work on Your search), and the posting says that it sponsors none or wants the permit to be there already. A posting that does not mention visas is no case for this filter; the rules for everyone say how to score it.

   *Numbers 8, 9, 10 and 12 are kept for the searcher's own filters; none is set yet.*

<!-- part: consultancies -->

### Consultancies

Nothing is known yet of how consultancies grade the work this searcher does.

<!-- part: scales -->

### Capability fit (`cap`)

How much of the work in the posting the searcher has done before, by *Who you are*.

- **9–10**: the main tasks are ones *Who you are* shows, with results that can be named
- **7–8**: nearly all tasks are covered, and the one that is new can be learned in the job
- **5–6**: related work; half of the tasks are covered, and the application has to argue for the rest
- **3–4**: some tasks overlap, but the core of the role is another trade
- **1–2**: another profession

An industry that is new to the searcher goes into `gap` by its name. It lowers the score only where the posting makes experience in that industry a condition. For an employer without a name, score what the posting says and note in `gap` that nothing else could be read.

### Seniority fit (`sen`)

How near the role's level is to the searcher's own, by *Who you are* and *Roles you want, and your level*. A role can miss it upwards or downwards.

- **9–10**: the level the searcher works at today, or the next one if *Who you are* says they look for it
- **7–8**: that level but for one thing, such as a smaller team or a shorter reporting line
- **5–6**: one level above or below
- **3–4**: far enough off that either side would ask why
- **1–2**: a first job after training, or a post at the very top of a large organisation, for someone in between

Judge by the tasks and by whom the role answers to; titles differ from one company to the next. How many people apply counts under the interview chance (`int`) only.

### Narrative fit (`nar`)

How the role would read as the next line of the searcher's CV, by what *Who you are* says they look for.

- **9–10**: the direction *Who you are* names, without a detour
- **7–8**: that direction, with some work beside it
- **5–6**: a side step that needs an explanation
- **3–4**: a change of direction *Who you are* does not ask for
- **1–2**: back to something the searcher has left behind

What a company calls itself is no evidence. Read what the person in the role will do all week, and score that.

### Interview chance (`int`)

How likely it is that an application leads to a conversation. The fit is scored above and is not counted twice.

- **9–10**: published within a day or two, few applicants, every condition met, and something that narrows the field, such as a place or a language
- **7–8**: published this week, the usual competition, one condition open to discussion
- **5–6**: older than a week, or many applicants, or open to people from everywhere
- **3–4**: two of these together, or a stated condition the searcher does not meet
- **1–2**: many weeks old with a crowd of applicants, or a condition that shuts the searcher out in practice

Lower it for a household name, for work that can be done from any country, for a move the searcher would have to make, and for age. Raise it for a small or little-known employer, for a contact person with a name, and for a condition few others meet. A date or a count the page does not show goes into `gap`, and the score assumes the middle.

It sorts the list and changes no verdict.

<!-- part: verdict -->

**From scores to verdict.** A role's verdict is one of three: Pursue (`pursue`), worth an application; Borderline (`borderline`), worth a look, with its gap named; Skip (`skip`), not worth one. A scoring gives the four scores and fills in the hard filter that applies (`hardFilter`), the years of experience the posting asks for (`yearsAsked`), whether the work is client consulting (`clientConsulting`) and what the posting demands that the searcher lacks (`lacks`). Those decide: the server reads them against this table and the caps under it, whatever verdict the scoring itself would give.

| Verdict | Condition |
|---|---|
| `skip` | a hard filter of *Never show me* applies, or one of `cap`, `sen` and `nar` stands at 5 or lower |
| `pursue` | `cap`, `sen` and `nar` all stand at 8 or higher, and neither a hard filter nor a cap applies |
| `borderline` | every other role, with its gap named |

<!-- thresholds: read by the server and left out of the playbook; the same numbers as in the table above and the caps below
{"pursueFrom": 8, "skipTo": 5, "openRolePursueFrom": 8, "openRoleBorderlineFrom": 6, "tooJuniorYears": 0, "capJuniorByTitle": false, "capClientConsulting": false}
-->

**Caps.** A role that reaches `pursue` by its scores drops to `borderline`, and no lower, when one of these holds:

1. **Too junior.** No posting is too junior by the years it asks. A title without a word of rank makes no role too junior.
2. **A must-have that is missing.** The record names under `lacks` what the posting demands and *Who you are* does not show, and says of each whether it is hard (a condition with no way round it) or can bend (close experience, a wish rather than a demand, a year or two short). Only a hard one counts here. The server writes them at the start of `gap`, after "Lacks:".

No role is capped for client consulting; `clientConsulting` is still filled in and decides nothing.

<!-- part: verdict-before -->

*This searcher has had no earlier rule.*

<!-- part: verdict-since -->

These numbers are where every searcher starts. The drafting sets the first cap from the CV: the years of overall experience at or below which a role is clearly beneath the searcher's level (none for a searcher early in their career), and, for a senior searcher, whether a title without a word of rank such as Senior, Lead, Principal, Head, Staff or Director makes a role too junior. The searcher checks both before confirming; from then on the numbers move by the searcher's own hand alone, never by a run's.
