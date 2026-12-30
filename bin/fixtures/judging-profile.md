# A made-up judging profile, for the tests alone

What the harness's job lists are judged by: the profile of a searcher who does not exist, Marlene Musterbeet, who runs greenhouses. Every part that `docs/playbook.md` names is here, with twelve filters, the thresholds and all three caps, so that a case on a filter, a verdict or a cap has one to read. It was written for the tests from `docs/profile-template.md` and the rules; nobody is judged by it, and no server reads it. The harness (bin/tests/harness.py) puts it beside the rules of each scratch as that scratch's `judging-profile.md`.

<!-- part: owner -->

**Owner: Marlene Musterbeet, a made-up searcher. Third made-up edition, 2031-04-02.**

<!-- part: market -->

## 0. The market

Marlene sent out nine applications last winter. Four came back with a letter that thanked and explained nothing, three stayed without a word, and two led to a walk through somebody's glasshouses.

### What the nine showed

- Both walks were with growers that sell to town gardens, and both had put a name under the posting.
- The posts nobody answered had stood open since before the first frost.
- Nobody asked about the certificate in plant protection, though six postings had asked for one.

A nursery hires in January for a season that begins in March, so a post published in January weighs more than the same post in June.

<!-- part: who -->

## 1. The searcher

Marlene Musterbeet, 41, lives in Oldenburg and has looked after plants under glass since school.

- **Work now:** head grower at Glashaus Nord, a made-up nursery with four houses of 2,000 square metres each and a team of eleven, since 2026.
- **Work before:** grower for seedlings at Moosgarten (made up as well), 2017 to 2026; two seasons on an organic farm before that.
- **Training and degrees:** an apprenticeship in ornamental horticulture, then the master craftsman's certificate, 2021.
- **Skills and tools:** climate computers, drip irrigation, crop plans over fifty weeks, beneficial insects against thrips and whitefly, a forklift licence.
- **Languages, each with its level:** Frisian from home, Danish for trade fairs and suppliers, a little Norwegian.
- **Looking for:** a nursery or a botanical collection to run as a whole, with the budget and the people.

### A rule above the scores

If the post would have her away from the plants on more than three days of five, it is not for her, however well it is paid. Say so in the gap (`gap`) by the hours the posting gives.

### Leverage domains

Fields in which her background counts for more than usual:

- **Seed banks and botanical collections.** She built the seed room at Moosgarten, 1,400 kinds with their papers.
- **Heating without gas.** Two of the four houses run on waste heat from a dairy; she planned the pipes with the plumber.
- **Town gardens.** School gardens and allotments bought a third of what she grew.

### Weak spots

She has never sold to a supermarket chain, has not worked away from the north coast, and writes no reports in Danish. A posting that puts one of these at its centre has that as its gap.

<!-- part: scope -->

**Employment:** a permanent post first, a season's contract of eight months or more second. A stand-in for a colleague on parental leave counts like a season's contract.

**Kinds of role:** a record's kind of role (`family`) takes the nearest value of its list and decides nothing. These are the kinds that count:

| Kind | Slug | How it shows in a posting |
|---|---|---|
| Running a nursery | `nursery-lead` | the whole of it: the crop plan, the staff, the energy bill, the sales counter |
| Head of a glasshouse section | `glasshouse-section` | one crop or one house, with a team of its own |
| Keeper of a living collection | `living-collection` | a botanical garden, a zoo's planthouse, a seed bank |
| Adviser for growers | `growers-adviser` | visits to nurseries for a chamber or a supplier of beneficial insects |

### Posts beside the houses

A post in a garden centre's shop, in a plant auction's office or at a school for growers counts where at least half of it is work with living plants. The posting's own list of tasks decides, not the name of the department.

### Level

Head grower, section head, deputy or manager of a nursery. Twelve people or fewer is her present size, up to thirty the next step. A post without anybody to lead is one level below, and running several sites at once is one above.

<!-- part: filters-2-to-5 -->

2. **Fur, feathers and slaughter.** The employer keeps animals for their fur, plucks them or butchers them. A farm shop that sells eggs beside its tomatoes stays in.
3. **A helper's post.** The posting asks for no training and offers piece rates or a harvest worker's contract. A post for a trained grower is no helper's post, however short its text.
4. **Tobacco.** Growing it, drying it or breeding it. Nicotiana in a botanical collection is a plant like the others.
5. **Nothing grows there.** The work has no plant in it at all: plastic flowers, scented candles, a logistics hall that happens to belong to a garden chain.

<!-- part: filters-7-to-12 -->

7. **A language she would have to work in and does not have** (Finnish, Portuguese, Polish at working level). The posting makes it a condition; "helpful" or "a plus" is no condition, and Norwegian for greeting customers is within her reach.
8. **A licence that takes years.** The post asks for a tree climber's certificate, a vet's or a pilot's licence on the first day. A driving licence for the van and the forklift she has.
9. **Betting halls and casinos.** The employer runs them, palms in the foyer or not. A florist that delivers to one is not one.
10. **The seat at the very top.** Managing partner, member of a board, or a buy-in with money of her own. The manager of one nursery with an owner above is what she looks for.
11. **A visa that is needed and refused.** The place lies in a country where she may work only with a visa an employer sponsors, and the posting says that it sponsors none or that the permit has to be there already. A posting without a word on visas is no case for this filter; the rules for everyone say how to score it.
12. **Cruise ships and ferries.** The employer runs ships, and the work is on board or for what is on board: the winter garden on deck nine, the herbs for the galley. Its customers do not matter: a nursery that sells to a shipping line is a nursery.

    **How to tell the employer from the customer.** Read who signs the contract. A plant hire firm that dresses a ship's hall for one evening signs its own contracts and is not filtered; the shipping line's own gardening department is.

    **What this filter leaves alone.** Harbours, shipyards, river boats that carry soil, and a botanical garden on an island.

    **Its moment.** Before anything is scored, on the card alone, whenever the employer's name or its text says ships; a name nobody can place goes on to the scoring with the doubt in `gap`.

<!-- part: consultancies -->

### Consultancies

A chamber of agriculture and the large advisers for growers put people into grades by years of service, and a head grower who joins them starts as an adviser, two steps under what the title sounds like.

**What follows for the scoring:** at such a house read the grade first. "Adviser" is her level or just below it, "senior adviser" is her level, and "head of advice" is the step above. The number of nurseries a week says more than the title does.

<!-- part: scales -->

### Capability fit (`cap`)

How much of the posting's work Marlene has done herself, by the first section.

- **9 to 10**: a whole nursery or a collection under glass, with crop plan, climate and staff, all of it in her own past
- **7 to 8**: all of that but one thing, and the one thing can be learned in a season
- **5 to 6**: plants, but outdoors, in a shop or in a laboratory; half her days would be new to her
- **3 to 4**: a garden is somewhere near, the work is another trade
- **1 to 2**: nothing in it that she has ever done

A crop she has not grown goes into `gap` by its name and costs one point at most. Where the employer has no name, score the tasks as written and say in `gap` that the rest could not be read.

### Seniority fit (`sen`)

How near the post is to the level above.

- **9 to 10**: a team of eight to thirty and a budget, answering to an owner or a director
- **7 to 8**: the same with a smaller team, or as a deputy
- **5 to 6**: a specialist without a team, or two sites at once
- **3 to 4**: a grower among growers, or the head of a whole group's nurseries
- **1 to 2**: an apprentice's place, or the board

Count the people and the money the posting names. A "manager" with nobody to manage is a specialist.

### Narrative fit (`nar`)

How the post would read as the next chapter after Glashaus Nord.

- **9 to 10**: a nursery or a collection of her own to run
- **7 to 8**: a section of a bigger one, with the whole in sight
- **5 to 6**: teaching, advising or selling what others grow
- **3 to 4**: an office that has to do with gardens
- **1 to 2**: away from plants for good

**An exception for schools of horticulture.** A post that teaches in a glasshouse, with plants that are sold at the end of the term, reads as growing and starts at 7.

### Interview chance (`int`)

How likely a letter leads to a walk through the houses. The three scores above are not counted a second time here.

- **9 to 10**: up for a day or two, a name under it, a small place within the hour, a certificate few others hold
- **7 to 8**: up for less than a week, one of the four and nothing against it
- **5 to 6**: up for longer, or a town everyone wants to live in
- **3 to 4**: an old post with a crowd, or one stated wish unmet that others will meet
- **1 to 2**: open since autumn, hundreds of letters, and a condition she does not fill

Two examples: a head grower for a seed bank in a village, posted yesterday with a telephone number, is a 9; the same post at a famous garden in a capital, three weeks old, is a 4.

This number sorts the list and moves no verdict.

<!-- part: verdict -->

**How the scores become a verdict.** There are three: Pursue (`pursue`), write today; Borderline (`borderline`), read it again and look at the gap; Skip (`skip`), leave it. The scoring gives the four scores and says which hard filter applies (`hardFilter`), how many years the posting asks for (`yearsAsked`), whether the work is done for a consultancy's clients (`clientConsulting`) and what is demanded that Marlene lacks (`lacks`). The server reads the verdict off this table and the caps below it, whatever the scoring thinks of the role as a whole.

| Verdict | Condition |
|---|---|
| `skip` | a hard filter applies, or `cap`, `sen` or `nar` is at 5 or lower |
| `pursue` | `cap`, `sen` and `nar` are each at 8 or higher, with no hard filter and no cap |
| `borderline` | whatever is left, and its gap says why |

<!-- thresholds: read by the server and left out of the playbook; the same numbers as in the table above and the caps below
{"pursueFrom": 8, "skipTo": 5, "openRolePursueFrom": 8, "openRoleBorderlineFrom": 6, "tooJuniorYears": 4}
-->

**The three caps.** Each turns a `pursue` into a `borderline` and never into a `skip`:

1. **Too junior.** The posting asks for 4 years or fewer of overall working experience, or it names no years and its title has no word of rank in it (Senior, Lead, Principal, Head, Staff, Director).
2. **Work for a consultancy's clients.** The days are spent on other firms' projects, at an adviser's or an agency's.
3. **Something demanded that is missing.** `lacks` names it as hard: a condition with no way round it. What can bend, such as a year too few or a wish, stays in the gap and caps nothing. The server writes both kinds at the start of `gap`, after "Lacks:".

<!-- part: verdict-before -->

*In her first made-up edition Marlene let any two scores of 7 stand for a `pursue`; that wrote her eleven letters in one week, and she gave it up.*

<!-- part: verdict-since -->

The numbers above stand since the second made-up edition. Marlene moves them by hand, after a season, and no run ever does.
