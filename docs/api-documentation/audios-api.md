# Audios API Documentation

An `Audio` represents one take of a text, whether narrated, chanted, or sung. It belongs to the text’s Work. Versions of the same take, such as mixes with and without music, are separate recordings. Each recording identifies the edition it follows. [Recordings API](recordings-api.md)

## Authentication

Use `X-API-Key` in deployed environments.

```text
X-API-Key: your_api_key
```

## Create Audio

```http
POST /v2/texts/{text_id}/audios
```

```json
{
  "title": {
    "en": "Heart Sutra, morning chant"
  },
  "license": "cc-by",
  "date": "2024",
  "contributions": [
    {
      "type": "person",
      "id": "PER123",
      "role": "singer"
    },
    {
      "type": "person",
      "id": "PER456",
      "role": "musician"
    }
  ]
}
```

Only `contributions` is required. `title` is free text and optional. `language` defaults to the language of the recited text, and `license` defaults to `public`.

Response:

```json
{
  "id": "AUD123"
}
```

Validation rules:

- `contributions` must contain at least one entry, and every entry must have role `narrator`, `singer`, or `musician`. AI narrators use `{"type": "ai", "id": "...", "role": "narrator"}`.
- Referenced persons must already exist; a person can be identified by `id` or `bdrc_id`, but not both.
- `language` is a language or a variant that has been created with `POST /v2/languages`, such as `zh-Hant`. A variant is matched regardless of case and stored as created.

Error responses:

- `400 Bad Request`: Unknown language or variant.
- `404 Not Found`: Text does not exist.
- `422 Validation Error`: Another role, an empty `contributions` list, or an unknown person.

## List Audios for a Text

```http
GET /v2/texts/{text_id}/audios
```

Returns all audio records for the text, ordered by ID. A text with no audio returns `[]`; `404` means the text does not exist.

## Get Audio

```http
GET /v2/audios/{audio_id}
```

```json
{
  "id": "AUD123",
  "text_id": "TXT123",
  "title": {
    "en": "Heart Sutra, morning chant"
  },
  "language": "bo",
  "license": "cc-by",
  "date": "2024",
  "contributions": [
    {
      "type": "person",
      "id": "PER123",
      "bdrc_id": "P1583",
      "role": "singer",
      "name": {
        "bo": "བླ་མ་"
      }
    }
  ],
  "recordings": ["REC123", "REC456"]
}
```

`text_id` is the recited text. `recordings` lists the IDs of the audio's recordings. `404` means the audio does not exist.

## Update Audio

```http
PATCH /v2/audios/{audio_id}
```

Partially updates the audio and returns it. Accepts `title`, `language`, `license`, `date`, and `contributions`. The recited text cannot change.

Supplying `contributions` replaces the whole list, and the performer-role rule applies to the replacement. As everywhere else in the API, null values are rejected in `PATCH` and at least one field must be provided.

## Delete Audio

```http
DELETE /v2/audios/{audio_id}
```

Deletes the audio, its contributions, and its title, returning `204 No Content`. Persons and the recited text stay.

An Audio with recordings cannot be deleted: the request fails with `409 Conflict`. Delete its recordings first.

Deleting a text fails with `409 Conflict` while an Audio recites it.

## Developer Notes

- Routers: `routers/audios.py`; the text-scoped list and create routes live in `routers/texts.py`.
- Models: `models/audio.py` and `models/contribution.py`.
- Database: `database/audio.py`, with the shared `Contribution` queries in `database/contribution.py`.
- Follow `(:Audio)-[:RECITATION_OF]->(:Text)-[:TEXT_OF]->(:Work)` to find the Work. Title, language, license, and contributions use the same relationships as on a text.
