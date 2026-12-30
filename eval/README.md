# The test set

`set.json` has 60 sentences in Mexican Spanish about two USGS bulletins: [965-D](https://pubs.usgs.gov/publication/b965D), by Foshag and González, and [965-A](https://pubs.usgs.gov/publication/b965A), by Segerstrom. **It is not frozen:** the owner reviews 10 of the 50 (main and hard) first.

| Group | Sentences | True | False |
| --- | --- | --- | --- |
| `main` | 40: 24 from 965-D and 16 from 965-A | 20 | 20: 7 dates, 7 figures and 6 names changed |
| `hard` | 10, never added to the 40 | 0 | 5 that no source says, 5 with a real quote that does not back them |
| `tuning` | 10, about other facts | 5 | 5: 2 dates, 2 figures and 1 name changed |

## How it was made

1. The text of the two PDFs was searched for facts. Each quote was then looked at in the image of its page, and the image decides.
2. The facts were written as true, each with one kind: date, figure or name.
3. Python's `random.Random(9651943)` chose which ones to change, from 14 dates, 14 figures and 12 names, and then the order of the ids. The first draw was kept. By chance, its 7 changed figures are all from 965-D.
4. The changed value was written after the draw, and searched for in both texts, so that it is not also true.
5. A script checked the counts, the ids, that each `ocr_quote` is on its page, and that each changed sentence has one change. It was also seen failing on a broken copy.

## What to check

- **The Spanish:** does each sentence sound like a narrator, and say only what the quote says?
- **The changed ones:** compare `text` with `true_text`. Only one thing can change.
- **The hard ones:** `h01` to `h05` depend on a search that found nothing. The words searched are in each `note`.

## Decisions

- `pdf_page` counts from 1. The printed page is the PDF page plus 348 in 965-D, and minus 10 in 965-A.
- `ocr_ok` is false if the OCR differs from the print in anything, also in an accent. That happens in 26 sentences. In 15 of them it has wrong letters, digits or signs, and in the other 11 only accents, dashes or spaces change.
- **In three, the OCR breaks the figure or the date of the sentence:** `m06` and `m17` lose the fraction of 2½, and `m21` loses the day and the year.
- `ocr_quote` has the lines joined, without the hyphens at the end of a line.
- Some facts need two quotes, for example one for the date and one for the name.
- If the page gives no year, the sentence has none (`m08`, `m12`, `m27`).
- `m16`, `m34`, `t06` and `t09` are about other volcanoes that the bulletins describe.
- In `h05` the age is made up. `h01` is what is usually told elsewhere, written from memory and not checked: here `false` means that no approved source says it.

## Where the two bulletins disagree

None of these is in the set. All were seen in the page images. Pages are printed ones.

| About | 965-D | 965-A |
| --- | --- | --- |
| Height of the cone in the first week | "167 meters", February 26 (p. 389) | "February 27, 106 meters" (p. 28) |
| Height on February 23 | "about 60 meters" (p. 389) | "44 meters" (p. 28) |
| Height in the first year | "about 365 meters", October 1943 (p. 385); "345 meters", December (p. 442) | "Within a year it had built a cone 336 meters high" (p. 1) |
| Altitude of the birthplace | "about 2,400 meters above sea level" (p. 431) | "approximately 2,350 meters" (p. 9) |
| People in San Juan | "a population of about 4,000 people" (p. 369) | "The three thousand inhabitants" (p. 24) |
| Where they went | "new lands near Ario de Rosales" (p. 460) | "Most of these people were resettled in Los Conejos" (p. 25) |
| When people left Parícutin | Still being told to leave on June 13, 1943: "We counselled, however, the people to evacuate the town" (p. 406) | "forced to leave in April 1943" (p. 24) |
| When lava covered Parícutin | After September 27, 1944: "covered the site of that unfortunate ash-buried village" (p. 464) | "by September 1943 inundated most of Parícutin village" (p. 20) |
| First lava | "probably reached the surface early on February 21" (p. 428) | "Two or three days later the first lava flow" (p. 19) |
| When Sapichu was covered | "In November and December 1947" (p. 441) | "By the end of February 1947" (p. 20) |
| Days of tremors before the birth | "15 days" (p. 373) | "18 days" (p. 18) |
| The hole in Pulido's field | "a diameter of 5 meters" (p. 371) | "4 meters in diameter" (p. 19) |
| Length of the volcanic belt | "about 900 kilometers" (p. 364) | "about 670 kilometers" (p. 9) |
| Altitude of Tancítaro | "3,845 meters" (p. 365) | "3,842 meters" (p. 9) |

**Each one also disagrees with itself.**

- 965-A: the lava covers "about 14 square kilometers" by 1947 (p. 1) or "About 22 square kilometers in 1946-47" (p. 141). Jorullo is at "about 100 kilometers" (p. 9) or "about 72 kilometers by air line" (p. 135). Caltzontzin is 8 km (p. 24) or 7 km (p. 155) east of Uruapan.
- 965-D: Sapichu ends on January 6, 1944 (p. 440) or on January 8 (p. 386).
