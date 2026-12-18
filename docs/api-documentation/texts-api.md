# Texts API Documentation

This document provides comprehensive documentation for all Texts-related endpoints in the OpenPecha API v2.

---

## Table of Contents

1. [Overview](#overview)
2. [Authentication](#authentication)
3. [Text Endpoints](#text-endpoints)
  - [List All Texts](#list-all-texts)
  - [List Text Languages](#list-text-languages)
  - [Get Text by ID](#get-text-by-id)
  - [Create New Text](#create-new-text)
  - [Update Text](#update-text)

## Overview

Texts (also known as Expressions in FRBR terminology) represent the intellectual content of a work independent of any specific physical edition. A text can have multiple editions, translations, and commentaries.

### Key Concepts

- **Text (Expression)**: The abstract intellectual content of a work
- **Edition (Manifestation)**: A specific physical or digital instantiation of a text
- **Translation**: A text translated into another language
- **Commentary**: A text that comments on or explains another text
- **Audio**: One narrated, chanted, or sung take. The text’s `audios` field lists its audio IDs.
- **Contribution**: Attribution of a person or AI to a text (author, translator, reviser, scholar)
- **Tags**: Application-scoped labels attached to the work behind a text

### Base URL

```
Development: https://dev.library.webuddhist.com/api
Testing: https://testing.library.webuddhist.com/api
Production: https://library-prod.webuddhist.com/api
Local: http://127.0.0.1:8000
```

---

## Authentication

All API requests require authentication using an API key.

**Header:**

```
X-API-Key: your_api_key_here
```

`X-Application` is optional on text reads and updates. When supplied, application-scoped tag IDs in responses are filtered to that application, and app-bound API keys must match the supplied application.

---

## Text Endpoints

### List All Texts

Retrieve all texts with optional filtering and pagination.

**Endpoint:**

```
GET /v2/texts
```

**Parameters:**


| Name          | Type    | Location | Required | Default | Description                                                                                            |
| ------------- | ------- | -------- | -------- | ------- | ------------------------------------------------------------------------------------------------------ |
| `limit`       | integer | query    | No       | 20      | Number of results per page (1-100)                                                                     |
| `offset`      | integer | query    | No       | 0       | Number of results to skip                                                                              |
| `language`    | string  | query    | No       | -       | Filter by language code                                                                                |
| `title`       | string  | query    | No       | -       | Search by title via catalog search: lenient, script-aware matching (diacritic-insensitive, Sanskrit and Tibetan phonetic) across both primary and alternative titles; minimum 2 characters. See [Catalog Search API](./catalog-search-api.md). |
| `category_id` | string  | query    | No       | -       | Filter by category ID                                                                                  |
| `tag_id`      | string  | query    | No       | -       | Repeatable tag filter: repeated parameters are ANDed, comma-separated IDs within one are ORed, e.g. `tag_id=TAG123,TAG456&tag_id=TAG789`. See [Filter Texts by Tag](./tags-api.md#filter-texts-by-tag) |
| `author_id`   | string  | query    | No       | -       | Filter by contributing author person ID                                                                |
| `bdrc`        | string  | query    | No       | -       | Filter by BDRC identifier                                                                              |
| `wiki`        | string  | query    | No       | -       | Filter by Wikidata identifier                                                                          |
| `license`     | string  | query    | No       | -       | Repeatable; matches any listed license, e.g. `license=public&license=cc0`. One of `cc0`, `public`, `cc-by`, `cc-by-sa`, `cc-by-nd`, `cc-by-nc`, `cc-by-nc-sa`, `cc-by-nc-nd`, `copyrighted`, `unknown` |


**Response: 200 OK**

```json
{
  "items": [
    {
      "id": "ABC12345678",
      "title": {
        "en": "Sample Text",
        "bo": "དཔེ་མཚོན་ཚིག་སྒྲུབ།"
      },
      "language": "bo",
      "category_id": "CAT12345678",
      "contributions": [{"type": "person", "id": "P12345678", "role": "author"}],
      "license": "public",
      "commentaries": [],
      "translations": ["DEF87654321"],
      "editions": ["M12345678"],
      "transliterations": [],
      "audios": [],
      "tag_ids": ["TAG123"]
    }
  ],
  "has_more": true,
  "offset": 0,
  "limit": 20
}
```

**Error Responses:**

- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `422 Validation Error`: Invalid `limit` or `offset`, `title` shorter than 2 characters, invalid `tag_id`, unknown `license`, or an unsupported query parameter
- `503 Service Unavailable`: `title` search was requested but catalog search is not configured
- `500 Server Error`: Internal server error

**Example Usage:**

```bash
# Get all texts (default pagination)
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts" \
  -H "X-API-Key: your_api_key"

# Get texts with pagination
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?limit=50&offset=100" \
  -H "X-API-Key: your_api_key"

# Filter by language
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?language=bo" \
  -H "X-API-Key: your_api_key"

# Search by title (lenient, script-aware match; minimum 2 characters)
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?title=Heart%20Sutra" \
  -H "X-API-Key: your_api_key"

# Filter by category
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?category_id=CAT12345678" \
  -H "X-API-Key: your_api_key"

# Filter by BDRC identifier
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?bdrc=W123456" \
  -H "X-API-Key: your_api_key"

# Only texts that are free to reuse: public domain OR CC0
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?license=public&license=cc0" \
  -H "X-API-Key: your_api_key"

# Combine multiple filters
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?language=bo&category_id=CAT12345678&limit=10" \
  -H "X-API-Key: your_api_key"

# Filter by one tag
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?tag_id=TAG123" \
  -H "X-API-Key: your_api_key" \
  -H "X-Application: webuddhist"

# Filter by every listed tag: TAG123 AND TAG456
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?tag_id=TAG123&tag_id=TAG456" \
  -H "X-API-Key: your_api_key" \
  -H "X-Application: webuddhist"

# Filter by any listed tag: TAG123 OR TAG456
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?tag_id=TAG123,TAG456" \
  -H "X-API-Key: your_api_key" \
  -H "X-Application: webuddhist"

# Combine: (TAG123 OR TAG456) AND TAG789
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?tag_id=TAG123,TAG456&tag_id=TAG789" \
  -H "X-API-Key: your_api_key" \
  -H "X-Application: webuddhist"
```

---

### List Text Languages

List the languages that texts matching the filters are available in, with a count per language. Use it to build a language picker that only offers languages with results, for example the languages of texts in one category.

**Endpoint:**

```
GET /v2/texts/languages
```

**Parameters:**

Accepts the [List All Texts](#list-all-texts) filters except `language`, `title`, `limit`, and `offset`: `category_id`, `tag_id`, `author_id`, `bdrc`, `wiki`, and `license`. The filters behave exactly as they do on `GET /v2/texts`; in particular, `category_id` matches only that category, not its subcategories.

**Response: 200 OK**

```json
[
  { "code": "bo", "name": "Tibetan", "text_count": 42 },
  { "code": "zh", "name": "Chinese", "text_count": 5 },
  { "code": "zh-Hans", "name": "Chinese (Simplified)", "text_count": 2 },
  { "code": "zh-Hant", "name": "Chinese (Traditional)", "text_count": 3 }
]
```

- Languages are ordered by `code` and only appear when at least one text matches.
- Each language row counts all its texts, including those in its variants: texts tagged `zh-Hant` count under `zh` and also have a `zh-Hant` row of their own. Adding up all rows therefore counts variant texts twice.
- A variant row appears only when a matching text uses the variant. Its `name` is the variant's name from `/v2/languages`.
- Passing a returned `code` as `language` to `GET /v2/texts` with the same filters returns `text_count` texts.
- Translations share the category of the text they translate, so they are counted in that category.
- No pagination; an unknown `category_id` returns `[]`.

**Error Responses:**

- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `422 Validation Error`: Unsupported query parameter (such as `language`) or invalid `tag_id`
- `500 Server Error`: Internal server error

**Example Usage:**

```bash
# Languages of texts in a category
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts/languages?category_id=CAT12345678" \
  -H "X-API-Key: your_api_key"

# Then list the texts in one of those languages
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts?category_id=CAT12345678&language=bo" \
  -H "X-API-Key: your_api_key"
```

---

### Get Text by ID

Fetch a specific text by its text ID.

**Endpoint:**

```
GET /v2/texts/{text_id}
```

**Parameters:**


| Name      | Type   | Location | Required | Description                    |
| --------- | ------ | -------- | -------- | ------------------------------ |
| `text_id` | string | path     | Yes      | The ID of the text to retrieve |


**Response: 200 OK (Root Text)**

```json
{
  "id": "T12345678",
  "title": {
    "en": "Sample Text",
    "bo": "དཔེ་མཚོན་ཚིག་སྒྲུབ།"
  },
  "language": "bo",
  "category_id": "CAT12345678",
  "contributions": [
    {
      "type": "person", "id": "P12345678",
      "role": "author"
    }
  ],
  "bdrc": "W123456",
  "license": "public",
  "commentaries": ["C12345678"],
  "translations": ["TR12345678"],
  "parts": ["PT12345678"],
  "editions": ["M12345678"],
  "transliterations": [],
  "audios": ["AUD12345678"]
}
```

`audios` lists the IDs of this text’s audio records. `GET /v2/texts/{text_id}/audios` returns the records in full. [Audios API](audios-api.md)

**Response: 200 OK (Translation Text)**

```json
{
  "id": "TR12345678",
  "title": {
    "en": "English Translation"
  },
  "language": "en",
  "category_id": "CAT12345678",
  "translation_of": "T12345678",
  "contributions": [
    {
      "type": "person", "id": "P87654321",
      "role": "translator"
    }
  ],
  "license": "cc0",
  "commentaries": [],
  "translations": [],
  "editions": [],
  "transliterations": [],
  "audios": []
}
```

**Error Responses:**

- `404 Not Found`: Text does not exist
- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `500 Server Error`: Internal server error

`editions` lists every edition of the text. `transliterations` lists the ones that are
[transliteration editions](editions-api.md#transliteration-editions), such as stored phonetics; they appear in
`editions` too.

**Example Usage:**

```bash
curl -X GET "https://dev.library.webuddhist.com/api/v2/texts/T12345678" \
  -H "X-API-Key: your_api_key"
```

---

### Create New Text

Create a new text record with metadata and contributions.

**Endpoint:**

```
POST /v2/texts
```

**Request Body:**

```json
{
  "title": {
    "en": "English Title",
    "bo": "Tibetan Title"
  },
  "language": "bo",
  "category_id": "CAT12345678",
  "contributions": [
    {
      "type": "person", "id": "P12345678",
      "role": "author"
    }
  ],
  "bdrc": "W123456",
  "wiki": "Q123456",
  "date": "1200",
  "alt_titles": [
    {
      "en": "Alternative Title",
      "bo": "གཞན་མིང་།"
    }
  ],
  "license": "public",
  "tag_ids": ["TAG123"]
}
```

**Required Fields:**


| Field           | Type   | Description                                    |
| --------------- | ------ | ---------------------------------------------- |
| `title`         | object | Localized title (language code → text mapping) |
| `language`      | string | Language code (e.g., "bo", "en") or a created variant (e.g., "zh-Hant") |
| `category_id`   | string | Required for original texts/commentaries; forbidden for translations |


**Optional Fields:**


| Field            | Type   | Description                                        |
| ---------------- | ------ | -------------------------------------------------- |
| `contributions`  | array  | Contributions (person or AI); omit when unknown    |
| `bdrc`           | string | BDRC identifier                                    |
| `wiki`           | string | Wikidata identifier                                |
| `date`           | string | Date of composition                                |
| `alt_titles`     | array  | Alternative localized titles                       |
| `translation_of` | string | Text ID this is a translation of                   |
| `commentary_of`  | string | Text ID this is a commentary of                    |
| `part_of`        | string | Text ID of the larger text this text is a part of, such as one chapter of it |
| `license`        | string | License type (see [License Types](#license-types)) |
| `tag_ids`        | array  | Tag IDs to attach to the work behind this text |

**Validation Rules:**

- `language` is a language or a variant that has been created with [`POST /v2/languages`](languages-api.md#create-new-language); an unknown one returns `400`. A variant is matched regardless of case and stored as created, so `zh-hant` is stored as `zh-Hant`. The same applies when `language` is changed with `PATCH`.
- `title` must contain a localized title for the text language or its base language. For example, language `bo-x-ewts` can use a `bo` title.
- A text cannot set both `translation_of` and `commentary_of`.
- A part (`part_of`) is an original text with its own Work, category, tags and translations, so it cannot also set `translation_of` or `commentary_of`. Its content usually comes from an [excerpt edition](editions-api.md#excerpt-editions) of the whole text's edition. The whole text lists its parts in `parts`.
- Translations inherit their Work category. Supplying `category_id`, including `null` or the inherited value, returns `422`.
- Creation-time tags are added to the shared Work and must belong to the authorized application.
- `contributions` may be omitted or empty when attribution is unknown. Each entry must include either `type` with `id` or `bdrc_id` depending on contribution type.
- Extra fields are rejected.


#### Contributions

Contributions are optional. Each contribution must specify a role and either a person or AI identifier:

**Human Contribution:**

```json
{
  "type": "person", "id": "P12345678",
  "role": "author"
}
```

or

```json
{
  "type": "person", "bdrc_id": "P87654321",
  "role": "translator"
}
```

**AI Contribution:**

```json
{
  "type": "ai", "id": "gpt-4",
  "role": "translator"
}
```

**Contribution Roles:**

- `author`: Original author
- `translator`: Translator
- `reviser`: Editor/reviser
- `scholar`: Scholar

#### Creating Related Texts

**Translation:**

To create a translation, include the `translation_of` field with the source text ID:

```json
{
  "title": {
    "en": "English Translation"
  },
  "language": "en",
  "translation_of": "ABC12345678",
  "contributions": [
    {
      "type": "person", "bdrc_id": "P87654321",
      "role": "translator"
    }
  ],
  "license": "cc0"
}
```

**Commentary:**

To create a commentary, include the `commentary_of` field:

```json
{
  "title": {
    "bo": "འགྲེལ་པ།"
  },
  "language": "bo",
  "category_id": "CAT12345678",
  "commentary_of": "ABC12345678",
  "contributions": [
    {
      "type": "person", "id": "P12345678",
      "role": "author"
    }
  ]
}
```

**AI Translation:**

For AI-generated translations:

```json
{
  "title": {
    "en": "AI English Translation"
  },
  "language": "en",
  "translation_of": "ABC12345678",
  "contributions": [
    {
      "type": "ai", "id": "gpt-4",
      "role": "translator"
    }
  ],
  "license": "cc0"
}
```

**Response: 201 Created**

```json
{
  "id": "T12345678"
}
```

**Error Responses:**

- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `422 Validation Error`: Validation failed, missing required fields, invalid relation combination, invalid title language, invalid contributions, or extra fields
- `500 Server Error`: Internal server error

**Example Usage:**

```bash
# Create a root text
curl -X POST "https://dev.library.webuddhist.com/api/v2/texts" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "title": {
      "en": "Heart Sutra",
      "bo": "སྙིང་པོའི་མདོ།"
    },
    "language": "bo",
    "category_id": "CAT12345678",
    "contributions": [
      {
        "type": "person", "id": "P12345678",
        "role": "author"
      }
    ],
    "bdrc": "W123456",
    "license": "public"
  }'

# Create a translation
curl -X POST "https://dev.library.webuddhist.com/api/v2/texts" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "title": {
      "en": "Heart Sutra - English Translation"
    },
    "language": "en",
    "translation_of": "T12345678",
    "contributions": [
      {
        "type": "person", "bdrc_id": "P87654321",
        "role": "translator"
      }
    ],
    "license": "cc-by"
  }'
```

---

### Delete Text

Delete a text when it has no editions, no audios, and no incoming translation/commentary relationships.

**Endpoint:**

```
DELETE /v2/texts/{text_id}
```

**Response: 204 No Content**

No response body is returned.

**Error Responses:**

- `404 Not Found`: Text does not exist
- `409 Conflict`: Text has editions, audios, translations, commentaries, or parts pointing to it
- `401 Unauthorized`: Missing or invalid API key in deployed environments

**Example Usage:**

```bash
curl -X DELETE "https://dev.library.webuddhist.com/api/v2/texts/T12345678" \
  -H "X-API-Key: your_api_key"
```

**Delete Behavior:**
- Deletes the `Text`, title/alternative-title `Nomen` and `LocalizedText` subgraphs, and contribution nodes attached to the text.
- Blocks if any edition belongs to the text.
- Blocks deletion while the text has audio records. Create or list them at `/v2/texts/{text_id}/audios`. [Audios API](audios-api.md)
- Blocks if another text points to this text through `TRANSLATION_OF` or `COMMENTARY_OF`.
- Deletes the underlying `Work` only when no other text still points to that work.
- If the work is preserved because other texts still use it, existing `HAS_TAG` relationships on the work are preserved.

---

### Update Text

Partially update a text record. Only provided fields will be updated; omitted fields retain their current values.

**Endpoint:**

```
PATCH /v2/texts/{text_id}
```

**Parameters:**


| Name      | Type   | Location | Required | Description                  |
| --------- | ------ | -------- | -------- | ---------------------------- |
| `text_id` | string | path     | Yes      | The ID of the text to update |


**Request Body:**

All fields are optional. Only include fields you want to update.

```json
{
  "title": {
    "en": "Updated Title",
    "bo": "གསར་བསྒྱུར་མཚན་བྱང་།"
  },
  "bdrc": "W654321",
  "wiki": "Q999999",
  "date": "1250",
  "language": "bo",
  "category_id": "CAT87654321",
  "expected_category_id": "CAT12345678",
  "alt_titles": [
    {
      "en": "Alternative Title",
      "bo": "མཚན་བྱང་གཞན།"
    }
  ],
  "license": "cc0",
  "contributions": [{"type": "person", "id": "P12345678", "role": "author"}],
  "tag_ids": ["TAG123"]
}
```

**Updatable Fields:**


| Field           | Type   | Description                                   |
| --------------- | ------ | --------------------------------------------- |
| `title`         | object | Localized title (language code → text)        |
| `alt_titles`    | array  | Alternative localized titles                  |
| `language`      | string | Primary language code                         |
| `category_id`   | string | New category for the shared Work and all its translations |
| `expected_category_id` | string | Current category, required when changing it; stale or missing values return `409` |
| `bdrc`          | string | BDRC identifier                               |
| `wiki`          | string | Wikidata identifier                           |
| `date`          | string | Date of composition                           |
| `license`       | string | License type                                  |
| `contributions` | array  | Replaces the text's current contributions     |
| `tag_ids`       | array  | Replaces only the authorized application's Work tags; other applications' tags remain |


**Note:** You cannot update `translation_of`, `commentary_of`, or `part_of` via PATCH. These are set during creation. PATCH requires at least one field, rejects `null`, and rejects extra fields.

`contributions` replaces the text's whole contribution list. `tag_ids` replaces the Work tags within the authorized application scope, preserving tags owned by other applications; `[]` clears that scope. Category changes require ownership of both the existing and replacement category. Reassigning the same category is a no-op and does not require `expected_category_id`.

**Response: 200 OK**

```json
{
  "id": "T12345678",
  "title": {
    "en": "Updated Title",
    "bo": "གསར་བསྒྱུར་མཚན་བྱང་།"
  },
  "language": "bo",
  "category_id": "CAT12345678",
  "contributions": [
    {
      "type": "person", "id": "P12345678",
      "role": "author"
    }
  ],
  "bdrc": "W654321",
  "wiki": "Q123456",
  "license": "cc0",
  "commentaries": [],
  "translations": [],
  "editions": [],
  "transliterations": [],
  "audios": [],
  "tag_ids": ["TAG123"]
}
```

**Error Responses:**

- `404 Not Found`: Text does not exist
- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `422 Validation Error`: Validation failed, empty patch body, null fields, or extra fields
- `500 Server Error`: Internal server error

**Example Usage:**

```bash
# Update BDRC ID only
curl -X PATCH "https://dev.library.webuddhist.com/api/v2/texts/T12345678" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "bdrc": "W654321"
  }'

# Update title only
curl -X PATCH "https://dev.library.webuddhist.com/api/v2/texts/T12345678" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "title": {
      "en": "New Title",
      "bo": "མཚན་བྱང་གསར་པ།"
    }
  }'

# Update multiple fields
curl -X PATCH "https://dev.library.webuddhist.com/api/v2/texts/T12345678" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "title": {
      "en": "New Title"
    },
    "bdrc": "W999999",
    "wiki": "Q999999",
    "license": "cc-by-sa"
  }'

# Replace tag IDs
curl -X PATCH "https://dev.library.webuddhist.com/api/v2/texts/T12345678" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "tag_ids": ["TAG123", "TAG456"]
  }'
```

---

### Tag and Untag Text

Attach or remove a tag from the work behind a text.

**Endpoints:**

```
POST /v2/texts/{text_id}/tags/{tag_id}
DELETE /v2/texts/{text_id}/tags/{tag_id}
```

**Response: 204 No Content**

```bash
curl -X POST "https://dev.library.webuddhist.com/api/v2/texts/T12345678/tags/TAG123" \
  -H "X-API-Key: your_api_key"

curl -X DELETE "https://dev.library.webuddhist.com/api/v2/texts/T12345678/tags/TAG123" \
  -H "X-API-Key: your_api_key"
```

**Developer Notes:**
- Implemented in `routers/texts.py`.
- Models live in `models/text.py` and `models/contribution.py`.
- List filters are defined in `TextsQueryParams`.
- Edition creation is mounted under the texts router because an edition always belongs to one text.

### License Types

Accepted license values are:

- `cc0`
- `public`
- `cc-by`
- `cc-by-sa`
- `cc-by-nd`
- `cc-by-nc`
- `cc-by-nc-sa`
- `cc-by-nc-nd`
- `copyrighted`
- `unknown`


