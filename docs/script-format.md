# The script format

Two files leave this project. `script.json` has everything, and is saved in `data/scripts/<id>.json`. The storyboard is what a video tool needs: `receipts export <id>`, or the MCP tool `export_script`.

## `script.json`, with everything

`"format": "script-receipts/1"`. Unknown fields are refused. The source of truth is [`script.py`](../src/receipts/script.py).

| Field | What it has |
| --- | --- |
| `id`, `title`, `language` | The id has only letters, digits and hyphens |
| `sources[]` | `id`, `title`, `authors`, `url`, `read_on`, `license`, `text_public`, `sha256` of the file |
| `sentences[]` | `text`, `facts[]`, or `no_fact` with the reason. `tries` and `note` tell if it was corrected or gave up |
| `sentences[].facts[]` | `text`, `state`, `why`, `receipts[]`, `against[]`, `doubtful_figures[]`, `review` |
| `receipts[]`, `against[]` | `source`, `page` of the file from 1, `label` printed on the page, `fragment`, and `quote`, word for word |
| `stamp` | What was checked: versions of the sentence, of each source, of the model and of the rule |
| `together` | The last look at the whole script, with its `clashes[]` |
| `run` | How the last run ended: `complete`, `no_budget`, `stuck` or `environment`. If it is `null`, it was cut in the middle |

`state` is one of `no_fact`, `supported`, `needs_context`, `conflict`, `not_checked`, `unsupported`, `contradicted`. A sentence is worth its worst fact.

`review` is a person who saw a fact and accepts it, with `by`, `at` and `note`. No tool for a model can write it.

## The storyboard, for a video tool

It leaves only if every sentence is ready and nothing changed since it was checked.

```json
{
  "title": "The ash and the corn",
  "language": "en",
  "sources": [
    { "id": "usgs-b965d", "title": "Bulletin 965-D", "url": "https://pubs.usgs.gov/publication/b965D", "readOn": "2026-12-30" }
  ],
  "scenes": [
    {
      "id": "s1",
      "narration": { "text": "Corn planted in the ash soon died." },
      "facts": [{ "text": "Corn planted in the ash soon died.", "sources": ["usgs-b965d"] }]
    },
    {
      "id": "s2",
      "narration": { "text": "What would you have done?" },
      "facts": [{ "text": "What would you have done?", "noFact": "a question" }]
    }
  ]
}
```

- There is one scene for each sentence. Pictures, times and voices belong to the video tool.
- `facts[].text` is the whole sentence. Pages and quotes are not here: they are in `script.json`.

**Checked on 2026-12-30:** a real export was put inside a storyboard of the video pipeline that it was made for, and its validator accepted all 7 texts with their sources. With one text changed, it refused it. The pictures of that storyboard were of an example.
