# Annotations API Documentation

Annotations attach structured information to edition content using character spans. They are created under editions and can also be fetched or deleted directly by annotation ID.

## Concepts

- **Span**: A half-open character range where `start` is inclusive and `end` is exclusive.
- **Lines**: Continuous spans inside a segment or page. Adjacent lines must be sorted and touch each other.
- **Segmentation**: A set of logical content segments for an edition. An edition has at most one segmentation of each type:
  - `display` (the default) is what readers see: verses, lines or sentences.
  - `subtitle` cuts the same content into shorter segments that fit on screen during live recitation. Only a critical edition can have one, and only after it has a `display` segmentation. Other edition types have only a `display` segmentation, and excerpt editions read only their source edition's `display` segmentation.
- **Segment type**: Every segment has a `type`. It defaults to `"paragraph"` when omitted. Allowed values are `"paragraph"`, `"verse"`, `"title"`, `"back_matter"`, `"front_matter"`, and `"top_segment"`.
- **Alignment**: A mapping between segments in an aligned edition and target segments in another edition.
- **Pagination**: A mapping from character spans to page or folio references.
- **Table of contents**: A table-of-contents style hierarchy for an edition. Each section has a character span, localized title, optional localized summary, and optional nested subsections.
- **Bibliographic metadata**: Span-level metadata such as colophon, title, incipit, or author.
- **Durchen note**: A span-level critical apparatus note.
- **Footnote**: A note anchored to a point (source citation, author's note, etc.) shown as a marker between characters. It carries a `position` instead of a span.
- **Yigchung mark**: A span-only mark with no text or value payload.

## Authentication

Use `X-API-Key` in deployed environments.

```text
X-API-Key: your_api_key
```

## Create and List Annotations on an Edition

Annotations are created and listed by type under an edition. Durchen, Footnote and Yigchung batch creation return arrays of ID objects; other `POST` endpoints return `{ "id": "..." }`.

| Type | List | Create |
|------|------|--------|
| Segmentation | `GET /v2/editions/{edition_id}/segmentation` | `POST /v2/editions/{edition_id}/segmentation` |
| Pagination | `GET /v2/editions/{edition_id}/pagination` | `POST /v2/editions/{edition_id}/pagination` |
| Table of contents | `GET /v2/editions/{edition_id}/table-of-contents` | `POST /v2/editions/{edition_id}/table-of-contents` |
| Bibliographic metadata | `GET /v2/editions/{edition_id}/bibliographic` | `POST /v2/editions/{edition_id}/bibliographic` |
| Durchen notes | `GET /v2/editions/{edition_id}/durchens` | `POST /v2/editions/{edition_id}/durchens` |
| Footnotes | `GET /v2/editions/{edition_id}/footnotes` | `POST /v2/editions/{edition_id}/footnotes` (delete all: `DELETE /v2/editions/{edition_id}/footnotes`) |
| Yigchung marks | `GET /v2/editions/{edition_id}/yigchungs` | `POST /v2/editions/{edition_id}/yigchungs` |


### Create Segmentation

```json
{
  "segments": [
    {
      "type": "verse",
      "reference": "1.1",
      "lines": [
        {"start": 0, "end": 50}
      ]
    },
    {
      "reference": "1.2",
      "lines": [
        {"start": 50, "end": 100}
      ]
    }
  ]
}
```

Segments and their lines must be ordered and contiguous: each span's end must equal the next span's start. Overlaps and gaps are rejected with HTTP 422, both here and when submitting segmentation with an edition. Zero-width markers are allowed at boundaries. A segmentation may cover a portion of the edition; full-edition coverage is not required.
`type` is optional and defaults to `"paragraph"`.
`reference` is optional for general segmentation use, but required for segments that will be aligned by reference.

Add `?type=subtitle` to create the subtitle segmentation; without it the request creates the `display` segmentation. Creating a second segmentation of the same type returns `409 Conflict`, as does creating a subtitle segmentation on an edition that is not critical, or before the edition has a display segmentation.

A critical edition's `display` references cannot contain `:`, because its subtitle references use it as a separator. Other editions have no subtitles, so their references may contain `:`.

Subtitle segments cut the display segments into pieces, and each piece is named after the display segment it lies in:

| Source | Subtitles |
|---|---|
| `1-1` | `1-1:1`, `1-1:2` |
| `1-2` | `1-2:1`, `1-2:2`, `1-2:3` |
| `1-3` (not split) | `1-3:1` |

A subtitle segmentation is rejected with `422` unless all of the following hold:

- every subtitle segment covers at least one character and lies inside a single display segment;
- that display segment has a `reference`, and the subtitle segment's `reference` is that reference, `:`, and the piece number;
- piece numbers start at `1` and increase by one in text order within each display segment;
- the pieces of each display segment cover it exactly, from its start to its end, so the subtitles cover the same text as the display segmentation. Segments are already contiguous, so pieces never overlap or leave gaps between them.

The response lists every problem in `errors`, each with a `detail` and a `pointer`: `#/body/segments/{index}` for one subtitle segment, or `#/body` for a display segment that is not fully covered. A subtitle segment that crosses display boundaries is reported once, without also reporting the display segments it overlaps. At most 100 problems are listed; when there are more, a last entry says how many were left out.

```json
{
  "title": "Unprocessable Content",
  "status": 422,
  "detail": "Subtitle segments do not match the display segmentation: [2,7) does not lie inside a single display segment",
  "errors": [
    {"detail": "[2,7) does not lie inside a single display segment", "pointer": "#/body/segments/1"},
    {"detail": "Subtitle segments do not cover all of display segment '1-1'", "pointer": "#/body"}
  ]
}
```

Content edits keep these rules. Subtitle boundaries move with the display boundaries: every display boundary is also a subtitle boundary, and an edit moves it to the same place in both segmentations, so a subtitle segment always stays inside the display segment it was cut from. When an edit replaces a whole display segment, that segment takes the new text, and the subtitle segment that starts where it starts takes it too. Subtitle segments that the edit removes entirely are deleted.

Removing a subtitle segment can leave a gap in its display segment's numbering: for example, deleting all of `1-3:1` leaves `1-3:2` first. After `PATCH /v2/editions/{edition_id}/content`, the subtitle segments of every display segment the edit touched are checked again; if they no longer pass, the edit returns `422`, and the content and both segmentations stay unchanged. Each problem in `errors` names the subtitle segment by reference and points at `#/body`. Removing the last subtitle segments of a display segment leaves no gap and is accepted. To make an edit that is rejected, delete the subtitle segmentation, edit the content, and add the subtitle segmentation again, cut to fit the edited text. Deleting the subtitle segmentation also deletes its subtitle alignments with other editions, so upload those again too; display alignments are not affected.

```json
{
  "title": "Unprocessable Content",
  "status": 422,
  "detail": "The edit breaks the subtitle segmentation; delete it, edit the content, then add it again: Subtitle segment '1-3:2': Reference must be '1-3:1', found '1-3:2'",
  "errors": [
    {"detail": "Subtitle segment '1-3:2': Reference must be '1-3:1', found '1-3:2'", "pointer": "#/body"}
  ]
}
```

### Edition Pair Alignment

Alignment is no longer an annotation type. Use the edition-pair alignment endpoints to create direct `ALIGNED_TO` relationships between existing segments:

```http
GET /v2/editions/{edition_id}/alignments
PUT /v2/editions/{source_edition_id}/alignments/{target_edition_id}
GET /v2/editions/{source_edition_id}/alignments/{target_edition_id}?limit=500&offset=0
DELETE /v2/editions/{source_edition_id}/alignments/{target_edition_id}
```

`PUT` validates every submitted reference first, then replaces all alignments from source edition segments to target edition segments and returns `204 No Content`. If any reference is missing, the whole request fails and existing alignments are unchanged.

Every alignment endpoint takes `type` (`display` or `subtitle`, default `display`). Display segments align only with display segments and subtitle segments only with subtitle segments, so the two alignments of an edition pair are separate: replacing or deleting one leaves the other unchanged, and each `GET` returns only alignments of the requested type. References are looked up in the requested segmentation of each edition, so `1-3:2` names a subtitle segment and `1-3` a display segment. Subtitle alignments are stored as uploaded; they are not checked against the source alignment.

```json
{
  "alignments": [
    {
      "source_segment_reference": "1.1",
      "target_segment_reference": "1.1"
    }
  ]
}
```

If one source segment aligns to multiple target segments, repeat the `source_segment_reference` in multiple rows.

`GET /v2/editions/{edition_id}/alignments` returns directional aligned/target edition and text IDs for every direct alignment of the requested `type` involving the edition.

### Create Pagination

```json
{
  "volumes": [
    {
      "index": 34,
      "pages": [
        {
          "reference": "1a",
          "lines": [
            {"start": 0, "end": 500}
          ]
        }
      ]
    }
  ],
  "metadata": {}
}
```

`index` is the volume number in the source collection (for example `34` for Degé Kangyur vol. 34). A single-volume pagination may set `index` to `null` or omit it, meaning the text has only ever had one volume. Multi-volume pagination requires an `index` on every volume, and indexes must be unique; they do not need to start at `1` or be continuous.
Every page must cover at least one character. Pages with no lines or only zero-width lines receive `422`.
Page order follows character offsets. Content edits that would empty a page are rejected.

### Create table of contents

```json
{
  "metadata": {
    "name": "Main sa bcad"
  },
  "sections": [
    {
      "title": {
        "bo": "ལེའུ་དང་པོ།",
        "en": "Chapter 1"
      },
      "summary": {
        "en": "Opening topic"
      },
      "span": {"start": 0, "end": 1200},
      "subsections": [
        {
          "title": {
            "en": "Section 1.1"
          },
          "summary": {
            "en": "Introductory topic"
          },
          "span": {"start": 0, "end": 350},
          "subsections": []
        }
      ]
    }
  ]
}
```

Each table of contents can contain one or more root `sections`. Sections can be nested with `subsections` to represent a table of contents or Tibetan `sa bcad` hierarchy. Each section and subsection has the same shape:

- `title`: localized string, required.
- `summary`: localized string, optional.
- `span`: half-open character range for the section.
- `subsections`: nested child sections, optional and defaults to an empty list.

Each subsection span must be fully contained inside its parent section span.
An edition can have multiple table of contents. Table of contents sections are managed as part of the table of contents annotation; they are not standalone API resources.
Returned sections and subsections are ordered by their span start/end positions.

### Create Bibliographic Metadata

```json
{
  "span": {"start": 5000, "end": 5500},
  "type": "colophon",
  "metadata": {}
}
```

Supported types:

- `colophon`
- `incipit`
- `alt_incipit`
- `alt_title`
- `person`
- `title`
- `author`

### Create Durchen Notes

```json
[
  {
    "span": {"start": 100, "end": 150},
    "text": "Variant reading found in manuscript B",
    "metadata": {}
  },
  {
    "span": {"start": 300, "end": 330},
    "text": "Second variant reading"
  }
]
```

The request must contain at least one item. All notes are created atomically, and the response preserves request order:

```json
[
  {"id": "DUR123"},
  {"id": "DUR124"}
]
```

### Create Footnotes

```json
[
  {"position": 0, "text": "Footnote before the first character"},
  {"position": 450, "text": "Cited from Degé Tengyur, vol. 34", "metadata": {"name": "Citation"}},
  {"position": 1200, "text": "Footnote after the last character"}
]
```

`position` is a gap index between characters: `0` is before the first character, the content length is after the last one, and a footnote at `position` sits before the character at that index. Positions count Unicode code points, like spans. Adding footnotes never changes the content. The request must contain at least one item. All footnotes are created atomically, and the response preserves request order:

```json
[
  {"id": "FTN123"},
  {"id": "FTN124"},
  {"id": "FTN125"}
]
```

A position past the content length returns `422` and nothing is created. Listed footnotes are ordered by `position`, then by `id` when several footnotes share a position.

### Delete All Footnotes

```http
DELETE /v2/editions/{edition_id}/footnotes
```

Deletes every footnote on the edition in one transaction and returns `204 No Content`, including when the edition has no footnotes. Durchen notes are not affected. An unknown edition returns `404`.

### Create Yigchung Marks

```json
[
  {
    "span": {"start": 200, "end": 205}
  },
  {
    "span": {"start": 350, "end": 360}
  }
]
```

The request must contain at least one item. All items are created atomically, and the response preserves request order:

```json
[
  {"id": "MRK123"},
  {"id": "MRK124"}
]
```

A yigchung carries only its character span. The endpoint assigns the internal mark type `yigchung`; clients do not submit a `type`, `text`, or `value`.

## Fetch and Delete by ID

### Segmentation

```http
GET /v2/editions/{edition_id}/segmentation?type=display
GET /v2/editions/{edition_id}/segmentation/segments?type=display&limit=500&offset=0
DELETE /v2/editions/{edition_id}/segmentation?type=display
```

Each of these takes `type` (`display` or `subtitle`, default `display`) to choose which of the edition's segmentations to read or delete. The two `GET` endpoints return `404` when the edition has no segmentation of the requested type, and always for `type=subtitle` on an excerpt edition. `DELETE` returns `204` even when there is nothing of that type to delete.

`GET /v2/editions/{edition_id}/segmentation` response:

```json
{
  "id": "SGN123",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "type": "display"
}
```

`GET /v2/editions/{edition_id}/segmentation/segments` query:

| Query | Type | Required | Default |
|-------|------|----------|---------|
| `type` | `display` or `subtitle` | No | `display` |
| `limit` | integer, 1-500 | No | 500 |
| `offset` | integer, >= 0 | No | 0 |

Segments response:

```json
{
  "items": [
    {
      "id": "SEG123",
      "reference": "1.1",
      "lines": [
        {"start": 0, "end": 50}
      ]
    }
  ],
  "has_more": false,
  "offset": 0,
  "limit": 500
}
```

Deleting a segmentation returns `204 No Content`. Any `ALIGNED_TO` relationships attached to its segments are removed with the segments. The `display` segmentation cannot be deleted while the edition has a `subtitle` segmentation: delete the subtitle segmentation first, otherwise the request returns `409 Conflict`.

Alignments take `type` and pair segments of that type only. Related editions take `type` too (default `display`), and editions of related texts are returned whatever the type. Related segments follow the segmentation type of the segment they start from. Content search uses only `display` segmentations.

### Alignment

```http
GET /v2/editions/{source_edition_id}/alignments/{target_edition_id}?limit=500&offset=0
```

Query:

| Query | Type | Required | Default |
|-------|------|----------|---------|
| `limit` | integer, 1-500 | No | 500 |
| `offset` | integer, >= 0 | No | 0 |
| `type` | `display` or `subtitle` | No | `display` |

Segments response:

```json
{
  "items": [
    {
      "source_segment": {
        "id": "SEG_SOURCE",
        "reference": "1.1",
        "segmentation_id": "SGN_SOURCE",
        "edition_id": "ED_SOURCE",
        "text_id": "TXT_SOURCE",
        "lines": [{"start": 0, "end": 55}],
        "tag_ids": null
      },
      "target_segment": {
        "id": "SEG_TARGET",
        "reference": "1.1",
        "segmentation_id": "SGN_TARGET",
        "edition_id": "ED_TARGET",
        "text_id": "TXT_TARGET",
        "lines": [{"start": 0, "end": 60}],
        "tag_ids": null
      }
    }
  ],
  "has_more": false,
  "offset": 0,
  "limit": 500
}
```

`DELETE /v2/editions/{source_edition_id}/alignments/{target_edition_id}` deletes the direct relationships of the requested `type` only; it does not delete segmentations or segments.

### Pagination

```http
GET /v2/paginations/{pagination_id}
DELETE /v2/paginations/{pagination_id}
```

Response:

```json
{
  "id": "PAG123",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "volumes": [
    {
      "index": 34,
      "pages": [
        {
          "reference": "1a",
          "lines": [
            {"start": 0, "end": 500}
          ]
        }
      ]
    }
  ],
  "metadata": {}
}
```

### Table of contents

```http
GET /v2/table-of-contents/{toc_id}
DELETE /v2/table-of-contents/{toc_id}
```

Response:

```json
{
  "id": "OUT123",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "metadata": {
    "name": "Main sa bcad"
  },
  "sections": [
    {
      "id": "SEC_ROOT",
      "title": {
        "bo": "ལེའུ་དང་པོ།",
        "en": "Chapter 1"
      },
      "summary": {
        "en": "Opening topic"
      },
      "span": {"start": 0, "end": 1200},
      "subsections": [
        {
          "id": "SEC_CHILD",
          "title": {
            "en": "Section 1.1"
          },
          "summary": {
            "en": "Introductory topic"
          },
          "span": {"start": 0, "end": 350},
          "subsections": []
        }
      ]
    }
  ]
}
```

Deleting an table of contents deletes its table of contents sections, section spans, title/summary localized text subgraphs, and metadata.

### Bibliographic Metadata

```http
GET /v2/bibliographic/{bibliographic_id}
DELETE /v2/bibliographic/{bibliographic_id}
```

Response:

```json
{
  "id": "BIB123",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "span": {"start": 5000, "end": 5500},
  "type": "colophon",
  "metadata": {}
}
```

### Durchen Note

```http
GET /v2/durchens/{durchen_id}
DELETE /v2/durchens/{durchen_id}
```

Response:

```json
{
  "id": "DUR123",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "span": {"start": 100, "end": 150},
  "text": "Variant reading found in manuscript B",
  "metadata": {}
}
```

Only durchen notes are returned or deleted here; a footnote ID returns `404` on `GET` and is left untouched by `DELETE`.

### Footnote

```http
GET /v2/footnotes/{footnote_id}
DELETE /v2/footnotes/{footnote_id}
```

Response:

```json
{
  "id": "FTN124",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "position": 450,
  "text": "Cited from Degé Tengyur, vol. 34",
  "metadata": {"name": "Citation"}
}
```

Only footnotes are returned or deleted here; a durchen ID returns `404` on `GET` and is left untouched by `DELETE`.

### Yigchung Mark

```http
GET /v2/yigchungs/{yigchung_id}
DELETE /v2/yigchungs/{yigchung_id}
```

Response:

```json
{
  "id": "MRK123",
  "edition_id": "ED123",
  "text_id": "TXT123",
  "span": {"start": 200, "end": 205},
  "metadata": null
}
```

## Example Calls

```bash
curl "https://dev.library.webuddhist.com/api/v2/editions/ED123/segmentation" \
  -H "X-API-Key: your_api_key"

curl -X POST "https://dev.library.webuddhist.com/api/v2/editions/ED123/durchens" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '[
    {
      "span": {"start": 100, "end": 150},
      "text": "Variant reading found in manuscript B"
    },
    {
      "span": {"start": 300, "end": 330},
      "text": "Second variant reading"
    }
  ]'

curl -X DELETE "https://dev.library.webuddhist.com/api/v2/durchens/DUR123" \
  -H "X-API-Key: your_api_key"

curl -X POST "https://dev.library.webuddhist.com/api/v2/editions/ED123/footnotes" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '[
    {"position": 450, "text": "Cited from Degé Tengyur, vol. 34"}
  ]'

curl -X DELETE "https://dev.library.webuddhist.com/api/v2/editions/ED123/footnotes" \
  -H "X-API-Key: your_api_key"

curl -X POST "https://dev.library.webuddhist.com/api/v2/editions/ED123/yigchungs" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '[
    {"span": {"start": 200, "end": 205}},
    {"span": {"start": 350, "end": 360}}
  ]'

curl -X POST "https://dev.library.webuddhist.com/api/v2/editions/ED123/table-of-contents" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "metadata": {"name": "Main sa bcad"},
    "sections": [
      {
        "title": {"en": "Chapter 1"},
        "span": {"start": 0, "end": 1200}
      }
    ]
  }'
```

## Developer Notes

- Collection routes live in `routers/editions.py`.
- Direct-by-ID routes live in `routers/annotations.py`.
- Models live in `models/annotation.py`.
- Content changes through `PATCH /v2/editions/{edition_id}/content` adjust affected spans automatically.
- Neo4j deployment for Yigchung support must apply the constraints declared in `database/neo4j_schema.yaml` (`python -m scripts.install_neo4j_schema`) and reinstall triggers. Creation automatically merges the `yigchung` mark type.
- A footnote is stored as an empty `Span` (`start == end == position`) on a `Note` node with `HAS_TYPE -> NoteType {name: 'footnote'}`, so content edits move it like any other annotation. Text inserted exactly at a footnote's position lands before the marker, and the footnote is removed only when an edit deletes or replaces text on both sides of it, so footnotes at either end of the content always survive. Creation merges the `footnote` note type, so no data migration is needed.
